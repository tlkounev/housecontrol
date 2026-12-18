from app.selfupdate import split_ref, vtuple
from app.updater import build_create, demux

OLD = {
    "Id": "abcdef1234567890" * 4,
    "Name": "/housecontrol-backend-1",
    "Image": "sha256:old",
    "Config": {
        "Hostname": "abcdef123456",
        "Image": "ghcr.io/tlkounev/housecontrol-backend:latest",
        "Env": ["MQTT_HOST=mosquitto", "TZ=Europe/Prague", "PATH=/usr/local/bin", "HTTP_PORT=8000"],
        "Cmd": ["sh", "-c", "uvicorn"],
        "Labels": {"com.docker.compose.service": "backend", "com.docker.compose.image": "sha256:old",
                   "org.opencontainers.image.version": "0.1.2"},
        "Healthcheck": {"Test": ["CMD", "x"]},
    },
    "HostConfig": {"NetworkMode": "housecontrol_default", "Binds": ["/srv/hc/backend:/data"],
                   "PortBindings": {"8000/tcp": [{"HostPort": "8100"}]}, "RestartPolicy": {"Name": "unless-stopped"}},
    "NetworkSettings": {"Networks": {
        "housecontrol_default": {"Aliases": ["housecontrol-backend-1", "backend", "abcdef123456"], "NetworkID": "n1", "IPAddress": "172.18.0.4"},
        "other": {"Aliases": None, "NetworkID": "n2"}}},
}
OLD_IMG = {"Id": "sha256:old", "Config": {
    "Env": ["PATH=/usr/local/bin", "HTTP_PORT=8000", "TZ=Europe/Prague"], "Cmd": ["sh", "-c", "uvicorn"],
    "Labels": {"org.opencontainers.image.version": "0.1.2"}, "Healthcheck": {"Test": ["CMD", "x"]}}}
NEW_IMG = {"Id": "sha256:new", "Config": {"Labels": {"org.opencontainers.image.version": "0.1.3"}}}


def test_build_create_keeps_user_settings_and_drops_image_defaults():
    body, extra = build_create(OLD, OLD_IMG, NEW_IMG, "ghcr.io/tlkounev/housecontrol-backend:latest")
    assert body["Image"] == "ghcr.io/tlkounev/housecontrol-backend:latest"
    assert body["Env"] == ["MQTT_HOST=mosquitto"]  # TZ equal to the image default -> new image default applies
    assert "Cmd" not in body and "Healthcheck" not in body and "Hostname" not in body
    assert body["Labels"] == {"com.docker.compose.service": "backend", "com.docker.compose.image": "sha256:new"}
    assert body["HostConfig"]["PortBindings"] == {"8000/tcp": [{"HostPort": "8100"}]}
    ep = body["NetworkingConfig"]["EndpointsConfig"]
    assert list(ep) == ["housecontrol_default"]
    assert ep["housecontrol_default"] == {"Aliases": ["housecontrol-backend-1", "backend"]}
    assert extra == [("other", {})]


def test_helpers():
    assert split_ref("ghcr.io/a/b:latest") == ("ghcr.io/a/b", "latest")
    assert split_ref("localhost:5000/a/b") == ("localhost:5000/a/b", "latest")
    assert split_ref("a/b@sha256:1") == ("a/b@sha256:1", None)
    assert vtuple("0.1.10") > vtuple("0.1.9")
    assert demux(b"\x01\x00\x00\x00\x00\x00\x00\x03abc") == "abc"
