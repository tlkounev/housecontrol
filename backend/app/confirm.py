"""Who is asking to open a gate or a lock: a PIN, a pattern, a fingerprint or a face.

An administrator says at every gate and lock which of the ways are enough (`verify` of the device, a subset of WAYS; none = the question
yes / no of the page is all). Only opening and unlocking is confirmed, closing and stopping never is.

store["secrets"] = {user: {"pin": {salt, hash}, "pattern": {salt, hash}, "keys": [{id, name, kind: "app" | "web", pub, rp, panel, at}]}}

A fingerprint or a face never gets here. The phone or the browser keeps a private key it uses only after it has recognised its owner, and
signs a random challenge with it; here is only the public key. "app": ECDSA over the challenge by a key of the Android Keystore,
"web": WebAuthn (passkeys) of a page opened over https. Wrong attempts are counted for the one who asks: a user, or a display."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import math
import re
import secrets
import time
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.serialization import load_der_public_key

from .store import Store

WAYS = ("pin", "pattern", "bio")
FAILS, LOCK = 5, 300  # wrong attempts, s without another one
TTL = 90              # s a challenge can be signed
MAX_KEYS = 20
OPENS = ("open", "unlock")


class ConfirmError(ValueError):
    """`need`: what the page should ask for"""

    def __init__(self, text: str, need: bool = False) -> None:
        super().__init__(text)
        self.need = need


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def unb64(text: Any) -> bytes:
    """Both alphabets, with or without the padding."""
    if not isinstance(text, str) or len(text) > 8000:
        raise ConfirmError("Neplatné ověření")
    try:
        return base64.b64decode(text.replace("-", "+").replace("_", "/") + "=" * (-len(text) % 4), validate=True)
    except ValueError:
        raise ConfirmError("Neplatné ověření") from None


def _hash(code: str, salt: bytes) -> str:
    return hashlib.scrypt(code.encode(), salt=salt, n=2**14, r=8, p=1).hex()


def pin_ok(x: Any) -> bool:
    return isinstance(x, str) and x.isascii() and x.isdigit() and 4 <= len(x) <= 8


def pattern_ok(x: Any) -> bool:
    """Dots 1–9 by rows, each once"""
    return isinstance(x, str) and bool(re.fullmatch(r"[1-9]{4,9}", x)) and len(set(x)) == len(x)


GOOD = {"pin": pin_ok, "pattern": pattern_ok}


class Confirm:
    def __init__(self, store: Store, tell: Any = None) -> None:
        self.store, self.tell = store, tell or (lambda *a: None)
        self.fails: dict[str, list[float]] = {}
        self.asked: dict[str, tuple[str, str, float]] = {}  # challenge -> who, what for, until

    @property
    def all(self) -> dict[str, dict[str, Any]]:
        return self.store.data.setdefault("secrets", {})

    # --- what users have -----------------------------------------------------------------------
    def view(self, user: str) -> dict[str, Any]:
        s = self.all.get(user, {})
        return {"pin": "pin" in s, "pattern": "pattern" in s, "wait": self.wait(user),
                "keys": [{k: x.get(k) for k in ("id", "name", "kind", "rp", "panel", "at")} for x in s.get("keys", [])]}

    def set(self, user: str, way: str, code: Any) -> None:
        """A PIN or a pattern, None = delete it"""
        if code is None:
            self.all.get(user, {}).pop(way, None)
        else:
            if not GOOD[way](code):
                raise ConfirmError("PIN musí mít 4–8 číslic" if way == "pin" else "Gesto musí spojit aspoň 4 body")
            salt = secrets.token_bytes(16)
            self.all.setdefault(user, {})[way] = {"salt": salt.hex(), "hash": _hash(code, salt)}
        self.store.save()

    def add_key(self, user: str, body: dict[str, Any], rp: str | None = None, panel: str | None = None) -> None:
        kid, name, kind = body.get("id"), str(body.get("name") or "").strip()[:60], body.get("kind")
        if not isinstance(kid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,600}", kid) or kind not in ("app", "web") or not name:
            raise ConfirmError("Neplatné ověření")
        try:
            pub = load_der_public_key(unb64(body.get("pub")))
        except ConfirmError:
            raise
        except Exception:
            raise ConfirmError("Neplatné ověření") from None
        p256 = isinstance(pub, ec.EllipticCurvePublicKey) and pub.curve.name == "secp256r1"
        if not p256 and not (kind == "web" and isinstance(pub, rsa.RSAPublicKey) and pub.key_size >= 2048):  # Windows Hello has RSA
            raise ConfirmError("Neplatné ověření")
        if any(x["id"] == kid for s in self.all.values() for x in s.get("keys", [])):
            raise ConfirmError("Tohle zařízení už tu je")
        keys = self.all.setdefault(user, {}).setdefault("keys", [])
        if len(keys) >= MAX_KEYS:
            raise ConfirmError(f"Zařízení může být nejvýš {MAX_KEYS}")
        keys.append({"id": kid, "name": name, "kind": kind, "pub": b64(unb64(body["pub"])), "rp": rp if kind == "web" else None,
                     "panel": panel, "at": time.time()})
        self.store.save()

    def drop_key(self, user: str, kid: str) -> None:
        s = self.all.get(user, {})
        if not any(x["id"] == kid for x in s.get("keys", [])):
            raise KeyError(kid)
        s["keys"] = [x for x in s["keys"] if x["id"] != kid]
        self.store.save()

    def forget(self, user: str) -> None:
        self.all.pop(user, None)

    def forget_panel(self, pid: str) -> None:
        for s in self.all.values():
            s["keys"] = [x for x in s.get("keys", []) if x.get("panel") != pid]

    # --- attempts ------------------------------------------------------------------------------
    def wait(self, who: str) -> int:
        """s before another attempt, 0 = now"""
        last = [t for t in self.fails.get(who, []) if time.time() - t < LOCK]
        if last:
            self.fails[who] = last
        else:
            self.fails.pop(who, None)
        return math.ceil(LOCK - (time.time() - last[0])) if len(last) >= FAILS else 0

    def count(self, who: str) -> None:
        """Counted before the check, so that many attempts at once do not help."""
        if (w := self.wait(who)) > 0:
            raise ConfirmError(f"Moc špatných pokusů, zkus to za {math.ceil(w / 60)} min")
        self.fails.setdefault(who, []).append(time.time())

    def good(self, who: str) -> None:
        self.fails.pop(who, None)

    def challenge(self, who: str, what: str) -> str:
        now = time.time()
        self.asked = {c: x for c, x in list(self.asked.items())[-500:] if x[2] > now}
        c = b64(secrets.token_bytes(32))
        self.asked[c] = (who, what, now + TTL)
        return c

    async def check(self, who: str, users: list[str], what: str, ways: list[str], proof: Any, name: str, origins: set[str] = frozenset(),  # type: ignore[assignment]
                    panel: str | None = None) -> str:
        """The user who confirmed it, one of `users`; `who` is asking, `name` is for the notification."""
        way = next((w for w in ways if isinstance(proof, dict) and proof.get(w) is not None), None)
        if not way:
            raise ConfirmError("Otevření je potřeba potvrdit", True)
        self.count(who)
        if way == "bio":
            found = self._signed(who, users, what, proof["bio"], origins, panel)
        else:
            found = await asyncio.to_thread(self._whose, users, way, proof[way])
        if not found:
            if len(self.fails.get(who, [])) == FAILS:
                self.tell(name, who)
            raise ConfirmError({"pin": "Špatný PIN", "pattern": "Špatné gesto"}.get(way, "Ověření se nepovedlo"))
        self.good(who)
        return found

    def _whose(self, users: list[str], way: str, code: Any) -> str | None:
        if not GOOD[way](code):
            return None
        for u in users:
            c = self.all.get(u, {}).get(way)
            if c and hmac.compare_digest(_hash(code, bytes.fromhex(c["salt"])), c["hash"]):
                return u
        return None

    def _signed(self, who: str, users: list[str], what: str, p: Any, origins: set[str], panel: str | None) -> str | None:
        """{id, challenge, sig} and for WebAuthn {client, auth}: clientDataJSON and authenticatorData"""
        if not isinstance(p, dict):
            return None
        asked = self.asked.pop(p.get("challenge"), None) if isinstance(p.get("challenge"), str) else None  # only once
        if not asked or asked[:2] != (who, what) or asked[2] < time.time():
            return None
        user, key = next(((u, k) for u in users for k in self.all.get(u, {}).get("keys", []) if k["id"] == p.get("id")), (None, None))
        if not user or not key or key.get("panel") != panel:
            return None
        try:
            sig, data = unb64(p.get("sig")), unb64(p["challenge"])
            if key["kind"] == "web":
                client, auth = unb64(p.get("client")), unb64(p.get("auth"))
                said = json.loads(client)
                if said.get("type") != "webauthn.get" or said.get("challenge") != p["challenge"] or said.get("origin") not in origins:
                    return None
                # flags: somebody was there (1) and was recognised (4)
                if len(auth) < 37 or auth[:32] != hashlib.sha256((key["rp"] or "").encode()).digest() or auth[32] & 5 != 5:
                    return None
                data = auth + hashlib.sha256(client).digest()
            pub: Any = load_der_public_key(unb64(key["pub"]))
            if isinstance(pub, rsa.RSAPublicKey):
                pub.verify(sig, data, padding.PKCS1v15(), hashes.SHA256())
            else:
                pub.verify(sig, data, ec.ECDSA(hashes.SHA256()))
        except (InvalidSignature, ValueError, AttributeError):
            return None
        return user
