"""One plugin in its own process: a QuickJS engine with nothing but the "hc" object (plugin_prelude.js).

Started by plugins.py as `python -I plugin_worker.py`; talks JSON lines over stdin/stdout. The engine has no files,
network or system calls; a request for a connection is only a message to the backend, which decides. The process
limits below are the second line of defence. After every handled message the worker says "idle"; when it does not come
in time (endless loop), the backend kills the process."""
import hashlib
import hmac
import json
import os
import resource
import secrets
import sys
from pathlib import Path

import quickjs
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

JS_MEMORY = 32 << 20
JS_STACK = 512 * 1024
HASHES = {"md5", "sha1", "sha256", "sha512"}


def crypto(op: str, a: str, b: str = "", c: str = "", d: str = "") -> str:
    """Hex in, hex out; an error comes back as "!text" (an exception would lose it on the way to JS)."""
    try:
        if op == "random":
            return secrets.token_hex(max(1, min(int(a), 1024)))
        x = bytes.fromhex(a)
        if op in HASHES:
            return hashlib.new(op, x).hexdigest()
        if op.startswith("hmac-") and op[5:] in HASHES:
            return hmac.new(bytes.fromhex(b), x, op[5:]).hexdigest()
        if op in ("aes-gcm-encrypt", "aes-gcm-decrypt"):
            gcm = AESGCM(bytes.fromhex(b))
            return (gcm.encrypt if op.endswith("encrypt") else gcm.decrypt)(bytes.fromhex(c), x, bytes.fromhex(d)).hex()
        if op in ("aes-cbc-encrypt", "aes-cbc-decrypt", "aes-ecb-encrypt", "aes-ecb-decrypt"):
            # ECB only because devices use it; what a plugin talks to is not our choice
            mode = modes.CBC(bytes.fromhex(c)) if "cbc" in op else modes.ECB()  # noqa: S305
            cipher, pad = Cipher(algorithms.AES(bytes.fromhex(b)), mode), padding.PKCS7(128)
            if op.endswith("encrypt"):
                p, e = pad.padder(), cipher.encryptor()
                return (e.update(p.update(x) + p.finalize()) + e.finalize()).hex()
            dec, u = cipher.decryptor(), pad.unpadder()
            return (u.update(dec.update(x) + dec.finalize()) + u.finalize()).hex()
        return "!unknown operation"
    except Exception as e:
        return f"!{type(e).__name__}: {e}"


def limits() -> None:
    for what, value in ((resource.RLIMIT_CORE, 0), (resource.RLIMIT_FSIZE, 0), (resource.RLIMIT_NPROC, 0),
                        (resource.RLIMIT_NOFILE, 16), (resource.RLIMIT_AS, 1 << 30)):
        try:
            resource.setrlimit(what, (value, value))
        except (OSError, ValueError):
            pass  # not every system allows all of them


def main() -> None:
    prelude = (Path(__file__).parent / "plugin_prelude.js").read_text(encoding="utf-8")
    out = os.fdopen(os.dup(1), "w", encoding="utf-8")

    def post(line: str) -> None:
        out.write(line.replace("\n", " ") + "\n")
        out.flush()
    ctx = quickjs.Context()
    ctx.set_memory_limit(JS_MEMORY)
    ctx.set_max_stack_size(JS_STACK)
    ctx.add_callable("__post", post)
    ctx.add_callable("__crypto", crypto)
    receive = ctx.eval(prelude)
    limits()
    for line in sys.stdin:
        m = json.loads(line)
        try:
            if m["t"] == "load":
                ctx.eval(m["source"])
            else:
                receive(line)
            n = 0
            while ctx.execute_pending_job():
                n += 1
                # an endless chain of promises can run out of memory without any error: the plugin would only stop answering
                if n % 1000 == 0 and ctx.memory()["malloc_size"] > JS_MEMORY * 0.9:
                    raise quickjs.JSException("došla paměť")
            if m["t"] == "load":
                post(json.dumps({"t": "loaded"}))
        except quickjs.JSException as e:
            post(json.dumps({"t": "fault", "error": str(e).strip()[:500].replace("null", "došla paměť")}))
        post(json.dumps({"t": "idle"}))


if __name__ == "__main__":
    main()
