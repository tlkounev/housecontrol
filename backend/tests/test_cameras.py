"""Cameras and doorbells: where the picture may come from, one stream for more people, who is told about a ring and who gets its picture."""
import asyncio
import io
import json
import struct
import sys
import time

import pytest
from fastapi.testclient import TestClient

from app import camera_worker, cameras, main, things
from app.plugins import PluginError

JPEG = b"\xff\xd8\xff" + b"x" * 50
CAM = {"id": "c", "plugin": "camera", "kind": "camera", "name": "Yard", "config": {"host": "192.168.1.60", "user": "a b", "password": "p@ss/1"}, "info": {"can": []}}


def block(kind: str, data: bytes = b"") -> tuple[str, bytes]:
    return kind, struct.pack(">I", len(data)) + kind.encode() + data


class Plugs:
    """What cameras need of app.plugins"""
    def __init__(self, answer):
        self.answer, self.asked = answer, 0

    async def call(self, pid, fn, device, *args):
        assert (pid, fn) == ("camera", "camera.source")
        self.asked += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    @staticmethod
    def _full(d):
        return d["config"]

    def allowed_hosts(self, pid):
        return {"192.168.1.60"}

    async def _resolve(self, host, port, local):
        return host


def test_only_to_the_camera_itself():
    async def go(**answer):
        c = cameras.Cameras(Plugs({"user": "a b", "password": "p@ss/1", **answer}))
        return c.stream_url(await c.source(CAM))
    assert asyncio.run(go(stream="rtsp://192.168.1.60/live?a=1&b=2")) == "rtsp://a%20b:p%40ss%2F1@192.168.1.60:554/live?a=1&b=2"
    assert asyncio.run(go(stream="rtsp://192.168.1.60:8554/a b\r\nX: y")) .startswith("rtsp://a%20b:p%40ss%2F1@192.168.1.60:8554/a%20b")
    for bad in ("file:///etc/passwd", "rtsp://192.168.1.61/x", "http://192.168.1.60/x", "concat:a|b", "rtsp://192.168.1.60:x/", ""):
        with pytest.raises(cameras.CameraError):
            asyncio.run(go(stream=bad))
    assert "file" not in camera_worker.OPTIONS["protocol_whitelist"] and "http" not in camera_worker.OPTIONS["protocol_whitelist"]


def test_one_picture_for_everybody(monkeypatch):
    runs = []

    async def worker(url, mode):
        runs.append(mode)
        await asyncio.sleep(0.02)
        yield block("J", JPEG)
    monkeypatch.setattr(cameras, "worker", worker)

    async def go():
        c = cameras.Cameras(Plugs({"stream": "rtsp://192.168.1.60/live"}))
        got = await asyncio.gather(*(c.picture(CAM) for _ in range(5)))
        assert {x[0] for x in got} == {JPEG} and runs == ["picture"]
        await c.picture(CAM)
        assert len(runs) == 1
        await c.picture(CAM, True)  # somebody rings: a new one
        assert len(runs) == 2
        other = {**CAM, "config": {**CAM["config"], "password": "new"}}
        await c.source(other)
        assert c.plugins.asked == 2  # changed settings are used at once
    asyncio.run(go())


def test_why_there_is_no_picture(monkeypatch):
    async def worker(url, mode):
        yield block("E", b"login")
    monkeypatch.setattr(cameras, "worker", worker)

    async def go(answer):
        c = cameras.Cameras(Plugs(answer))
        with pytest.raises(cameras.CameraError) as e:
            await c.picture(CAM)
        with pytest.raises(cameras.CameraError):
            await c.picture(CAM)
        assert c.plugins.asked == 1  # not asked again at once
        with pytest.raises(cameras.CameraError):
            await c.live(CAM)
        await c.close()
        return str(e.value)
    assert asyncio.run(go({"stream": "rtsp://192.168.1.60/live"})) == cameras.WHY["login"]
    assert asyncio.run(go(PluginError("Kamera spí"))) == "Kamera spí"


