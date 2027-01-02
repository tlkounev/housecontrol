"""Picture of one camera, run as a process of its own (python -m app.camera_worker): a stream the library chokes on ends this process, not
the backend. Nothing is re-encoded but sound a browser does not know, so even a small server manages several cameras.

In: one line of JSON {"url", "mode": "live"|"picture"} – the address may hold a password, so it never goes to the command line.
Out: blocks of <length of the data, 4 bytes><type, 1 byte><data>:
  H mime types with codecs (JSON), I start of the file with the picture, K its piece that begins with a whole picture,
  F any other piece of it, i start of the file with the sound, f its piece, J a picture (JPEG), E what is wrong: login, codec, offline.
The same blocks go to the browser."""
from __future__ import annotations

import json
import struct
import sys
from fractions import Fraction
from typing import Any

import av

OPTIONS = {"rtsp_transport": "tcp", "protocol_whitelist": "rtsp,rtsps,tcp,tls,crypto", "fflags": "nobuffer", "probesize": "1000000",
           "analyzeduration": "3000000"}
TIMEOUT = (10.0, 10.0)
PICTURE = 1280  # px, width of a picture taken from the stream


def put(kind: bytes, data: bytes) -> None:
    sys.stdout.buffer.write(struct.pack(">I", len(data)) + kind + data)
    sys.stdout.buffer.flush()


def boxes(data: bytes, start: int = 0, end: int | None = None):
    """Boxes of an MP4: (name, start of the content, end)."""
    end = len(data) if end is None else end
    while start + 8 <= end:
        size = struct.unpack_from(">I", data, start)[0]
        if size < 8 or start + size > end:
            return
        yield data[start + 4:start + 8], start + 8, start + size
        start += size


def starts(moof: bytes) -> bool:
    """Whether the piece begins with a picture that needs no other before it."""
    default = 0
    for name, a, b in boxes(moof, 8):
        for n, x, _ in boxes(moof, a, b) if name == b"traf" else ():
            flags = struct.unpack_from(">I", moof, x)[0] & 0xffffff
            if n == b"tfhd" and flags & 0x20:
                at = x + 8 + sum(size for bit, size in ((1, 8), (2, 4), (8, 4), (16, 4)) if flags & bit)
                default = struct.unpack_from(">I", moof, at)[0]
            elif n == b"trun":
                at = x + 8 + (4 if flags & 1 else 0)
                if flags & 4:
                    default = struct.unpack_from(">I", moof, at)[0]
                elif flags & 0x400:
                    default = struct.unpack_from(">I", moof, at + (4 if flags & 0x100 else 0) + (4 if flags & 0x200 else 0))[0]
                return not default & 0x10000
    return False


class Out:
    """What the library writes, cut into the start of the file and pieces. Picture and sound are two files: together in one the library
    counts wrong lengths of the pieces."""

    def __init__(self, sound: bool = False) -> None:
        self.buf, self.head, self.moof, self.sound = b"", b"", b"", sound

    def write(self, data: bytes) -> int:
        self.buf += bytes(data)
        while len(self.buf) >= 8:
            size = struct.unpack_from(">I", self.buf)[0]
            if size < 8:
                raise ValueError("bad box")
            if len(self.buf) < size:
                break
            box, self.buf = self.buf[:size], self.buf[size:]
            name = box[4:8]
            if name in (b"ftyp", b"moov"):
                self.head += box
                if name == b"moov":
                    put(b"i" if self.sound else b"I", self.head)
            elif name == b"moof":
                self.moof = box
            elif name == b"mdat" and self.moof:
                put(b"f" if self.sound else b"K" if starts(self.moof) else b"F", self.moof + box)
                self.moof = b""
        return len(data)


def file(sound: bool = False) -> Any:
    return av.open(Out(sound), "w", format="mp4", options={"movflags": "frag_every_frame+empty_moov+default_base_moof"})


