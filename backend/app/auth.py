"""Built-in login with several users (roles admin / user) and server-side sessions.

Files in DATA_DIR: auth.json ({"users": {name: {salt, hash, role}}}), sessions.json (SHA-256 of tokens -> user).
The first account is created in the web UI on first start and is an admin; admins add and remove users.
Forgotten password of the only admin: stop the backend, delete auth.json (and sessions.json), create the account again.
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
ROLES = ("admin", "user")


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

    # --- users -----------------------------------------------------------------------
    @property
    def users(self) -> dict[str, dict[str, Any]]:
        a = _read(self.user_path, None)
        if isinstance(a, dict) and a.get("hash") and a.get("username"):  # 0.1.4–0.1.17: one account -> admin
            return {a["username"]: {"salt": a["salt"], "hash": a["hash"], "role": "admin"}}
        if isinstance(a, dict) and isinstance(a.get("users"), dict):
            return a["users"]
        return {}

    def _save_users(self, users: dict[str, dict[str, Any]]) -> None:
        _write(self.user_path, {"users": users})

    def setup_required(self) -> bool:
        return self.enabled and not self.users

    def find(self, username: str) -> str | None:
        """Canonical user name (case-insensitive match)."""
        u = username.strip().lower()
        return next((n for n in self.users if n.lower() == u), None)

    def role(self, username: str | None) -> str | None:
        return (self.users.get(username or "") or {}).get("role")

    @staticmethod
    def validate(username: str, password: str) -> None:
        if not 1 <= len(username.strip()) <= 40:
            raise ValueError("Uživatelské jméno musí mít 1–40 znaků")
        if len(password) < 8:
            raise ValueError("Heslo musí mít aspoň 8 znaků")

    def add_user(self, username: str, password: str, role: str = "user") -> str:
        self.validate(username, password)
        if role not in ROLES:
            raise ValueError("Neplatná role")
        users = self.users
        name = username.strip()
        if self.find(name):
            raise ValueError("Uživatel s tímto jménem už existuje")
        salt = secrets.token_bytes(16)
        users[name] = {"salt": salt.hex(), "hash": _hash(password, salt), "role": role, "created": time.time()}
        self._save_users(users)
        return name

    def delete_user(self, username: str) -> None:
        users = self.users
        name = self.find(username)
        if not name:
            raise KeyError(username)
        if users[name].get("role") == "admin" and sum(1 for u in users.values() if u.get("role") == "admin") <= 1:
            raise ValueError("Nelze smazat posledního administrátora")
        del users[name]
        self._save_users(users)
        self.drop_user_sessions(name)

    def set_password(self, username: str, password: str) -> None:
        users = self.users
        name = self.find(username)
        if not name:
            raise KeyError(username)
        self.validate(name, password)
        salt = secrets.token_bytes(16)
        users[name].update(salt=salt.hex(), hash=_hash(password, salt))
        self._save_users(users)

    def set_role(self, username: str, role: str) -> None:
        users = self.users
        name = self.find(username)
        if not name:
            raise KeyError(username)
        if role not in ROLES:
            raise ValueError("Neplatná role")
        if users[name].get("role") == "admin" and role != "admin" and sum(1 for u in users.values() if u.get("role") == "admin") <= 1:
            raise ValueError("Musí zůstat aspoň jeden administrátor")
        users[name]["role"] = role
        self._save_users(users)

    def check_password(self, username: str, password: str) -> str | None:
        name = self.find(username)
        u = self.users.get(name or "")
        if not u:
            _hash(password, b"0" * 16)  # same work for unknown users
            return None
        return name if hmac.compare_digest(_hash(password, bytes.fromhex(u["salt"])), u["hash"]) else None

    def public_users(self) -> list[dict[str, Any]]:
        return [{"username": n, "role": u.get("role", "user")} for n, u in sorted(self.users.items(), key=lambda x: x[0].lower())]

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

    def create_session(self, user: str, remember: bool, agent: str = "") -> tuple[str, int]:
        token = secrets.token_urlsafe(32)
        ttl = SESSION_DAYS * 86400 if remember else SHORT_SESSION
        with self._lock:
            s = self._sessions()
            s[hashlib.sha256(token.encode()).hexdigest()] = {"user": user, "created": time.time(), "expires": time.time() + ttl, "agent": agent[:120]}
            _write(self.sess_path, s)
        return token, ttl

    def session_user(self, token: str | None) -> str | None:
        if not token:
            return None
        sess = self._sessions().get(hashlib.sha256(token.encode()).hexdigest())
        if not sess:
            return None
        users = self.users
        user = sess.get("user")
        if user is None and len(users) == 1:  # session from before multi-user support
            user = next(iter(users))
        return user if user in users else None

    def valid_session(self, token: str | None) -> bool:
        return self.session_user(token) is not None

    def drop_session(self, token: str | None) -> None:
        if not token:
            return
        with self._lock:
            s = self._sessions()
            s.pop(hashlib.sha256(token.encode()).hexdigest(), None)
            _write(self.sess_path, s)

    def drop_user_sessions(self, user: str, keep: str | None = None) -> None:
        keep_h = hashlib.sha256(keep.encode()).hexdigest() if keep else None
        with self._lock:
            s = {k: v for k, v in self._sessions().items() if v.get("user") != user or k == keep_h}
            _write(self.sess_path, s)
