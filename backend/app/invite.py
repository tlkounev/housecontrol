"""Public address of the backend (set once by an administrator) and invitations to the Android app.

Nobody types the address into a phone: the invitation is a link (or its QR code) to the page /pozvanka of this backend,
which offers the app and opens it with the address filled in. Phones already in use get a changed address from
/api/lan. No password or token is in the invitation."""
from __future__ import annotations

import ipaddress
import re
import secrets
from typing import Any
from urllib.parse import urlsplit

import httpx
import segno

from .store import Store

PAGE = "/pozvanka"
HOST_RE = re.compile(r"(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]")


def clean_url(raw: str) -> str:
    """https://host[:port] from what the administrator typed; ValueError when it is not a public https address."""
    raw = raw.strip()
    try:
        u = urlsplit(raw if "://" in raw else "https://" + raw)
        host, port = (u.hostname or "").lower(), u.port
    except ValueError:
        raise ValueError("Neplatná adresa") from None
    if u.scheme != "https":
        raise ValueError("Veřejná adresa musí začínat https://")
    if u.username or u.password or u.path not in ("", "/") or u.query or u.fragment:
        raise ValueError("Zadej jen doménu, bez cesty a dalších údajů")
    if not HOST_RE.fullmatch(host):
        raise ValueError("Neplatná doména")
    return f"https://{host}" + (f":{port}" if port and port != 443 else "")


class PublicAddress:
    def __init__(self, store: Store) -> None:
        self.store = store
        self.ident = secrets.token_hex(16)  # of this process, to recognize ourselves behind the address

    @property
    def data(self) -> dict[str, Any]:
        return self.store.data.setdefault("public", {})

    @property
    def url(self) -> str | None:
        return self.data.get("url")

    def learn(self, host: str | None) -> None:
        """Suggestion for the settings: the domain an administrator uses through the tunnel. Never used by itself."""
        try:
            url = clean_url(host or "")
        except ValueError:
            return
        if url != self.data.get("seen"):
            self.data["seen"] = url
            self.store.save()

    @property
    def domain(self) -> str | None:
        """Name of the server for users: the public address, else the domain it was last reached through. Never an
        address of the home network."""
        host = httpx.URL(self.data.get("url") or self.data.get("seen") or "").host
        return host if "." in host and not host.replace(".", "").isdigit() and ":" not in host else None

    def set(self, url: str | None) -> None:
        self.data["url"] = url
        self.store.save()

    async def check(self, url: str) -> bool:
        """Does this address lead to this very backend? (Not when a login page such as Cloudflare Access is in front.)"""
        try:
            async with httpx.AsyncClient(timeout=8, follow_redirects=False) as c:
                r = await c.get(url + "/api/public/ident")
                return r.status_code == 200 and r.json().get("ident") == self.ident
        except (httpx.HTTPError, ValueError, AttributeError):
            return False


def is_home_url(url: str) -> bool:
    try:
        return ipaddress.ip_address(urlsplit(url).hostname or "").is_private
    except ValueError:
        return False


def qr_svg(text: str) -> str:
    return segno.make(text, error="m", micro=False).svg_inline(scale=6, border=3, dark="#000", light="#fff", omitsize=True)
