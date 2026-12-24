"""Finds SLWF-01pro modules in the LAN over HTTP and sets the MQTT broker in them.

Works from a normal Docker bridge network (no multicast needed): the backend probes
http://<ip>/api/status for every address of the configured subnet. Since firmware 0.1.6 the
module also reports `client_ip` – the address the request came from, i.e. the Docker host's LAN
IP – which is exactly the broker address the module should use.
"""
import asyncio
import base64
import ipaddress
import logging
import time
from collections.abc import Callable
from typing import Any

import httpx

from .store import Store

log = logging.getLogger("discovery")
MAX_ADDRESSES = 1024


def is_slwf(status: Any) -> bool:
    if not isinstance(status, dict):
        return False
    if "SLWF" in str(status.get("device", "")):
        return True
    return {"hostname", "mode", "target", "wifi"} <= status.keys()  # firmware < 0.1.4


class ModuleAuth(httpx.DigestAuth):
    """Digest auth for a module's web API (firmware 0.1.17+, N19: the password never crosses the LAN readable);
    older firmware asks for Basic, which this falls back to. Keeps the last challenge, so later requests (also the
    firmware upload) are authenticated right away instead of being sent twice."""

    def __init__(self, username: str, password: str) -> None:
        super().__init__(username, password)
        self._basic = "Basic " + base64.b64encode(f"{username}:{password}".encode()).decode()
        self.basic = False  # the module asked for Basic

    def auth_flow(self, request: httpx.Request):
        if self.basic:
            request.headers["Authorization"] = self._basic
            yield request
            return
        if self._last_challenge:
            request.headers["Authorization"] = self._build_auth_header(request, self._last_challenge)
        response = yield request
        # The ESP8266 keeps a single nonce and every 401 (also one for somebody else, e.g. a browser on the module's
        # page) replaces it, so a correct answer may come too late: try again with the new one, at most 3 times.
        for _ in range(3):
            if response.status_code != 401:
                return
            www = response.headers.get_list("www-authenticate")
            dig = next((h for h in www if h.lower().startswith("digest ")), None)
            if dig:
                self._last_challenge = self._parse_challenge(request, response, dig)
                self._nonce_count = 1
                request.headers["Authorization"] = self._build_auth_header(request, self._last_challenge)
            elif any(h.lower().startswith("basic") for h in www):
                self.basic = True
                request.headers["Authorization"] = self._basic
                yield request
                return
            else:
                return
            response = yield request