def codec(s: Any) -> str:
    """Name of the codec as browsers want it."""
    x = bytes(s.codec_context.extradata or b"")
    if s.codec_context.name == "h264":
        if x[:1] == b"\x01":
            return f"avc1.{x[1:4].hex()}"
        for i in range(len(x) - 6):  # as it comes from the camera: 00 00 01 <NAL 7> profile, constraints, level
            if x[i:i + 3] == b"\0\0\x01" and x[i + 3] & 31 == 7:
                return f"avc1.{x[i + 4:i + 7].hex()}"
        return "avc1.64001f"
    c = s.codec_context
    main10 = "10" in str(c.pix_fmt or "")
    level = c.level if getattr(c, "level", 0) and 30 <= c.level <= 186 else 120
    return f"hvc1.{'2.4' if main10 else '1.6'}.L{level}.B0"


def source(url: str) -> Any:
    box = av.open(url, options=OPTIONS, timeout=TIMEOUT)
    if not box.streams.video:
        raise ValueError("no picture")
    return box


def picture(url: str) -> None:
    with source(url) as box:
        v = box.streams.video[0]
        v.codec_context.skip_frame = "NONKEY"
        for frame in box.decode(v):
            put(b"J", jpeg(frame))
            return
    raise ValueError("no picture")


def jpeg(frame: Any) -> bytes:
    w = min(PICTURE, frame.width) // 2 * 2
    h = frame.height * w // frame.width // 2 * 2
    enc = av.CodecContext.create("mjpeg", "w")
    enc.width, enc.height, enc.pix_fmt, enc.time_base = w, h, "yuvj420p", Fraction(1, 25)
    enc.options = {"qmin": "4", "qmax": "6"}
    small = frame.reformat(w, h, "yuvj420p")
    small.pts = 0
    return b"".join(bytes(p) for p in [*enc.encode(small), *enc.encode(None)])


def live(url: str) -> None:
    with source(url) as box:
        v = box.streams.video[0]
        if v.codec_context.name not in ("h264", "hevc"):
            raise ValueError(f"codec {v.codec_context.name}")
        a = next(iter(box.streams.audio), None)
        video = file()
        vo = video.add_stream_from_template(v)
        if v.codec_context.name == "hevc":
            vo.codec_context.codec_tag = "hvc1"
        mime = {"video": f'video/mp4; codecs="{codec(v)}"'}
        audio = ao = turn = None
        if a is not None:
            try:
                audio = file(True)
                ao = audio.add_stream("aac", rate=a.codec_context.sample_rate if a.codec_context.sample_rate >= 8000 else 16000)
                ao.codec_context.layout = "mono"
                turn = av.AudioResampler("fltp", "mono", ao.codec_context.sample_rate, 1024)
                mime["audio"] = 'audio/mp4; codecs="mp4a.40.2"'
            except (ValueError, av.FFmpegError):
                a = None
        put(b"H", json.dumps(mime).encode())
        zero, last, heard = None, None, 0  # the first whole picture is time 0 of both files
        for p in box.demux([s for s in (v, a) if s is not None]):
            if not p.size:
                continue
            t = p.dts if p.dts is not None else p.pts
            if p.stream is v:
                if zero is None:
                    if not p.is_keyframe:
                        continue
                    zero = (t or 0) * p.time_base
                t = (last if t is None else t - int(zero / p.time_base)) if last is not None else 0
                if last is not None and t <= last:  # the clock of the camera went back or is missing
                    t = last + 1
                later = p.pts - p.dts if p.pts is not None and p.dts is not None else 0
                p.dts, p.pts = t, t + max(later, 0)
                last = t
                p.stream = vo
                video.mux(p)
            elif zero is not None:
                try:
                    for f in p.decode():
                        for small in turn.resample(f):
                            at = int((small.pts * small.time_base - zero) * small.sample_rate)
                            if at >= heard - 64:
                                small.pts, small.time_base = max(at, heard), Fraction(1, small.sample_rate)
                                heard = small.pts + 1024
                                audio.mux(ao.encode(small))
                except (av.FFmpegError, TypeError):
                    continue


def main() -> None:
    av.logging.set_level(None)
    job = json.loads(sys.stdin.readline())
    try:
        (picture if job["mode"] == "picture" else live)(job["url"])
    except BrokenPipeError:
        return
    except Exception as e:  # noqa: BLE001 – whatever it was, the backend is told and the process ends
        login = isinstance(e, av.HTTPUnauthorizedError | av.PermissionError)
        kind = "login" if login else "codec" if str(e).startswith("codec") else "offline"
        put(b"E", kind.encode())


if __name__ == "__main__":
    main()