def test_one_stream_for_more_people(monkeypatch):
    started, closed = [], []
    monkeypatch.setattr(cameras, "LINGER", 0.05)

    async def worker(url, mode):
        started.append(url)
        try:
            yield block("H", b"{}")
            yield block("I", b"init")
            n = 0
            while True:
                yield block("F" if n % 5 else "K", str(n).encode())
                n += 1
                await asyncio.sleep(0.005)
        finally:
            closed.append(url)
    monkeypatch.setattr(cameras, "worker", worker)

    async def read(blocks, n):
        out = []
        async for b in blocks:
            out.append(chr(b[4]))
            if len(out) == n:
                break
        await blocks.aclose()
        return "".join(out)

    async def go():
        c = cameras.Cameras(Plugs({"stream": "rtsp://192.168.1.60/live"}))
        a = await c.live(CAM)
        first = asyncio.create_task(read(a, 20))
        await asyncio.sleep(0.06)
        assert (await read(await c.live(CAM), 4)).startswith("HIK")  # whoever comes later starts with a whole picture
        assert (await first)[:5] == "HIKFF" and len(started) == 1
        await asyncio.sleep(0.3)
        assert closed and c.streams["c"].ended  # nobody watches
        b = await c.live(CAM)
        assert len(started) == 2
        await b.aclose()
        await c.close()
    asyncio.run(go())


def test_a_slow_connection_goes_on_from_a_whole_picture():
    async def go():
        w = cameras.Watcher()
        for i in range(cameras.QUEUE + 50):
            w.give("K" if i == 0 else "F", b"%d" % i)
        assert w.waits and w.q.qsize() == cameras.QUEUE
        while not w.q.empty():
            w.q.get_nowait()
        w.give("F", b"late")
        assert w.q.empty()
        w.give("K", b"new")
        assert w.q.get_nowait() == b"new" and not w.waits
    asyncio.run(go())


def test_the_process_repacks_the_video(monkeypatch, tmp_path):
    av = pytest.importorskip("av")
    f = tmp_path / "x.mp4"
    with av.open(str(f), "w") as box:
        v = box.add_stream("libx264", rate=10, options={"g": "5", "tune": "zerolatency", "preset": "ultrafast"})
        v.width, v.height, v.pix_fmt = 320, 240, "yuv420p"
        for i in range(12):
            frame = av.VideoFrame(320, 240, "yuv420p")
            for p in frame.planes:
                p.update(bytes([i * 20 % 255]) * p.buffer_size)
            box.mux(v.encode(frame))
        box.mux(v.encode(None))
    monkeypatch.setattr(camera_worker, "OPTIONS", {})

    def run(what):
        class Std:
            buffer = io.BytesIO()
        monkeypatch.setattr(sys, "stdout", Std)
        what(str(f))
        raw, out = Std.buffer.getvalue(), []
        while raw:
            n = struct.unpack(">I", raw[:4])[0]
            out.append((chr(raw[4]), raw[5:5 + n]))
            raw = raw[5 + n:]
        return out
    got = run(camera_worker.live)
    monkeypatch.undo()
    kinds = "".join(k for k, _ in got)
    assert kinds.startswith("HIKFFFFK") and set(kinds) == set("HIKF")
    assert json.loads(got[0][1])["video"].startswith('video/mp4; codecs="avc1.')
    with av.open(io.BytesIO(b"".join(d for k, d in got if k in "IKF"))) as box:
        assert sum(1 for _ in box.decode(video=0)) >= 11


@pytest.fixture
def house(monkeypatch):
    s = main.store.data
    for k, v in {"things": [], "devices": [dict(CAM), {"id": "g", "plugin": "p", "kind": "gate", "name": "Gate", "config": {}, "tile": True},
                                           {"id": "r", "plugin": "p", "kind": "remote", "name": "Button", "config": {}}],
                 "rooms": [], "layouts": {}, "hidden": {}, "langs": {"Eva": "en"},
                 "notify": {"devices": {}, "users": {"Petr": {"ready": {"doorbell": False}, "rules": [], "quiet": None}}}}.items():
        monkeypatch.setitem(s, k, v)
    monkeypatch.setattr(main.store, "save", lambda: None)
    monkeypatch.setattr(main.notify.box, "save", lambda: None)
    monkeypatch.setitem(main.notify.box.data, "messages", {})
    monkeypatch.setattr(main.sink, "things", {"c": {"online": True}})
    monkeypatch.setattr(main.doorbells, "rang", {})
    monkeypatch.setattr(main.doorbells, "shots", {})

    monkeypatch.setattr(main.access, "is_admin", lambda user: user != "Tom")

    async def picture(d, now=False):
        return JPEG, time.time()
    monkeypatch.setattr(main.cameras, "picture", picture)
    main.app.dependency_overrides |= {main.admin: lambda: "me", main.auth: lambda: "me"}
    with TestClient(main.app) as c:
        yield s, c
    main.app.dependency_overrides.clear()


