"""Own Mosquitto account and web password for every SLWF module.

Web password: a module without one gets a random password from the backend (kept per base topic, shown to
administrators in the module's settings), so the module's web and API are never open to the whole LAN.

Mosquitto account:

The user name is the module's MQTT base topic (e.g. klima-obyvak); the Mosquitto ACL written by the host
service allows such a user only <base>/state and <base>/availability (write) and <base>/set and
<base>/followme (read), so one module can neither control nor imitate another one.

The backend generates the password, keeps it in config.json, hands only the hash to the host service
(/data/host/mqtt-modules.passwd), waits until the host has applied it and then sets user + password in the
module over its web API. Active only when the host service reports that Mosquitto accounts are set up.
"""
import asyncio
import base64
import hashlib
import logging
import os
import re
import secrets
import time
from typing import Any

from .hostlink import HostLink

log = logging.getLogger("mqttaccounts")
USER_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
RESERVED = {"housecontrol", "zigbee2mqtt"}
RETRY_SECONDS = 600
CHECK_SECONDS = 6 * 3600


def mosquitto_hash(password: str, salt: bytes | None = None, iterations: int = 101) -> str:
    """Hash in the format of mosquitto_passwd (Mosquitto 2: PBKDF2-SHA512, 12-byte salt)."""
    salt = salt or os.urandom(12)
    dk = hashlib.pbkdf2_hmac("sha512", password.encode(), salt, iterations, 64)
    return f"$7${iterations}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def valid_user(base: str) -> bool:
    return bool(USER_RE.match(base or "")) and base not in RESERVED


class ModuleAccounts:
    def __init__(self, store: Any, reg: Any, discovery: Any, host: HostLink) -> None:
        self.store, self.reg, self.discovery, self.host = store, reg, discovery, host
        self.state: dict[str, dict[str, Any]] = {}  # base -> {"state": ok|waiting|error, "error", "ts"}
        self.web_state: dict[str, dict[str, Any]] = {}

    @property
    def accounts(self) -> dict[str, dict[str, Any]]:
        return self.store.data.setdefault("mqtt_accounts", {})

    def enabled(self) -> bool:
        return self.host.mqtt_enabled()

    def account(self, base: str) -> dict[str, Any]:
        a = self.accounts.get(base)
        if not a:
            pw = secrets.token_urlsafe(18)
            a = self.accounts[base] = {"pw": pw, "hash": mosquitto_hash(pw)}
            self.store.save()
            log.info("MQTT účet pro modul %s vytvořen", base)
        self.write_file()
        return a

    def write_file(self) -> None:
        text = "".join(f"{b}:{a['hash']}\n" for b, a in sorted(self.accounts.items()) if valid_user(b))
        if self.host.write_mqtt_modules(text):
            log.info("MQTT účty modulů předány službě na hostiteli (%d)", text.count("\n"))

    async def wait_synced(self, timeout: float = 20) -> bool:
        end = time.time() + timeout
        while not self.host.mqtt_synced():
            if time.time() > end:
                return False
            await asyncio.sleep(1)
        return True

    def _set(self, base: str, state: str, error: str | None = None) -> str:
        self.state[base] = {"state": state, "error": error, "ts": time.time()}
        return state

    async def ensure(self, base: str, ip: str) -> str:
        """Gives the module at `ip` (base topic `base`) its own account. Returns ok | waiting | error."""
        a = self.account(base)
        if not self.host.mqtt_synced():
            return self._set(base, "waiting", "služba na hostiteli účet ještě nepřevzala")
        try:
            st = (await self.discovery.module_request(ip, "GET", "/api/settings", timeout=5)).json()
            if st.get("mqtt_topic_effective", st.get("hostname")) != base:
                return self._set(base, "error", f"na adrese {ip} je jiný modul")
            if st.get("mqtt_user") == base and st.get("mqtt_pass_set") and a.get("pushed") == ip:
                return self._set(base, "ok")
            await self.discovery.module_request(ip, "POST", "/api/settings", timeout=8,
                                                json={"mqtt_user": base, "mqtt_pass": a["pw"]})
        except Exception as e:
            return self._set(base, "error", str(e) or type(e).__name__)
        a["pushed"] = ip
        self.store.save()
        log.info("Modul %s (%s): nastaven vlastní MQTT účet", base, ip)
        return self._set(base, "ok")

    async def ensure_web(self, base: str, ip: str) -> str:
        """Sets a random web password in a module that has none. Returns ok | error."""
        def done(state: str, error: str | None = None) -> str:
            self.web_state[base] = {"state": state, "error": error, "ts": time.time()}
            return state
        try:
            st = (await self.discovery.module_request(ip, "GET", "/api/settings", timeout=5)).json()
            if st.get("mqtt_topic_effective", st.get("hostname")) != base:
                return done("error", f"na adrese {ip} je jiný modul")
            if st.get("web_pass_set"):
                return done("ok")
            # saved before sending: if the answer gets lost after the module applied it, the password is still known
            # (a module without a password ignores the credentials the backend sends)
            pw = secrets.token_urlsafe(12)
            self.discovery.web_passwords[base] = pw
            self.store.save()
            await self.discovery.module_request(ip, "POST", "/api/settings", timeout=8, json={"web_pass": pw})
        except Exception as e:
            return done("error", str(e) or type(e).__name__)
        log.info("Modul %s (%s): nastaveno heslo webu", base, ip)
        return done("ok")

    async def for_rename(self, ip: str, current: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
        """Settings change of a module that changes its base topic: the account for the new topic must exist
        before the module reconnects under it. Returns extra settings (user + password) to send along."""
        if not self.enabled() or not ({"hostname", "mqtt_topic"} & data.keys()):
            return {}
        topic = str(data.get("mqtt_topic", current.get("mqtt_topic")) or "").strip()
        new = topic or str(data.get("hostname", current.get("hostname")) or "").strip()
        if not new or new == current.get("mqtt_topic_effective") or not valid_user(new):
            return {}
        a = self.account(new)
        if not await self.wait_synced():
            raise RuntimeError("Služba na hostiteli nepřevzala MQTT účet pro nový topic – zkus to znovu za chvíli")
        a["pushed"] = ip
        self.store.save()
        return {"mqtt_user": new, "mqtt_pass": a["pw"]}

    def status(self) -> dict[str, Any]:
        bases = {b for b in self.reg.acs if valid_user(b)}
        mods = {b: {"state": (self.state.get(b) or {}).get("state", "waiting"), "error": (self.state.get(b) or {}).get("error")}
                for b in sorted(bases)}
        return {"enabled": self.enabled(), "modules": mods, "all_ok": bool(mods) and all(m["state"] == "ok" for m in mods.values())}

    @staticmethod
    def _due(s: dict[str, Any], now: float) -> bool:
        wait = CHECK_SECONDS if s.get("state") == "ok" else RETRY_SECONDS if s.get("state") == "error" else 0
        return now - s.get("ts", 0) >= wait

    async def loop(self) -> None:
        await asyncio.sleep(20)
        while True:
            try:
                now = time.time()
                for base, ac in list(self.reg.acs.items()):
                    ip = (ac.state.get("wifi") or {}).get("ip")
                    if not ip or not valid_user(base) or ac.online is False:
                        continue
                    if self._due(self.web_state.get(base) or {}, now):
                        await self.ensure_web(base, ip)
                    if self.enabled() and self._due(self.state.get(base) or {}, now):
                        await self.ensure(base, ip)
            except Exception:
                log.exception("Účty modulů")
            await asyncio.sleep(30)
