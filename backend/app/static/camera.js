// Live picture of a camera: hcCamera(box, address, tell) shows it in the box and returns {stop, sound(on)}. Blocks of the stream are described
// in backend/app/camera_worker.py. Where the browser cannot play it, or before it starts, pictures follow one after another.
// tell(what): {live, sound: there is some, error: text or ""}
window.hcCamera = (box, address, tell) => {
  "use strict";
  const MS = window.ManagedMediaSource || window.MediaSource;
  const img = document.createElement("img"), video = document.createElement("video");
  img.alt = ""; img.hidden = true;
  Object.assign(video, {muted: true, autoplay: true, playsInline: true, disableRemotePlayback: true});
  video.hidden = true;
  box.replaceChildren(img, video);
  let over = false, live = false, pictures = false, cannot = !MS, abort = null, media = null, url = "", shown = "", tries = 0, timer = 0, picked = 0;
  const say = x => { if (!over) tell(x); };

  // --- pictures: until the video plays, or instead of it ---
  async function picture() {
    if (over || pictures || live || document.hidden) return;
    pictures = true;
    let wait = 700;
    try {
      const r = await fetch(address + "/picture", {cache: "no-store"});
      if (!r.ok) throw new Error(((await r.json().catch(() => null)) || {}).error || "HTTP " + r.status);
      const next = URL.createObjectURL(await r.blob());
      if (over) return URL.revokeObjectURL(next);
      await new Promise(ok => { img.onload = img.onerror = ok; img.src = next; });
      if (shown) URL.revokeObjectURL(shown);
      shown = next;
      img.hidden = live;
      say({error: ""});
    } catch (e) {
      wait = 4000;
      say({error: e.message});
    } finally { pictures = false; }
    clearTimeout(picked);
    if (!live && !over) picked = setTimeout(picture, cannot ? wait : Math.max(wait, 1500));
  }

  // --- video ---
  function clear() {
    if (abort) abort.abort();
    abort = null;
    video.hidden = true;
    img.hidden = !shown;
    live = false;
    if (url) { video.removeAttribute("src"); video.load(); URL.revokeObjectURL(url); url = ""; }
    media = null;
  }
  function again(wait) {
    clear();
    if (over) return;
    picture();
    clearTimeout(timer);
    if (!cannot) timer = setTimeout(start, wait);
  }
  // one of the two files, with the picture or with the sound
  function track(ms, mime) {
    const b = ms.addSourceBuffer(mime), q = [];
    const next = () => {
      if (b.updating || ms.readyState !== "open") return;
      try {
        const r = b.buffered;
        if (r.length && video.currentTime - r.start(0) > 30) return b.remove(0, video.currentTime - 10);
        if (q.length) b.appendBuffer(q.shift());
      } catch (e) { if (e.name !== "QuotaExceededError") again(1000); }
    };
    b.addEventListener("updateend", next);
    return {add: d => { q.push(d); if (q.length > 600) return again(500); next(); }, end: () => { const r = b.buffered; return r.length ? r.end(r.length - 1) : 0; }};
  }
  function follow(v) {  // near the present, also after the phone has slept or the connection was slow
    const r = video.buffered, end = v.end();
    if (!r.length) return;
    const from = r.start(r.length - 1);
    if (video.currentTime < from || end - video.currentTime > 3) video.currentTime = Math.max(from, end - 0.4);
    video.playbackRate = end - video.currentTime > 1.5 ? 1.1 : 1;
    if (video.paused && !document.hidden) video.play().catch(() => {});
  }
  async function start() {
    if (over || cannot || document.hidden) return;
    clear();
    const mine = abort = new AbortController();
    try {
      const r = await fetch(address + "/live", {cache: "no-store", signal: mine.signal});
      if (!r.ok || !r.body) throw new Error("live");
      const reader = r.body.getReader();
      let rest = new Uint8Array(0), v = null, a = null, ready = null;
      for (;;) {
        const {done, value} = await reader.read();
        if (done || mine.signal.aborted) break;
        let buf = value;
        if (rest.length) { buf = new Uint8Array(rest.length + value.length); buf.set(rest); buf.set(value, rest.length); }
        let at = 0;
        while (buf.length - at >= 5) {
          const size = new DataView(buf.buffer, buf.byteOffset + at, 4).getUint32(0);
          if (buf.length - at < 5 + size) break;
          const kind = String.fromCharCode(buf[at + 4]), data = buf.slice(at + 5, at + 5 + size);
          at += 5 + size;
          if (kind === "H") {
            const h = JSON.parse(new TextDecoder().decode(data));
            if (!MS.isTypeSupported(h.video)) { cannot = true; mine.abort(); return again(0); }
            const sound = h.audio && MS.isTypeSupported(h.audio);
            media = new MS();
            ready = new Promise((ok, no) => { media.addEventListener("sourceopen", ok, {once: true}); setTimeout(no, 5000); });
            url = URL.createObjectURL(media);
            video.src = url;
            await ready;
            if (mine.signal.aborted) return;
            v = track(media, h.video);
            a = sound ? track(media, h.audio) : null;
            video.onplaying = () => { if (mine.signal.aborted) return; live = true; tries = 0; video.hidden = false; img.hidden = true; say({live: true, sound: !!a, error: ""}); };
            video.onerror = () => { if (mine.signal.aborted) return; cannot = ++tries > 2; again(1000); };
          } else if (v && "IKF".includes(kind)) { v.add(data); if (kind !== "I") follow(v); }
          else if (a && "if".includes(kind)) a.add(data);
        }
        rest = buf.slice(at);
      }
    } catch (e) { /* again below */ }
    if (mine.signal.aborted || over) return;
    say({live: false});
    again(Math.min(15000, 1000 * 2 ** Math.min(tries++, 4)));
  }
  const woken = () => { if (document.hidden) clear(); else { picture(); start(); } };
  document.addEventListener("visibilitychange", woken);
  picture();
  start();
  return {
    sound: on => { video.muted = !on; if (on) video.play().catch(() => {}); },
    stop: () => {
      clear();
      over = true;
      clearTimeout(timer);
      clearTimeout(picked);
      document.removeEventListener("visibilitychange", woken);
      if (shown) URL.revokeObjectURL(shown);
      box.replaceChildren();
    },
  };
};