class Discovery:
    def __init__(self, store: Store, http_port: int = 80) -> None:
        self.store = store
        self.http_port = http_port
        self.results: list[dict[str, Any]] = []
        self.last_scan: float = 0.0
        self.running = False
        self._auths: dict[tuple[str, str], ModuleAuth] = {}
        self._locks: dict[str, asyncio.Lock] = {}  # one request at a time per module (its Digest has a single nonce)
        # ip -> MQTT base topics whose last state reports that address (set by main, from the registry)
        self.claims: Callable[[str], list[str]] = lambda ip: []
        # Mosquitto with ACL (hc-host.sh lock): only the module itself can publish <base>/state (set by main)
        self.locked: Callable[[], bool] = lambda: False
        self.active: Callable[[], bool] = lambda: True  # is the plugin for the modules installed? (set by main)

    # --- settings (stored in config.json under "discovery") ---------------------
    @property
    def settings(self) -> dict[str, Any]:
        d = self.store.data.setdefault("discovery", {})
        d.setdefault("subnet", "")
        d.setdefault("broker", "")
        d.setdefault("port", 1883)
        d.setdefault("password", "")
        d.setdefault("auto", True)
        d.setdefault("module_passwords", {})  # ip -> web password changed for that module from the backend
        return d

    def public_settings(self) -> dict[str, Any]:
        s = dict(self.settings)
        s["password_set"] = bool(s.pop("password"))
        s.pop("module_passwords", None)
        return s

    def update_settings(self, body: dict[str, Any]) -> None:
        s = self.settings
        if "subnet" in body:
            subnet = str(body["subnet"] or "").strip()
            if subnet:
                net = ipaddress.ip_network(subnet, strict=False)
                if net.version != 4 or net.num_addresses > MAX_ADDRESSES:
                    raise ValueError(f"Rozsah musí být IPv4 a nejvýš {MAX_ADDRESSES} adres (např. 10.0.0.0/24)")
                subnet = str(net)
            s["subnet"] = subnet
        if "broker" in body:
            broker = str(body["broker"] or "").strip()
            if broker:
                ipaddress.ip_address(broker)  # raises ValueError
            s["broker"] = broker
        if "port" in body:
            port = int(body["port"])
            if not 1 <= port <= 65535:
                raise ValueError("Neplatný port")
            s["port"] = port
        if "password" in body and body["password"] is not None:
            s["password"] = str(body["password"])
        if "auto" in body:
            s["auto"] = bool(body["auto"])
        self.store.save()

    # --- scanning -----------------------------------------------------------------
    @property
    def web_passwords(self) -> dict[str, str]:
        """base topic -> web password of that module (survives a new IP from DHCP)."""
        return self.store.data.setdefault("module_web", {})

    # --- which address belongs to which module (N2) ---------------------------------------
    # Without the ACL anyone in the LAN can publish <base>/state with their own wifi.ip. The backend sends a
    # module's web password and MQTT account only to the address it trusts for that base topic: the one it
    # first saw (or the one from the authenticated state when Mosquitto is locked); a new address of a known
    # module waits until an administrator confirms it.
    @property
    def pins(self) -> dict[str, str]:
        """base topic -> address trusted for that module."""
        return self.store.data.setdefault("module_ips", {})

    def trusted(self, base: str, ip: str) -> bool:
        pinned = self.pins.get(base)
        if pinned == ip:
            return True
        if pinned is not None and not self.locked():
            return False
        self.pins[base] = ip
        self.store.save()
        if pinned:
            log.info("Modul %s: nová adresa %s (dřív %s), stav z Mosquitta s ACL", base, ip, pinned)
        return True

    def confirm_ip(self, base: str, ip: str) -> None:
        old = self.pins.get(base)
        self.pins[base] = ip
        self.store.save()
        log.info("Modul %s: adresa %s potvrzena administrátorem (dřív %s)", base, ip, old)

    def unconfirmed(self, base: str, ip: str | None) -> str | None:
        """The trusted address when the module now reports another one that is not trusted yet, else None."""
        pinned = self.pins.get(base)
        return pinned if ip and pinned and pinned != ip and not self.locked() else None

    def base_for(self, ip: str | None) -> str | None:
        """The module (base topic) at `ip` – only when that address is trusted for it."""
        if not ip:
            return None
        bases = self.claims(ip)
        for b in sorted(bases, key=lambda b: self.pins.get(b) != ip):  # a module pinned to the address first
            if self.trusted(b, ip):
                return b
        return None

    def password_for(self, ip: str | None) -> str:
        if ip and self.claims(ip):
            base = self.base_for(ip)
            if base is None:
                return ""  # an address only claimed for a module gets no credentials, not even the shared password
            if base in self.web_passwords:
                return self.web_passwords[base]
        mp = self.settings["module_passwords"]
        return mp[ip] if ip and ip in mp else self.settings["password"]

    def set_module_password(self, ip: str, pw: str) -> None:
        self.settings["module_passwords"][ip] = pw
        base = self.base_for(ip)
        if base:
            self.web_passwords[base] = pw
        self.store.save()

    def _client(self, timeout: float, ip: str | None = None, with_auth: bool = True) -> httpx.AsyncClient:
        """with_auth=False for the LAN scan: the module password must not go to every address in the subnet."""
        pw = self.password_for(ip) if with_auth else ""
        return httpx.AsyncClient(timeout=timeout, auth=self.auth_for(ip, pw), trust_env=False)

    def auth_for(self, ip: str | None, pw: str) -> ModuleAuth | None:
        """One auth object per module and password, so its Digest challenge is reused."""
        if not pw:
            return None
        key = (ip or "", pw)
        a = self._auths.get(key)
        if a is None:
            if len(self._auths) > 64:
                self._auths.clear()
            a = self._auths[key] = ModuleAuth("admin", pw)
        return a

    def _url(self, ip: str, path: str) -> str:
        port = "" if self.http_port == 80 else f":{self.http_port}"
        return f"http://{ip}{port}{path}"

    async def scan(self) -> list[dict[str, Any]]:
        subnet = self.settings["subnet"]
        if not subnet:
            raise ValueError("Nejdřív zadej rozsah sítě, např. 10.0.0.0/24")
        net = ipaddress.ip_network(subnet, strict=False)
        hosts = [str(h) for h in (net.hosts() if net.num_addresses > 2 else net)]
        sem = asyncio.Semaphore(64)
        self.running = True
        try:
            async with self._client(timeout=2.0, with_auth=False) as c:
                async def probe(ip: str) -> dict[str, Any] | None:
                    async with sem:
                        try:
                            r = await c.get(self._url(ip, "/api/status"))
                        except httpx.HTTPError:
                            return None
                    if r.status_code == 401:
                        # firmware 0.1.9+: /api/hello identifies the module without credentials; only then the
                        # password is sent (known modules from MQTT are asked directly elsewhere)
                        try:
                            h = (await c.get(self._url(ip, "/api/hello"))).json()
                        except (httpx.HTTPError, ValueError):
                            h = None
                        if not (isinstance(h, dict) and is_slwf(h)):
                            return {"ip": ip, "auth_required": True}
                        try:
                            r = await self.module_request(ip, "GET", "/api/status", timeout=3)
                        except Exception:
                            return {"ip": ip, "auth_required": True, "name": h.get("name"), "fw": h.get("fw")}
                    try:
                        st = r.json()
                    except ValueError:
                        return None
                    if not is_slwf(st):
                        return None
                    return {
                        "ip": ip,
                        "name": st.get("name"),
                        "hostname": st.get("hostname"),
                        "fw": st.get("fw"),
                        "mqtt": st.get("mqtt"),
                        "mqtt_host": st.get("mqtt_host"),
                        "client_ip": st.get("client_ip"),
                    }

                found = [x for x in await asyncio.gather(*(probe(ip) for ip in hosts)) if x]
        finally:
            self.running = False
        self.results = sorted(found, key=lambda x: ipaddress.ip_address(x["ip"]))
        self.last_scan = time.time()
        # The module tells us which address our request came from = the Docker host = the broker
        if not self.settings["broker"]:
            ip = next((x["client_ip"] for x in self.results if x.get("client_ip")), None)
            if ip:
                self.settings["broker"] = ip
                self.store.save()
                log.info("Broker address detected from module: %s", ip)
        log.info("Scan %s: %d module(s)", subnet, len(self.results))
        return self.results

    def needs_broker(self, m: dict[str, Any]) -> bool:
        if m.get("auth_required"):
            return False
        if m.get("mqtt_host") is None:  # firmware < 0.1.6 does not report it
            return m.get("mqtt") == "disabled"
        return m.get("mqtt_host") != self.settings["broker"]

    async def configure(self, ip: str) -> dict[str, Any]:
        broker = self.settings["broker"]
        if not broker:
            raise ValueError("Neznám adresu brokeru – zadej ji, nebo moduly nejdřív vyhledej (firmware 0.1.6+ ji zjistí sám)")
        async with self._client(timeout=5.0, ip=ip) as c:
            r = await c.post(self._url(ip, "/api/settings"), json={"mqtt_host": broker, "mqtt_port": self.settings["port"]})
        if r.status_code == 401:
            raise PermissionError("Modul vyžaduje heslo webu – zadej ho v nastavení hledání")
        if r.status_code != 200:
            raise RuntimeError(f"Modul odpověděl HTTP {r.status_code}: {r.text[:200]}")
        for m in self.results:
            if m["ip"] == ip:
                m["mqtt_host"] = broker
                m["mqtt"] = "disconnected"
        log.info("Module %s: MQTT broker set to %s:%s", ip, broker, self.settings["port"])
        return {"ip": ip, "ok": True}

    async def module_request(self, ip: str, method: str, path: str, timeout: float = 8.0, json: Any = None) -> httpx.Response:
        """Request to a module's web API (with the saved web password)."""
        async with self._locks.setdefault(ip, asyncio.Lock()), self._client(timeout=timeout, ip=ip) as c:
            r = await c.request(method, self._url(ip, path), json=json)
        if r.status_code == 401:
            raise PermissionError("Modul vyžaduje heslo webu – zadej ho v Administraci u hledání modulů")
        if r.status_code != 200:
            raise RuntimeError(f"Modul odpověděl HTTP {r.status_code}: {r.text[:200]}")
        return r

    async def configure_all(self, only_empty: bool = False) -> list[dict[str, Any]]:
        """only_empty: touch only modules without any broker (automatic mode never overrides a user's broker)."""
        out = []
        for m in [m for m in self.results if self.needs_broker(m)]:
            if only_empty and m.get("mqtt_host"):
                continue
            try:
                out.append(await self.configure(m["ip"]))
            except Exception as e:
                out.append({"ip": m["ip"], "ok": False, "error": str(e)})
        return out

    async def loop(self, interval: int = 600) -> None:
        """Automatic mode: periodically scan and configure modules that have no (or another) broker."""
        await asyncio.sleep(30)
        while True:
            s = self.settings
            if s["auto"] and s["subnet"] and self.active():
                try:
                    await self.scan()
                    if self.settings["broker"]:
                        for r in await self.configure_all(only_empty=True):
                            if not r.get("ok"):
                                log.warning("Auto-configure %s: %s", r["ip"], r.get("error"))
                except Exception:
                    log.exception("Automatic discovery")
            # once modules are found and set up, a full subnet scan every 6 hours is enough
            settled = self.results and not any(self.needs_broker(m) for m in self.results)
            await asyncio.sleep(6 * 3600 if settled else interval)
