# ruff: noqa: E501
"""Makes what the widgets of the Android app are drawn from (app/widgets.py), out of the files of the web UI:

  app/widget_icons.json        icons of index.html as absolute M/L/C/Z paths in a 24×24 box, Android has no parser of SVG
  app/static/widget/wx/        weather icons (Meteocons) as PNG: <set>-<name>.png
  app/static/panel/            icons of the page for e-readers (app/panels.py), its browser may not know SVG: <name>.png black, <name>-w.png white
  app/static/widget/*.ttf      fonts of the looks, Android cannot read WOFF2

Run it after a change of an icon in index.html:  python3 backend/scripts_widget_assets.py   (needs playwright, pillow, fonttools, brotli)"""
import functools
import http.server
import json
import threading
from pathlib import Path

from fontTools.merge import Merger
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from PIL import Image
from playwright.sync_api import sync_playwright

APP = Path(__file__).parent / "app"
STATIC, OUT = APP / "static", APP / "static" / "widget"
LINE = {  # icons only the widgets and the remote have
    "plus": "M6 12h12M12 6v12", "minus": "M6 12h12", "power": "M12 3v9M6.3 6.8a8 8 0 1 0 11.4 0", "up": "m6 15 6-6 6 6",
    "down": "m6 9 6 6 6-6", "left": "m15 6-6 6 6 6", "right": "m9 6 6 6-6 6", "back": "M9 14 4 9l5-5M4 9h10.5a5.5 5.5 0 0 1 0 11H11",
    "house": "M3 10.5 12 3l9 7.5V21h-6v-6H9v6H3z", "play": "M8 5.5v13l10.5-6.5z", "pause": "M9 5.5v13M15 5.5v13",
    "mute": "M4 9.5v5h3.5L12 18.5v-13L7.500 9.500zM16 9.500l5 5M21 9.500l-5 5"}
