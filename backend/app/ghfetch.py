"""Fetch a small JSON file published in the GitHub repository.

raw.githubusercontent.com is a CDN that keeps files for ~5 minutes (query strings do not bypass it), so a
freshly released version would stay invisible for a while. For raw URLs the GitHub contents API is tried
first (fresh, 60 unauthenticated requests per hour – plenty for occasional checks), then the raw URL.
"""
import re
from typing import Any

import httpx

RAW = re.compile(r"^https://raw\.githubusercontent\.com/([^/]+)/([^/]+)/([^/]+)/(.+)$")


async def fetch_json(url: str, timeout: float = 15) -> Any:
    urls: list[tuple[str, dict[str, str]]] = []
    m = RAW.match(url)
    if m:
        owner, repo, ref, path = m.groups()
        urls.append((f"https://api.github.com/repos/{owner}/{repo}/contents/{path}?ref={ref}",
                     {"Accept": "application/vnd.github.raw+json", "X-GitHub-Api-Version": "2022-11-28"}))
    urls.append((url, {"Cache-Control": "no-cache"}))
    last: Exception | None = None
    async with httpx.AsyncClient(follow_redirects=True, timeout=timeout) as c:
        for u, headers in urls:
            try:
                r = await c.get(u, headers=headers)
                r.raise_for_status()
                return r.json()
            except Exception as e:
                last = e
    raise last or RuntimeError("fetch failed")


async def fetch_text(url: str, limit: int, timeout: float = 20) -> str:
    async with httpx.AsyncClient(follow_redirects=True, timeout=timeout) as c:
        r = await c.get(url, headers={"Cache-Control": "no-cache"})
        r.raise_for_status()
        if len(r.content) > limit:
            raise ValueError("soubor je příliš velký")
        return r.content.decode("utf-8")