def bell(c, **more):
    return c.post("/api/things", json={"kind": "doorbell", "name": "Door", **more}).json()["key"].split(":")[1]


def test_a_ring_reaches_those_who_see_it(house):
    s, c = house
    tid = bell(c, device="c", gate="g")
    _, eva = main.notify.register("phone", "Eva")
    _, petr = main.notify.register("phone", "Petr")   # he has turned it off
    _, tom = main.notify.register("phone", "Tom")
    s["hidden"]["Tom"] = ["thing:" + tid]
    path = c.get(f"/api/things/{tid}/ring").json()["path"]
    assert c.get(path).json() == {"ok": True} and c.post("/api/ring/wrong").status_code == 404
    c.post(path)  # pressed again at once: still one ring

    def pull(token):
        return c.post("/api/notify/pull", json={}, headers={"Authorization": "Bearer " + token}).json()["items"]
    got = pull(eva)
    assert [(m["title"], m["text"], m["open"], m["quiet"]) for m in got] == [("Door", "Somebody is ringing", "thing:" + tid, False)]
    assert pull(petr) == [] and pull(tom) == []
    url = "/api/notify/picture/" + got[0]["picture"]
    r = c.get(url, headers={"Authorization": "Bearer " + eva})
    assert r.content == JPEG and r.headers["content-type"] == "image/jpeg"
    assert c.get(url).status_code == 401 and c.get(url, headers={"Authorization": "Bearer " + tom}).status_code == 404
    v = main.thing_views()[0]
    assert v["ring"] is True and v["gate"] == "g" and "token" not in v
    main.doorbells.shots = {k: (x[0] - cameras.SHOT - 1, *x[1:]) for k, x in main.doorbells.shots.items()}
    assert c.get(url, headers={"Authorization": "Bearer " + eva}).status_code == 404


def test_what_rings(house, monkeypatch):
    s, c = house
    rang = []
    monkeypatch.setattr(main.doorbells, "ring", lambda t: rang.append(t["id"]))
    tid = bell(c, device="c")
    asyncio.run(main.buttons.do["ring"](tid, {}))  # a button, see test_buttons.py
    main.sink.thing_state("c", {"online": True, "ring": True})
    main.sink.thing_state("c", {"online": True, "ring": True})  # asked again, it still holds
    assert rang == [tid, tid]
    main.sink._thing("camera", "camera", "c", {"ring": True})  # said by the plugin: another one
    assert rang == [tid] * 3


def test_a_doorbell_without_a_camera(house):
    s, c = house
    tid = bell(c)
    assert c.post(f"/api/things/{tid}/ring").json()["ring"] is True
    facts = {f["id"]: f["props"] for f in main.notify_mod.facts(main.notify_state())}
    assert facts["thing:" + tid] == {"ring": True}
    assert c.get(f"/api/things/{tid}/picture").status_code == 409
    for bad in ({"gate": "c"}, {"gate": "r"}):
        assert c.put(f"/api/things/{tid}", json={"name": "Door", "device": None, **bad}).status_code == 400
    token = s["things"][0]["token"]
    assert c.put(f"/api/things/{tid}", json={"name": "Front door", "device": "c"}).status_code == 200
    assert s["things"][0]["token"] == token
    assert c.get(f"/api/things/{tid}/picture").content == JPEG


def test_a_plain_camera_does_not_ring(house):
    s, c = house
    tid = c.post("/api/things", json={"kind": "camera", "name": "Yard", "device": "c"}).json()["key"].split(":")[1]
    assert c.get(f"/api/things/{tid}/ring").status_code == 404 and c.post(f"/api/things/{tid}/ring").status_code == 404
    main.sink.thing_state("c", {"online": True, "ring": True, "motion": True})
    v = main.thing_views()[0]
    assert "ring" not in v and v["motion"] is True and things.takes("doorbell") == "camera"