JS = """extra=>{
 const num=/[-+]?(?:\\d+\\.?\\d*|\\.\\d+)(?:e[-+]?\\d+)?/gi,f=x=>+x.toFixed(3);
 function arc(x1,y1,rx,ry,phi,fa,fs,x2,y2){  // SVG 1.1 F.6.5, then one cubic for at most 90 degrees
  if(!rx||!ry)return [["L",x2,y2]];rx=Math.abs(rx);ry=Math.abs(ry);phi*=Math.PI/180;const c=Math.cos(phi),s=Math.sin(phi),dx=(x1-x2)/2,dy=(y1-y2)/2,X=c*dx+s*dy,Y=-s*dx+c*dy;
  const l=X*X/rx/rx+Y*Y/ry/ry;if(l>1){rx*=Math.sqrt(l);ry*=Math.sqrt(l)}
  const k=(fa===fs?-1:1)*Math.sqrt(Math.max(0,(rx*rx*ry*ry-rx*rx*Y*Y-ry*ry*X*X)/(rx*rx*Y*Y+ry*ry*X*X))),cx=k*rx*Y/ry,cy=-k*ry*X/rx,ox=c*cx-s*cy+(x1+x2)/2,oy=s*cx+c*cy+(y1+y2)/2;
  const a=Math.atan2((Y-cy)/ry,(X-cx)/rx);let d=Math.atan2((-Y-cy)/ry,(-X-cx)/rx)-a;if(fs&&d<0)d+=2*Math.PI;if(!fs&&d>0)d-=2*Math.PI;
  const n=Math.ceil(Math.abs(d)/(Math.PI/2)-1e-9),e=d/n,t=4/3*Math.tan(e/4),out=[],P=(u,v)=>[ox+c*rx*u-s*ry*v,oy+s*rx*u+c*ry*v];
  for(let i=0;i<n;i++){const p=a+i*e,q=p+e;out.push(["C",...P(Math.cos(p)-t*Math.sin(p),Math.sin(p)+t*Math.cos(p)),...P(Math.cos(q)+t*Math.sin(q),Math.sin(q)-t*Math.cos(q)),...P(Math.cos(q),Math.sin(q))])}
  return out}
 function norm(d){const out=[];let x=0,y=0,sx=0,sy=0,px=0,py=0,last="";const N={m:2,l:2,h:1,v:1,c:6,s:4,q:4,t:2,a:7,z:0};
  for(const m of d.matchAll(/([mlhvcsqtaz])([^mlhvcsqtaz]*)/gi)){let c=m[1],lo=c.toLowerCase(),src=m[2];
   // flags of an arc may be written without spaces
   let a=[];if(lo==="a"){const r=/\\s*,?\\s*([-+]?(?:\\d+\\.?\\d*|\\.\\d+))[\\s,]*([-+]?(?:\\d+\\.?\\d*|\\.\\d+))[\\s,]*([-+]?(?:\\d+\\.?\\d*|\\.\\d+))[\\s,]*([01])[\\s,]*([01])[\\s,]*([-+]?(?:\\d+\\.?\\d*|\\.\\d+))[\\s,]*([-+]?(?:\\d+\\.?\\d*|\\.\\d+))/g;for(const k of src.matchAll(r))a.push(...k.slice(1).map(Number))}else a=(src.match(num)||[]).map(Number);
   if(lo==="z"){out.push(["Z"]);x=sx;y=sy;last="z";continue}
   for(let i=0;i<a.length;i+=N[lo]){const v=a.slice(i,i+N[lo]),r=c===lo,X=k=>v[k]+(r?x:0),Y=k=>v[k]+(r?y:0);
    if(lo==="m"){x=X(0);y=Y(1);if(i){out.push(["L",x,y])}else{out.push(["M",x,y]);sx=x;sy=y}}
    else if(lo==="l"){x=X(0);y=Y(1);out.push(["L",x,y])}else if(lo==="h"){x=X(0);out.push(["L",x,y])}else if(lo==="v"){y=Y(0);out.push(["L",x,y])}
    else if(lo==="c"){out.push(["C",X(0),Y(1),X(2),Y(3),X(4),Y(5)]);px=X(2);py=Y(3);x=X(4);y=Y(5)}
    else if(lo==="s"){const ax="cs".includes(last)?2*x-px:x,ay="cs".includes(last)?2*y-py:y;out.push(["C",ax,ay,X(0),Y(1),X(2),Y(3)]);px=X(0);py=Y(1);x=X(2);y=Y(3)}
    else if(lo==="q"||lo==="t"){const q=lo==="q",ax=q?X(0):"qt".includes(last)?2*x-px:x,ay=q?Y(1):"qt".includes(last)?2*y-py:y,ex=X(q?2:0),ey=Y(q?3:1);
     out.push(["C",x+2/3*(ax-x),y+2/3*(ay-y),ex+2/3*(ax-ex),ey+2/3*(ay-ey),ex,ey]);px=ax;py=ay;x=ex;y=ey}
    else if(lo==="a"){const X2=X(5),Y2=Y(6);out.push(...arc(x,y,v[0],v[1],v[2],v[3],v[4],X2,Y2));x=X2;y=Y2}
    else throw new Error("path command "+c);last=lo}}
  return out.map(p=>p[0]+p.slice(1).map(f).join(" ")).join("")}
 function icon(html){const t=document.createElement("template");t.innerHTML=html.trim().startsWith("<svg")?html:`<svg stroke-width="1.8">${html}</svg>`;const svg=t.content.firstElementChild,out=[];
  for(const e of svg.querySelectorAll("path,circle,rect,ellipse,line")){const g=(k,d=0)=>+(e.getAttribute(k)??d);let d;
   if(e.closest("g[transform]"))throw new Error("transform");
   if(e.tagName==="path")d=e.getAttribute("d");
   else if(e.tagName==="line")d=`M${g("x1")} ${g("y1")}L${g("x2")} ${g("y2")}`;
   else if(e.tagName==="rect"){const x=g("x"),y=g("y"),w=g("width"),h=g("height"),r=Math.min(g("rx",g("ry")),w/2,h/2);d=r?`M${x+r} ${y}h${w-2*r}a${r} ${r} 0 0 1 ${r} ${r}v${h-2*r}a${r} ${r} 0 0 1 ${-r} ${r}h${2*r-w}a${r} ${r} 0 0 1 ${-r} ${-r}v${2*r-h}a${r} ${r} 0 0 1 ${r} ${-r}z`:`M${x} ${y}h${w}v${h}h${-w}z`}
   else{const cx=g("cx"),cy=g("cy"),rx=g("r",g("rx")),ry=g("r",g("ry"));d=`M${cx-rx} ${cy}a${rx} ${ry} 0 1 1 ${2*rx} 0a${rx} ${ry} 0 1 1 ${-2*rx} 0z`}
   const fill=e.getAttribute("fill");out.push([norm(d),e.classList.contains("g")?.45:fill&&fill!=="none"?1:0])}
  return {w:+(svg.getAttribute("stroke-width")||1.8),p:out}}
 const o={};for(const [k,v] of Object.entries(AICONS))o["a:"+k]=icon(v[1]);for(const [k,v] of Object.entries(MICON))o["m:"+k]=icon(v);for(const [k,v] of Object.entries(CICO))o["c:"+k]=icon(v);for(const [k,v] of Object.entries(XI))o["x:"+k]=icon(v);
 Object.assign(o,{bulb:icon(BULB),vacuum:icon(VICO),tv:icon(TVICO),drop:icon(DROPICO),sun:icon(SUNICO)});
 for(const [k,d] of Object.entries(extra))o[k]={...icon(`<path d="${d}"/>`),w:2};return o}"""


