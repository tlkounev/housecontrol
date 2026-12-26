"""Televisions among the user's devices."""
import httpx

from test_auth import srv  # noqa: F401


def test_television(srv):  # noqa: F811
    base, tmp = srv
    ua = "Mozilla/5.0 (Linux; Android 12; {} Build/STT2.220929.001; wv) AppleWebKit/537.36 Chrome/143.0 Mobile Safari/537.36 HousecontrolApp/0.1.28 TV"
    a = httpx.Client(base_url=base)
    assert a.post("/api/auth/setup", json={"username": "ondra", "password": "noveheslo22"}).status_code == 200
    a.post("/api/users", json={"username": "eva", "password": "evinoheslo1", "role": "user"})

    def tv(model):
        c = httpx.Client(base_url=base, headers={"User-Agent": ua.format(model)})
        assert c.post("/api/auth/login", json={"username": "eva", "password": "evinoheslo1"}).status_code == 200
        assert c.get("/api/overview").status_code == 200
        return c
    assert a.get("/api/overview").status_code == 200
    assert a.get("/api/presence").json()["screens"] == []  # a browser is not a television
    t = tv("PHILIPS TV")
    t.get("/api/overview")
    p = t.get("/api/presence").json()
    (s,) = p["screens"]
    assert (s["name"], s["user"], s["here"]) == ("PHILIPS TV", "eva", True) and s["age"] < 5
    assert p["devices"] == [] and a.get("/api/presence").json()["screens"][0]["here"] is False
    r = a.put(f"/api/presence/devices/{s['id']}", json={"name": "Obývák"})
    assert r.json()["screens"][0]["name"] == "Obývák"
    # signed in again = the same one; another one that is on at the same time is new
    t.post("/api/auth/logout")
    t = tv("PHILIPS TV")
    assert [x["id"] for x in t.get("/api/presence").json()["screens"]] == [s["id"]]
    tv("PHILIPS TV")
    assert len(t.get("/api/presence").json()["screens"]) == 2
    # removed = signed out
    assert len(a.delete(f"/api/presence/devices/{s['id']}").json()["screens"]) == 1
    assert t.get("/api/overview").status_code == 401
    a.delete("/api/users/eva")
    assert a.get("/api/presence").json()["screens"] == []
