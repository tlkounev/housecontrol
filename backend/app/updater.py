"""Helper run in a short-lived container from the NEW image: replaces the backend container.

    python -m app.updater <old container id> <image reference>

Creates a container identical to the old one (name, ports, volumes, networks, restart policy, environment,
compose labels) on the new image. Settings that the old container only inherited from the old image
(image ENV, CMD, healthcheck, labels …) are dropped so the new image's defaults apply.
If the new container does not stay running, the old one is restored. The result goes to DATA_DIR/update.json.
"""
import json
import os
import sys
import time
from typing import Any
from urllib.parse import quote

import httpx

SOCK = os.environ.get("DOCKER_SOCKET", "/var/run/docker.sock")
DATA = os.environ.get("DATA_DIR", "/data")
VERSION_LABEL = "org.opencontainers.image.version"
INHERITED = ("Cmd", "Entrypoint", "WorkingDir", "Healthcheck", "ExposedPorts", "Volumes", "User", "StopSignal", "Shell", "OnBuild")
STABLE_SECONDS = 15


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def demux(raw: bytes) -> str:
    """Docker log stream without a TTY: 8-byte frame headers before each chunk."""
    out, i = [], 0
    while i + 8 <= len(raw) and raw[i] in (0, 1, 2):
        n = int.from_bytes(raw[i + 4:i + 8], "big")
        out.append(raw[i + 8:i + 8 + n])
        i += 8 + n
    return (b"".join(out) if out else raw).decode(errors="replace")


def check(r: httpx.Response, what: str) -> httpx.Response:
    if r.status_code >= 300:
        raise RuntimeError(f"{what}: HTTP {r.status_code} {r.text[:300]}")
    return r


def build_create(old: dict[str, Any], old_img: dict[str, Any], new_img: dict[str, Any],
                 ref: str) -> tuple[dict[str, Any], list[tuple[str, dict]]]:
    """Body for POST /containers/create plus additional networks to connect afterwards."""
    c = dict(old["Config"])
    ic = old_img.get("Config") or {}
    c["Image"] = ref
    short = old["Id"][:12]
    if c.get("Hostname") == short:
        c.pop("Hostname")
    img_env = set(ic.get("Env") or [])
    c["Env"] = [e for e in c.get("Env") or [] if e not in img_env]
    img_labels = ic.get("Labels") or {}
    labels = {k: v for k, v in (c.get("Labels") or {}).items() if img_labels.get(k) != v}
    if "com.docker.compose.image" in labels:
        labels["com.docker.compose.image"] = new_img["Id"]
    c["Labels"] = labels
    for k in INHERITED:
        if k in c and c[k] == ic.get(k):
            c.pop(k)
    c.pop("MacAddress", None)

    host = old["HostConfig"]
    nets = (old.get("NetworkSettings") or {}).get("Networks") or {}
    endpoints: dict[str, dict] = {}
    for name, ep in nets.items():
        e = {k: ep[k] for k in ("IPAMConfig", "Links", "DriverOpts") if ep.get(k)}
        aliases = [a for a in ep.get("Aliases") or [] if a not in (short, old["Id"])]
        if aliases:
            e["Aliases"] = aliases
        endpoints[name] = e
    mode = host.get("NetworkMode")
    first = mode if mode in endpoints else next(iter(endpoints), None)
    body = {**c, "HostConfig": host}
    if first:
        body["NetworkingConfig"] = {"EndpointsConfig": {first: endpoints[first]}}
    extra = [(n, e) for n, e in endpoints.items() if n != first]
    return body, extra


def main(cid: str, ref: str) -> int:
    d = httpx.Client(transport=httpx.HTTPTransport(uds=SOCK), base_url="http://docker", timeout=120)
    res: dict[str, Any] = {"ok": False, "ts": time.time()}
    time.sleep(2)  # let the old backend finish its HTTP response
    try:
        old = check(d.get(f"/containers/{cid}/json"), "inspect container").json()
        new_img = check(d.get(f"/images/{quote(ref, safe='/:@')}/json"), "inspect new image").json()
        r = d.get(f"/images/{old['Image']}/json")
        old_img = r.json() if r.status_code == 200 else {}
        if not old_img:  # image already gone – use the copy the backend saved
            try:
                with open(os.path.join(DATA, "update-image.json"), encoding="utf-8") as f:
                    saved = json.load(f)
                if saved.get("Id") == old["Image"]:
                    old_img = saved
            except (OSError, ValueError):
                pass
        if not old_img:
            raise RuntimeError("konfigurace původní image není k dispozici – aktualizuj příkazem docker compose")
        res["from"] = ((old_img.get("Config") or {}).get("Labels") or {}).get(VERSION_LABEL)
        res["to"] = ((new_img.get("Config") or {}).get("Labels") or {}).get(VERSION_LABEL)
        body, extra = build_create(old, old_img, new_img, ref)
        name = old["Name"].lstrip("/")
        backup = f"{name}-old"
        log(f"{name}: {res['from']} -> {res['to']}")
        d.delete(f"/containers/{backup}", params={"force": "true"})
        check(d.post(f"/containers/{cid}/stop", params={"t": "20"}), "stop")
        check(d.post(f"/containers/{cid}/rename", params={"name": backup}), "rename")
        new_id = None
        try:
            new_id = check(d.post("/containers/create", params={"name": name}, json=body), "create").json()["Id"]
            for net, ep in extra:
                check(d.post(f"/networks/{net}/connect", json={"Container": new_id, "EndpointConfig": ep}), f"connect {net}")
            check(d.post(f"/containers/{new_id}/start"), "start")
            deadline = time.time() + STABLE_SECONDS
            while time.time() < deadline:
                time.sleep(3)
                st = check(d.get(f"/containers/{new_id}/json"), "inspect new").json()["State"]
                if not st.get("Running") or st.get("Restarting"):
                    logs = d.get(f"/containers/{new_id}/logs", params={"stdout": 1, "stderr": 1, "tail": 20}).content
                    tail = demux(logs)[-600:]
                    raise RuntimeError(f"nový kontejner neběží (exit {st.get('ExitCode')}): {tail}")
        except Exception:
            log("rollback")
            if new_id:
                d.delete(f"/containers/{new_id}", params={"force": "true"})
            d.post(f"/containers/{cid}/rename", params={"name": name})
            d.post(f"/containers/{cid}/start")
            raise
        d.delete(f"/containers/{cid}")
        if old_img.get("Id") and old_img["Id"] != new_img["Id"]:
            d.delete(f"/images/{old_img['Id']}")  # fails harmlessly if still in use or tagged
        res["ok"] = True
        log("hotovo")
    except Exception as e:
        res["error"] = str(e)
        log(f"chyba: {e}")
    try:
        with open(os.path.join(DATA, "update.json"), "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False)
    except OSError as e:
        log(f"update.json: {e}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