def main() -> None:
    (OUT / "wx").mkdir(parents=True, exist_ok=True)

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_: object) -> None:
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(STATIC)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}/"
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        q = b.new_page()
        q.goto(base + "index.html")
        icons = q.evaluate(JS, LINE)
        (APP / "widget_icons.json").write_text(json.dumps(icons, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n", encoding="utf-8")
        (STATIC / "panel").mkdir(exist_ok=True)
        w = b.new_page(viewport={"width": 144, "height": 144})
        for name, i in icons.items():
            for end, color in (("", "#000"), ("-w", "#fff")):
                shapes = "".join(f'<path d="{d}" fill="{color if fill == 1 else "none"}"/>' for d, fill in i["p"])
                w.set_content(f'<style>body{{margin:0}}svg{{display:block}}</style><svg width="144" height="144" viewBox="0 0 24 24" fill="none" '
                              f'stroke="{color}" stroke-width="{i["w"]}" stroke-linecap="round" stroke-linejoin="round">{shapes}</svg>')
                png = STATIC / "panel" / f"{name.replace(':', '-')}{end}.png"
                w.screenshot(path=str(png), omit_background=True)
                Image.open(png).convert("RGBA").quantize(16, method=Image.Quantize.FASTOCTREE).save(png, optimize=True)
        w = b.new_page(viewport={"width": 240, "height": 240})
        for f in sorted((STATIC / "vendor" / "meteocons").glob("*/*.svg")):
            w.set_content(f'<style>body{{margin:0}}img{{width:240px;height:240px;display:block}}</style><img src="{base}vendor/meteocons/{f.parent.name}/{f.name}">')
            w.wait_for_function("document.images[0].complete")
            w.wait_for_timeout(450)  # they move: rain and snow in the middle of their way
            w.screenshot(path=str(OUT / "wx" / f"{f.parent.name}-{f.stem}.png"), omit_background=True)
        b.close()
    for name, axes in (("outfit", "wght"), ("roboto-flex", "wdth")):
        parts = []
        for sub in ("latin", "latin-ext"):
            f = TTFont(STATIC / "vendor" / "fonts" / f"{name}-{sub}-{axes}-normal.woff2")
            keep = {a.axisTag for a in f["fvar"].axes} - {"wght"}
            f = instantiateVariableFont(f, {t: None for t in keep}) if keep else f
            parts.append(f)
        for weight in (300, 500, 700):
            files = []
            for i, f in enumerate(parts):
                f.save(OUT / "tmp.ttf")
                one = instantiateVariableFont(TTFont(OUT / "tmp.ttf"), {"wght": weight})
                one.flavor = None
                for t in ("GPOS", "GSUB", "GDEF", "STAT", "HVAR", "MVAR", "avar"):
                    if t in one:
                        del one[t]
                files.append(str(OUT / f"tmp{i}.ttf"))
                one.save(files[-1])
            Merger().merge(files).save(OUT / f"{name}-{weight}.ttf")
    for f in OUT.glob("tmp*.ttf"):
        f.unlink()


if __name__ == "__main__":
    main()
