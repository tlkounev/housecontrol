"""Built-in login: one account (created in the web UI on first start), server-side sessions.

Files in DATA_DIR: auth.json (user name + scrypt password hash), sessions.json (SHA-256 of session tokens).
Forgotten password: stop the backend, delete auth.json (and sessions.json) and open the web UI to create the account again.
"""
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any

SESSION_COOKIE = "hc_session"
SESSION_DAYS = 30
SHORT_SESSION = 12 * 3600          # without "remember me"
MAX_FAILS, LOCK_SECONDS = 5, 300   # per client address


def _hash(password: str, salt: bytes) -> str:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32).hex()


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _read(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


class Auth:
    def __init__(self, data_dir: Path, enabled: bool = True) -> None:
        self.enabled = enabled
        self.user_path = data_dir / "auth.json"
        self.sess_path = data_dir / "sessions.json"
        self._lock = threading.Lock()
        self.fails: dict[str, list[float]] = {}

    # --- account ---------------------------------------------------------------------
    @property
    def account(self) -> dict[str, Any] | None:
        a = _read(self.user_path, None)
        return a if isinstance(a, dict) and a.get("hash") else None

    def setup_required(self) -> bool:
        return self.enabled and self.account is None

    @staticmethod
    def validate(username: str, password: str) -> None:
        if not 1 <= len(username.strip()) <= 40:
            raise ValueError("Uživatelské jméno musí mít 1–40 znaků")
        if len(password) < 8:
            raise ValueError("Heslo musí mít aspoň 8 znaků")

    def set_account(self, username: str, password: str) -> None:
        self.validate(username, password)
        salt = secrets.token_bytes(16)
        _write(self.user_path, {"username": username.strip(), "salt": salt.hex(), "hash": _hash(password, salt)})

    def check_password(self, username: str, password: str) -> bool:
        a = self.account
        if not a:
            return False
        ok_user = hmac.compare_digest(a["username"].lower(), username.strip().lower())
        ok_pass = hmac.compare_digest(_hash(password, bytes.fromhex(a["salt"])), a["hash"])
        return ok_user and ok_pass

    # --- brute-force protection ------------------------------------------------------
    def locked(self, client: str) -> int:
        now = time.time()
        recent = [t for t in self.fails.get(client, []) if now - t < LOCK_SECONDS]
        self.fails[client] = recent
        return int(LOCK_SECONDS - (now - recent[0])) if len(recent) >= MAX_FAILS else 0

    def failed(self, client: str) -> None:
        self.fails.setdefault(client, []).append(time.time())

    # --- sessions --------------------------------------------------------------------
    def _sessions(self) -> dict[str, dict[str, Any]]:
        s = _read(self.sess_path, {})
        now = time.time()
        return {k: v for k, v in s.items() if isinstance(v, dict) and v.get("expires", 0) > now}

    def create_session(self, remember: bool, agent: str = "") -> tuple[str, int]:
        token = secrets.token_urlsafe(32)
        ttl = SESSION_DAYS * 86400 if remember else SHORT_SESSION
        with self._lock:
            s = self._sessions()
            s[hashlib.sha256(token.encode()).hexdigest()] = {"created": time.time(), "expires": time.time() + ttl, "agent": agent[:120]}
            _write(self.sess_path, s)
        return token, ttl

    def valid_session(self, token: str | None) -> bool:
        if not token:
            return False
        return hashlib.sha256(token.encode()).hexdigest() in self._sessions()

    def drop_session(self, token: str | None) -> None:
        if not token:
            return
        with self._lock:
            s = self._sessions()
            s.pop(hashlib.sha256(token.encode()).hexdigest(), None)
            _write(self.sess_path, s)

    def drop_all_sessions(self) -> None:
        with self._lock:
            _write(self.sess_path, {})
