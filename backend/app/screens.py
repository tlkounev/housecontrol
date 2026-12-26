"""Televisions with the app: listed among the user's devices, but never a part of the presence – they do not leave the house.

A television is written down by itself when the signed-in app on it asks for the overview; removing it also signs it out."""
import re
import secrets
import time
from typing import Any

from .auth import Auth
from .store import Store

TV = re.compile(r"HousecontrolApp/\S+ TV\b")
MODEL = re.compile(r"Android [^;)]*; ([^;)]+?)(?: Build/|[;)])")
SAVE_EVERY = 3600       # s, the time of the last use is not worth a disk write every few seconds
MAX = 100


def model_of(agent: str) -> str:
    m = MODEL.search(agent)
    name = m[1].strip()[:40] if m else ""
    return name if len(name) > 1 and name != "wv" else "Televize"  # newer browsers say only "K"


class Screens:
    def __init__(self, store: Store, authm: Auth) -> None:
        self.store, self.auth = store, authm
        self.seen: dict[str, float] = {}

    @property
    def data(self) -> dict[str, dict[str, Any]]:
        return self.store.data.setdefault("screens", {})

    def touch(self, user: str, session: str, agent: str) -> None:
        """session = hash of the login session (Auth.session_key)."""
        if not TV.search(agent):
            return
        now, model = time.time(), model_of(agent)
        did = next((k for k, d in self.data.items() if d["session"] == session), None)
        if not did:  # signed in again: the same television, when its old login is over
            live = self.auth.session_keys()
            did = next((k for k, d in self.data.items() if d["user"] == user and d["model"] == model and d["session"] not in live), None)
            if not did:
                if len(self.data) >= MAX:
                    return
                did = "tv_" + secrets.token_hex(6)
                self.data[did] = {"name": model, "user": user, "model": model, "ts": 0.0}
            self.data[did].update(session=session, ts=0.0)
        self.seen[did] = now
        if now - self.data[did]["ts"] > SAVE_EVERY:
            self.data[did]["ts"] = now
            self.store.save()

    def remove(self, did: str) -> None:
        d = self.data.pop(did)
        self.seen.pop(did, None)
        self.auth.drop_key(d["session"])
        self.store.save()

    def remove_user(self, user: str) -> None:
        for did in [k for k, d in self.data.items() if d["user"] == user]:
            self.remove(did)

    def public(self, session: str | None) -> list[dict[str, Any]]:
        now = time.time()
        return [{"id": k, "name": d["name"], "user": d["user"], "age": round(now - self.seen.get(k, d["ts"])),
                 "here": d["session"] == session}
                for k, d in self.data.items()]
