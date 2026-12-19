from app.firmware import fw_tuple


def test_fw_tuple():
    assert fw_tuple("0.1.10") > fw_tuple("0.1.9") >= (0, 1, 9)
    assert fw_tuple("dev-abc") == fw_tuple(None) == (0, 0, 0)


def test_push_to_module(tmp_path):
    """The backend uploads the firmware to /update like the module's own web page does."""
    import asyncio
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from app.firmware import push_to_module
    got = {}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers["Content-Length"])
            got["body"] = self.rfile.read(n)
            got["auth"] = self.headers.get("Authorization")
            ok = b"signed" in got["body"]
            msg = b"Update Success! Rebooting..." if ok else b"Update error: Signature verification failed"
            self.send_response(200 if ok else 400)
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/update"
    f = tmp_path / "slwf01pro-0.1.14.bin"
    f.write_bytes(b"\xe9 signed image")
    asyncio.run(push_to_module(f, url, ("admin", "pw")))
    assert b'name="firmware"' in got["body"] and got["auth"].startswith("Basic ")
    f.write_bytes(b"\xe9 other image")
    try:
        asyncio.run(push_to_module(f, url, None))
        raise AssertionError("no error")
    except RuntimeError as e:
        assert "Signature verification failed" in str(e)
    srv.shutdown()
