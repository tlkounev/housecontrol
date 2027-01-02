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
import unicodedata
from pathlib import Path
from typing import Any

SESSION_COOKIE = "hc_session"
SESSION_DAYS = 30
SHORT_SESSION = 12 * 3600          # without "remember me"
MAX_FAILS, LOCK_SECONDS = 5, 300   # per client address
USER_DELAY_FROM, USER_DELAY_MAX = 3, 30  # per user name from outside: growing delay, never a lock (N6)
MAX_TRACKED = 5000                 # bounded table of addresses/names
ROLES = ("admin", "user")


def _hash(password: str, salt: bytes) -> str:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32).hex()


def _as_typed(password: str) -> list[str]:
    """The password, and what a keyboard or a password manager may have made of it: a space at the end, another form of accents."""
    return list(dict.fromkeys(f(p) for p in (password, password.strip()) for f in
                              (str, lambda x: unicodedata.normalize("NFC", x), lambda x: unicodedata.normalize("NFD", x))))


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


_cache: dict[Path, tuple[float, Any]] = {}


def _read(path: Path, default: Any) -> Any:
    """JSON file kept in memory and re-read only when it changes on disk (every API request asks for it)."""
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        _cache.pop(path, None)
        return default
    hit = _cache.get(path)
    if hit and hit[0] == mtime:
        return json.loads(json.dumps(hit[1]))  # callers may modify their copy
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    _cache[path] = (mtime, data)
    return json.loads(json.dumps(data))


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
        def same(x: str) -> str:
            return unicodedata.normalize("NFC", x.strip()).lower()
        return next((n for n in self.users if same(n) == same(username)), None)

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
        return name if any(hmac.compare_digest(_hash(p, bytes.fromhex(u["salt"])), u["hash"]) for p in _as_typed(password)) else None

    def public_users(self) -> list[dict[str, Any]]:
        return [{"username": n, "role": u.get("role", "user")} for n, u in sorted(self.users.items(), key=lambda x: x[0].lower())]

    # --- brute-force protection ------------------------------------------------------
    # A login attempt is counted *before* the password is checked, so parallel attempts are counted too;
    # a successful login removes its own entry again. Locks per client address and per user name.
    def _recent(self, key: str, now: float) -> list[float]:
        r = [t for t in self.fails.get(key, []) if now - t < LOCK_SECONDS]
        if r:
            self.fails[key] = r
        else:
            self.fails.pop(key, None)
        return r

    def begin_attempt(self, client: str, username: str, count_user: bool = True) -> int:
        """Seconds to wait (this address is locked) or 0 – then the attempt is already counted.

        A user name is never locked (anyone could keep the administrator out that way); failures for it only make
        the next attempts from outside slower ([user_delay]). count_user=False for logins from the home network."""
        now = time.time()
        if len(self.fails) > MAX_TRACKED:
            for k in list(self.fails):
                self._recent(k, now)
        r = self._recent(client, now)
        if len(r) >= MAX_FAILS:
            return int(LOCK_SECONDS - (now - r[0])) + 1
        self.fails.setdefault(client, []).append(now)
        if count_user:
            self.fails.setdefault("user:" + username.strip().lower(), []).append(now)
        return 0

    def user_delay(self, username: str) -> float:
        """Seconds before checking a password for this user name: 0 for the first failures, then 1, 2, 4 … 30 s."""
        n = len(self._recent("user:" + username.strip().lower(), time.time()))
        return 0.0 if n <= USER_DELAY_FROM else float(min(USER_DELAY_MAX, 2 ** (n - USER_DELAY_FROM - 1)))

    def attempt_ok(self, client: str, username: str) -> None:
        for key in (client, "user:" + username.strip().lower()):
            r = self.fails.get(key)
            if r:
                r.pop()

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
            s[hashlib.sha256(token.encode()).hexdigest()] = {"user": user, "created": time.time(), "expires": time.time() + ttl,
                                                             "agent": agent[:120]}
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

    @staticmethod
    def session_key(token: str) -> str:
        """What a session is stored under; the token itself is not kept."""
        return hashlib.sha256(token.encode()).hexdigest()

    def session_keys(self) -> set[str]:
        return set(self._sessions())

    def drop_key(self, key: str) -> None:
        with self._lock:
            s = self._sessions()
            if s.pop(key, None):
                _write(self.sess_path, s)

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
