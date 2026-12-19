"""Address suggestions: Photon (komoot) GeoJSON feature -> {name, detail, lat, lon}."""
from typing import Any


def photon_item(f: dict[str, Any]) -> dict[str, Any] | None:
    p, g = f.get("properties") or {}, (f.get("geometry") or {}).get("coordinates") or []
    if len(g) != 2:
        return None
    street = " ".join(x for x in (p.get("street"), p.get("housenumber")) if x)
    first = p.get("name") if p.get("name") and p.get("name") != street else None
    line1 = ", ".join(x for x in (first, street) if x) or p.get("city") or p.get("name") or ""
    line2 = ", ".join(x for x in (" ".join(x for x in (p.get("postcode"), p.get("city") or p.get("town") or p.get("village")) if x),
                                  p.get("country")) if x and x not in line1)
    return {"name": line1, "detail": line2, "lat": g[1], "lon": g[0]}