def test_the_plugin_finds_the_picture_by_onvif(tmp_path, monkeypatch):
    """A camera whose clock is an hour off and which gives addresses of another network"""
    import base64
    import datetime
    import hashlib
    import re
    from pathlib import Path

    from app.plugin_devices import PluginDevices
    from app.plugins import Plugins
    from app.registry import Registry
    from app.store import Store
    store = Store(tmp_path / "c.json")
    pl = Plugins(store, tmp_path, "http://127.0.0.1:1/c.json", PluginDevices(store, Registry()), None)
    hour = datetime.timedelta(hours=1)

    async def request(pid, arg):
        b, now = bytes.fromhex(arg["body"]).decode(), datetime.datetime.now(datetime.timezone.utc) + hour
        if ":2020/" not in arg["url"]:
            raise PluginError("nobody here")

        def got(tag):
            return (re.search(f"<{tag}[^>]*>([^<]*)</{tag}>", b) or ["", ""])[1]

        def answer(x, status=200):
            return {"status": status, "headers": {}, "body": f'<e:Envelope xmlns:e="e"><e:Body>{x}</e:Body></e:Envelope>'.encode().hex()}
        if "GetSystemDateAndTime" in b:
            return answer("<tt:UTCDateTime>" + "".join(f"<tt:{k}>{getattr(now, k.lower())}</tt:{k}>" for k in
                                                       ("Hour", "Minute", "Second", "Year", "Month", "Day")) + "</tt:UTCDateTime>")
        at = got("Created")
        digest = base64.b64encode(hashlib.sha1(base64.b64decode(got("Nonce")) + at.encode() + b"p&ss").digest()).decode()
        late = abs((datetime.datetime.fromisoformat(at.replace("Z", "+00:00")) - now).total_seconds())
        if got("Password") != digest or late > 5:
            return answer("<e:Value>ter:NotAuthorized</e:Value>", 400)
        if "GetCapabilities" in b:
            return answer("<tt:Media><tt:XAddr>http://10.1.1.1:2020/onvif/media</tt:XAddr></tt:Media>")
        if "GetProfiles" in b:
            return answer("".join(f'<trt:Profiles token="{t}"><tt:VideoEncoderConfiguration token="v"><tt:Encoding>{c}</tt:Encoding><tt:Resolution>'
                                  f"<tt:Width>{w}</tt:Width></tt:Resolution></tt:VideoEncoderConfiguration></trt:Profiles>"
                                  for t, c, w in (("sub", "H264", 640), ("main", "H265", 3840), ("hd", "H264", 1920))))
        if "GetStreamUri" in b:
            return answer(f"<tt:Uri>rtsp://10.1.1.1:554/{got('ProfileToken')}?a=1&amp;b=2</tt:Uri>")
        return answer("<e:Fault/>", 500)

    async def go():
        await pl.install((Path(__file__).parents[2] / "plugins/camera.js").read_text(encoding="utf-8"), "catalog")
        monkeypatch.setattr(pl, "request", request)
        conf = {"host": "192.168.1.60", "user": "admin", "password": "p&ss", "quality": "middle"}
        ask = lambda **x: pl.call("camera", "camera.source", {**conf, **x})  # noqa: E731
        try:
            assert (await pl.test("camera", conf, kind="camera"))["values"] == {"online": True}
            assert await ask() == {"user": "admin", "password": "p&ss", "stream": "rtsp://192.168.1.60:554/hd?a=1&b=2"}
            assert "/main?" in (await ask(quality="best"))["stream"] and "/sub?" in (await ask(quality="small"))["stream"]
            own = await ask(stream="rtsp://me:x%40y@192.168.1.60:8554/a", snapshot="http://192.168.1.60/now.jpg")
            assert own == {"user": "me", "password": "x@y", "stream": "rtsp://192.168.1.60:8554/a", "snapshot": "http://192.168.1.60/now.jpg"}
            with pytest.raises(PluginError, match="jméno nebo heslo"):
                await pl.test("camera", {**conf, "password": "bad"}, kind="camera")
            with pytest.raises(PluginError, match="rtsp://"):
                await ask(stream="http://192.168.1.60/")
        finally:
            await pl.close()
    asyncio.run(go())


def test_a_camera_tells_motion_and_a_ring(tmp_path, monkeypatch):
    """The events of ONVIF: kept by the camera, fetched by us"""
    import re
    from pathlib import Path

    from app.plugin_devices import PluginDevices
    from app.plugins import Plugins
    from app.registry import Registry
    from app.store import Store
    store = Store(tmp_path / "c.json")
    pl = Plugins(store, tmp_path, "http://127.0.0.1:1/c.json", PluginDevices(store, Registry()), None)
    asked, waiting, rings = [], asyncio.Queue(), []
    pl.sink.on_ring = rings.append

    def message(topic, name, value, how="Changed"):
        return (f'<n:NotificationMessage><n:Topic Dialect="x">tns1:{topic}</n:Topic><n:Message><tt:Message UtcTime="x" PropertyOperation="{how}">'
                f'<tt:Source><tt:SimpleItem Name="Token" Value="1"/></tt:Source><tt:Data><tt:SimpleItem Name="{name}" Value="{value}"/></tt:Data></tt:Message>'
                "</n:Message></n:NotificationMessage>")

    async def request(pid, arg):
        b = bytes.fromhex(arg["body"]).decode()
        name = re.search(r"<s:Body><(\w+)", b)[1]
        asked.append((name, arg["url"]))

        def answer(x, status=200):
            return {"status": status, "headers": {}, "body": f'<e:Envelope xmlns:e="e"><e:Body>{x}</e:Body></e:Envelope>'.encode().hex()}
        if name == "GetCapabilities" and "Events" in b:
            return answer("<tt:Events><tt:XAddr>http://10.1.1.1/onvif/events</tt:XAddr></tt:Events>")
        if name == "CreatePullPointSubscription":
            assert "CreatePullPointSubscriptionRequest</Action>" in b
            return answer("<t:SubscriptionReference><a:Address>http://10.1.1.1/onvif/sub?id=1&amp;x=2</a:Address></t:SubscriptionReference>")
        if name == "PullMessages":
            x = await waiting.get()
            return answer(x) if x is not None else answer("<e:Fault><e:Reason/></e:Fault>", 400)
        return answer("<x/>")

    async def until(f):
        for _ in range(200):
            if f():
                return
            await asyncio.sleep(0.02)
        raise AssertionError("nothing")

    async def go():
        await pl.install((Path(__file__).parents[2] / "plugins/camera.js").read_text(encoding="utf-8"), "catalog")
        monkeypatch.setattr(pl, "request", request)
        d = pl.save_device("camera", "camera", "Zvonek", {"host": "192.168.1.60"})
        d = pl.devices[0]
        st = lambda: pl.sink.things.get(d["id"], {})  # noqa: E731
        waiting.put_nowait(message("RuleEngine/CellMotionDetector/Motion", "IsMotion", "false", "Initialized") + message(
            "RuleEngine/MyRuleDetector/Visitor", "State", "true", "Initialized"))
        pl.asked[d["id"]] = time.time() + 1000
        task = asyncio.create_task(pl.poll())
        try:
            await asyncio.sleep(0.3)
            assert not asked  # nobody has a tile for it
            store.data["things"] = [{"id": "t", "kind": "doorbell", "name": "Zvonek", "device": d["id"]}]
            await until(lambda: st().get("motion") is False)
            assert not rings and ("PullMessages", "http://192.168.1.60:80/onvif/sub?id=1&x=2") in asked
            waiting.put_nowait(message("RuleEngine/CellMotionDetector/Motion", "IsMotion", "true"))
            await until(lambda: st().get("motion") is True)
            for n in (1, 2):
                waiting.put_nowait(message("RuleEngine/MyRuleDetector/Visitor", "State", "true"))
                await until(lambda n=n: len(rings) == n)
            waiting.put_nowait(message("RuleEngine/MyRuleDetector/Visitor", "State", "false") + message("Device/Trigger/DigitalInput", "LogicalState", "true"))
            waiting.put_nowait(message("VideoSource/MotionAlarm", "State", "0"))
            await until(lambda: st().get("motion") is False)
            assert len(rings) == 2 and [n for n, _ in asked].count("CreatePullPointSubscription") == 1
            # the button of the doorbell is wired to an input of the camera
            store.data["devices"][0]["config"]["input"] = "yes"
            await asyncio.sleep(1.2)
            waiting.put_nowait(message("Device/Trigger/DigitalInput", "LogicalState", "true"))
            waiting.put_nowait(message("Device/Trigger/DigitalInput", "LogicalState", "true"))
            await until(lambda: len(rings) >= 3)
            store.data["things"] = []
            await asyncio.sleep(1.2)
            n = len(asked)
            waiting.put_nowait("")
            waiting.put_nowait("")
            await asyncio.sleep(0.3)
            assert len(asked) <= n + 1
        finally:
            task.cancel()
            await pl.close()
    asyncio.run(go())
