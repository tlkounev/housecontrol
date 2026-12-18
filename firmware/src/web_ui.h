#pragma once
#include <Arduino.h>

// Webové rozhraní (jedna stránka, bez externích zdrojů – funguje i v AP bez internetu)
static const char INDEX_HTML[] PROGMEM = R"HTML(<!doctype html>
<html lang="cs"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Klimatizace</title>
<style>
:root{--bg:#f4f5f7;--card:#fff;--fg:#1d2330;--mut:#6b7280;--line:#e3e6eb;--acc:#2563eb;--on:#16a34a;--warn:#d97706;--err:#dc2626}
@media(prefers-color-scheme:dark){:root{--bg:#111418;--card:#1b2027;--fg:#e8eaed;--mut:#9aa3ae;--line:#2c333d;--acc:#5b8def;--on:#22c55e;--warn:#f59e0b;--err:#ef4444}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.4 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
header{padding:14px 16px 0;max-width:720px;margin:auto}h1{font-size:20px;margin:0}.sub{color:var(--mut);font-size:13px}
nav{display:flex;gap:4px;max-width:720px;margin:10px auto 0;padding:0 16px;overflow-x:auto}
nav button{border:0;background:none;color:var(--mut);padding:8px 12px;border-bottom:2px solid transparent;font:inherit;cursor:pointer}
nav button.a{color:var(--fg);border-color:var(--acc)}
main{max-width:720px;margin:auto;padding:12px 16px 40px}section{display:none}section.a{display:block}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px;margin-bottom:12px}
.row{display:flex;gap:12px;align-items:center;flex-wrap:wrap}.sp{flex:1}
.big{font-size:44px;font-weight:600;line-height:1}.lbl{color:var(--mut);font-size:12px;text-transform:uppercase;letter-spacing:.04em}
.temps{display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:12px}
.tgt{display:flex;align-items:center;gap:10px}.tgt .big{min-width:110px;text-align:center}
button.b{border:1px solid var(--line);background:var(--card);color:var(--fg);border-radius:8px;padding:8px 14px;font:inherit;cursor:pointer}
button.b:hover{border-color:var(--acc)}button.p{background:var(--acc);border-color:var(--acc);color:#fff}
button.r{width:44px;height:44px;font-size:22px;padding:0}button.sel{background:var(--acc);border-color:var(--acc);color:#fff}
button.d{color:var(--err)}button:disabled{opacity:.5;cursor:default}
.seg{display:flex;flex-wrap:wrap;gap:6px}
.pw{width:56px;height:32px;border-radius:16px;border:0;background:var(--line);position:relative;cursor:pointer}
.pw::after{content:"";position:absolute;top:3px;left:3px;width:26px;height:26px;border-radius:50%;background:#fff;transition:.2s}
.pw.on{background:var(--on)}.pw.on::after{left:27px}
label{display:block;margin:10px 0 4px;color:var(--mut);font-size:13px}
input[type=text],input[type=password],input[type=number],select{width:100%;padding:8px 10px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--fg);font:inherit}
.ck{display:flex;gap:8px;align-items:center;margin:10px 0;color:var(--fg);font-size:15px}.ck input{width:18px;height:18px}
.hint{color:var(--mut);font-size:12px;margin-top:3px}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:0 12px}@media(max-width:520px){.grid2{grid-template-columns:1fr}}
.dot{display:inline-block;width:9px;height:9px;border-radius:50%;background:var(--mut);margin-right:5px}.dot.ok{background:var(--on)}.dot.bad{background:var(--err)}
#msg{position:fixed;left:50%;bottom:18px;transform:translateX(-50%);background:var(--fg);color:var(--bg);padding:9px 14px;border-radius:8px;display:none;max-width:90%}
.log{font:12px/1.45 ui-monospace,Menlo,Consolas,monospace;white-space:pre-wrap;word-break:break-word;max-height:60vh;overflow:auto}
.lE{color:var(--err)}.lW{color:var(--warn)}.lD{color:var(--mut)}
progress{width:100%;height:14px}table{width:100%;border-collapse:collapse}td{padding:4px 0;border-bottom:1px solid var(--line)}td:first-child{color:var(--mut);width:45%}
</style></head><body>
<header><h1 id="hName">Klimatizace</h1><div class="sub"><span id="hLink"><span class="dot"></span>…</span> · <span id="hHost"></span></div></header>
<nav><button data-t="ctl" class="a">Ovládání</button><button data-t="set">Nastavení</button><button data-t="fw">Firmware</button><button data-t="log">Log</button></nav>
<main>
<section id="ctl" class="a">
 <div class="card"><div class="temps">
  <div><div class="lbl">Uvnitř</div><div class="big" id="tIn">–</div></div>
  <div><div class="lbl">Venku</div><div class="big" id="tOut">–</div></div>
  <div id="humBox" style="display:none"><div class="lbl">Vlhkost</div><div class="big" id="tHum">–</div></div>
 </div><div class="hint" id="fmInfo"></div></div>
 <div class="card"><div class="row"><div><div class="lbl">Napájení</div></div><div class="sp"></div><button class="pw" id="pw" aria-label="Zapnout/vypnout"></button></div></div>
 <div class="card"><div class="lbl">Cílová teplota</div>
  <div class="tgt" style="margin-top:6px"><button class="b r" id="tMinus">−</button><div class="big" id="tTgt">–</div><button class="b r" id="tPlus">+</button></div></div>
 <div class="card"><div class="lbl">Režim</div><div class="seg" id="modes" style="margin-top:8px"></div></div>
 <div class="card"><div class="grid2">
  <div><label>Ventilátor</label><select id="fan"></select></div>
  <div><label>Lamely</label><select id="swing"></select></div>
  <div><label>Preset</label><select id="preset"></select></div>
  <div><label>&nbsp;</label><button class="b" id="disp" style="width:100%">Displej zap/vyp</button></div>
 </div></div>
</section>

<section id="set">
 <form id="fSet" autocomplete="off">
 <div class="card"><div class="lbl">Zařízení</div>
  <label>Zobrazované jméno</label><input type="text" id="s_display_name" maxlength="48">
  <label>Hostname</label><input type="text" id="s_hostname" maxlength="24" pattern="[a-z0-9]([a-z0-9-]*[a-z0-9])?">
  <div class="hint">Jen a–z, 0–9 a pomlčka. Použije se pro DHCP, mDNS (<i>hostname</i>.local), název AP, MQTT client ID a výchozí MQTT topic. Změna = restart.</div>
  <div class="ck"><input type="checkbox" id="s_beeper"><span>Pípání jednotky při příkazech</span></div>
 </div>
 <div class="card"><div class="lbl">Wi-Fi</div>
  <label>SSID</label><div class="row"><input type="text" id="s_wifi_ssid" list="ssids" maxlength="32" style="flex:1"><button type="button" class="b" id="scan">Hledat</button></div>
  <datalist id="ssids"></datalist>
  <label>Heslo</label><input type="password" id="s_wifi_pass" maxlength="64">
  <div class="hint">Změna SSID nebo hesla = restart. Když se nepřipojí, za 30 s se spustí AP <b id="apName"></b> (heslo slwf01pro).</div>
 </div>
 <div class="card"><div class="lbl">MQTT (volitelné)</div>
  <div class="grid2"><div><label>Broker (prázdné = vypnuto)</label><input type="text" id="s_mqtt_host"></div>
  <div><label>Port</label><input type="number" id="s_mqtt_port" min="1" max="65535"></div>
  <div><label>Uživatel</label><input type="text" id="s_mqtt_user"></div>
  <div><label>Heslo</label><input type="password" id="s_mqtt_pass"></div></div>
  <div class="ck"><input type="checkbox" id="c_mqtt_pass"><span>Smazat uložené heslo MQTT</span></div>
  <label>Základní topic</label><input type="text" id="s_mqtt_topic"><div class="hint" id="topicHint"></div>
 </div>
 <div class="card"><div class="lbl">Follow Me (teplota z externího čidla)</div>
  <div class="ck"><input type="checkbox" id="s_followme_enabled"><span>Posílat teplotu do jednotky přes IR pad</span></div>
  <div class="ck"><input type="checkbox" id="s_followme_inverted"><span>Invertovaný výstup (jen pokud nefunguje výchozí)</span></div>
  <label>Timeout bez nové teploty (s)</label><input type="number" id="s_followme_timeout" min="60" max="3600">
  <div class="hint">Teplotu posílá backend (REST nebo MQTT). Bez nové hodnoty se po timeoutu přestane opakovat a jednotka se vrátí na vlastní čidlo.</div>
 </div>
 <div class="card"><div class="lbl">Zabezpečení a diagnostika</div>
  <label>Heslo webu (uživatel admin)</label><input type="password" id="s_web_pass">
  <div class="ck"><input type="checkbox" id="c_web_pass"><span>Odstranit heslo webu</span></div>
  <div class="ck"><input type="checkbox" id="s_debug_log"><span>Podrobný log (debug)</span></div>
  <div class="hint" id="macInfo"></div>
 </div>
 <button class="b p" type="submit">Uložit</button>
 </form>
</section>

<section id="fw">
 <div class="card"><table><tbody id="info"></tbody></table></div>
 <div class="card"><div class="lbl">Aktualizace firmwaru</div>
  <input type="file" id="fwFile" accept=".bin,.bin.gz" style="margin:10px 0">
  <progress id="fwProg" max="100" value="0" style="display:none"></progress>
  <div><button class="b p" id="fwUp">Nahrát</button></div>
 </div>
 <div class="card"><div class="row"><button class="b" id="reboot">Restartovat</button><button class="b d" id="reset">Tovární nastavení</button></div>
  <div class="hint">Tovární nastavení smaže jméno, Wi-Fi i MQTT. Totéž: podržet tlačítko na modulu 10 s.</div></div>
</section>

<section id="log"><div class="card"><div class="log" id="logBox"></div></div></section>
</main>
<div id="msg"></div>
<script>
const $=id=>document.getElementById(id);
const MODES={auto:"Auto",cool:"Chlazení",heat:"Topení",dry:"Odvlhčení",fan_only:"Ventilátor"};
const FANS={auto:"Auto",silent:"Tichý",low:"Nízký",medium:"Střední",high:"Vysoký",turbo:"Turbo"};
const SWING={off:"Vypnuto",vertical:"Svisle",horizontal:"Vodorovně",both:"Obojí"};
const PRESETS={none:"Žádný",sleep:"Spánek",eco:"Eco",turbo:"Turbo",freeze_protection:"Ochrana proti mrazu"};
let st=null,tab="ctl",pendT=null,tTimer=null,logSeq=0,busyUntil=0,settings=null;
function msg(t,ms){const m=$("msg");m.textContent=t;m.style.display="block";clearTimeout(m._t);m._t=setTimeout(()=>m.style.display="none",ms||2500)}
async function api(p,body){const o=body===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)};
 const r=await fetch(p,o);let j={};try{j=await r.json()}catch(e){}if(!r.ok&&r.status!==202)throw new Error(j.error||("HTTP "+r.status));return j}
async function cmd(c){busyUntil=Date.now()+2500;try{await api("/api/control",c)}catch(e){msg("Chyba: "+e.message)}setTimeout(load,1500)}
function fmt(v){return v==null?"–":(+v).toFixed(1).replace(".",",")+" °C"}
function fillSel(el,list,names,cur){const k=list.join();if(el._k!==k){el.innerHTML=list.map(v=>`<option value="${v}">${names[v]||v}</option>`).join("");el._k=k}if(document.activeElement!==el)el.value=cur}
function render(){if(!st)return;document.title=st.name;$("hName").textContent=st.name;$("hHost").textContent=st.hostname+" · "+(st.wifi.connected?st.wifi.ip:"AP 192.168.4.1");
 $("hLink").innerHTML=`<span class="dot ${st.link?"ok":"bad"}"></span>${st.link?"jednotka komunikuje":"jednotka neodpovídá"}`;
 $("tIn").textContent=fmt(st.indoor);$("tOut").textContent=fmt(st.outdoor);
 if(st.humidity!=null){$("humBox").style.display="";$("tHum").textContent=Math.round(st.humidity)+" %"}else $("humBox").style.display="none";
 const fm=st.followme;$("fmInfo").textContent=fm.enabled?(fm.active?`Follow Me aktivní: ${fmt(fm.temp)} (před ${fm.age} s)`:"Follow Me zapnuto, čeká na teplotu"):"";
 if(Date.now()<busyUntil)return;
 $("pw").classList.toggle("on",st.power);$("tTgt").textContent=pendT!=null?fmt(pendT):fmt(st.target);
 const c=st.caps;$("modes").innerHTML=c.modes.map(m=>`<button class="b ${st.power&&st.mode===m?"sel":""}" data-m="${m}">${MODES[m]||m}</button>`).join("");
 fillSel($("fan"),c.fan?["auto","silent","low","medium","high","turbo"]:["auto"],FANS,st.fan);
 fillSel($("swing"),c.swing,SWING,st.swing);fillSel($("preset"),c.presets,PRESETS,st.preset)}
async function load(){try{st=await api("/api/status");render()}catch(e){$("hLink").innerHTML='<span class="dot bad"></span>modul nedostupný'}}
$("pw").onclick=()=>{if(!st)return;const on=!st.power;$("pw").classList.toggle("on",on);st.power=on;cmd({power:on})};
$("modes").onclick=e=>{const m=e.target.dataset.m;if(!m)return;[...$("modes").children].forEach(b=>b.classList.toggle("sel",b===e.target));cmd({mode:m})};
function stepT(d){if(!st)return;const c=st.caps;let v=(pendT!=null?pendT:+st.target)+d;v=Math.min(c.max,Math.max(c.min,v));pendT=v;busyUntil=Date.now()+3000;$("tTgt").textContent=fmt(v);
 clearTimeout(tTimer);tTimer=setTimeout(()=>{const t=pendT;pendT=null;cmd({target:t})},700)}
$("tMinus").onclick=()=>stepT(-0.5);$("tPlus").onclick=()=>stepT(0.5);
$("fan").onchange=e=>cmd({fan:e.target.value});$("swing").onchange=e=>cmd({swing:e.target.value});$("preset").onchange=e=>cmd({preset:e.target.value});
$("disp").onclick=()=>cmd({display_toggle:true});
const F=["display_name","hostname","wifi_ssid","mqtt_host","mqtt_port","mqtt_user","mqtt_topic","followme_timeout"],C=["beeper","followme_enabled","followme_inverted","debug_log"];
async function loadSettings(){try{const s=settings=await api("/api/settings");F.forEach(k=>$("s_"+k).value=s[k]);C.forEach(k=>$("s_"+k).checked=!!s[k]);
 $("s_wifi_pass").value="";$("s_mqtt_pass").value="";$("s_web_pass").value="";$("c_mqtt_pass").checked=false;$("c_web_pass").checked=false;
 $("s_wifi_pass").placeholder=s.wifi_pass_set?"(uloženo – prázdné = beze změny)":"";$("s_mqtt_pass").placeholder=s.mqtt_pass_set?"(uloženo – prázdné = beze změny)":"";
 $("s_web_pass").placeholder=s.web_pass_set?"(nastaveno – prázdné = beze změny)":"(bez hesla)";$("s_mqtt_topic").placeholder=s.hostname;$("apName").textContent=s.hostname;
 $("topicHint").innerHTML=`Stav: <code>${s.mqtt_topic_effective}/state</code>, příkazy: <code>${s.mqtt_topic_effective}/set</code>, Follow Me: <code>${s.mqtt_topic_effective}/followme</code>`;
 $("macInfo").textContent="MAC "+s.mac;renderInfo()}catch(e){msg("Chyba: "+e.message)}}
$("fSet").onsubmit=async e=>{e.preventDefault();const b={};F.forEach(k=>b[k]=$("s_"+k).value);b.mqtt_port=+b.mqtt_port;b.followme_timeout=+b.followme_timeout;C.forEach(k=>b[k]=$("s_"+k).checked);
 if($("s_wifi_pass").value)b.wifi_pass=$("s_wifi_pass").value;
 if($("c_mqtt_pass").checked)b.mqtt_pass="";else if($("s_mqtt_pass").value)b.mqtt_pass=$("s_mqtt_pass").value;
 if($("c_web_pass").checked)b.web_pass="";else if($("s_web_pass").value)b.web_pass=$("s_web_pass").value;
 try{const r=await api("/api/settings",b);if(r.reboot){const h=b.hostname;msg(`Uloženo, restartuji… Nová adresa: http://${h}.local`,8000);setTimeout(()=>location.href=(settings&&h!==settings.hostname)?`http://${h}.local/`:"/",9000)}else{msg("Uloženo");loadSettings();load()}}catch(e){msg("Chyba: "+e.message,5000)}};
$("scan").onclick=async()=>{$("scan").disabled=true;try{for(let i=0;i<20;i++){const r=await api("/api/wifi/scan");if(r.networks){r.networks.sort((a,b)=>b.rssi-a.rssi);
 $("ssids").innerHTML=r.networks.map(n=>`<option value="${n.ssid.replace(/"/g,"&quot;")}">${n.rssi} dBm${n.secure?"":" (otevřená)"}</option>`).join("");msg(`Nalezeno ${r.networks.length} sítí – vyber v poli SSID`);break}
 await new Promise(r=>setTimeout(r,1000))}}catch(e){msg("Chyba: "+e.message)}$("scan").disabled=false};
function renderInfo(){if(!st)return;const u=st.uptime,rows=[["Firmware",st.fw],["Hostname",st.hostname+".local"],["IP",st.wifi.ip],["Wi-Fi",st.wifi.ssid+" ("+st.wifi.rssi+" dBm)"],
 ["MQTT",{disabled:"vypnuto",connected:"připojeno",disconnected:"nepřipojeno"}[st.mqtt]],["Schopnosti jednotky",st.caps.ok?"načteny":"nenačteny (výchozí)"],["Rozsah teplot",st.caps.min+"–"+st.caps.max+" °C"],
 ["Uptime",Math.floor(u/86400)+" d "+String(Math.floor(u%86400/3600)).padStart(2,"0")+":"+String(Math.floor(u%3600/60)).padStart(2,"0")]];
 $("info").innerHTML=rows.map(r=>`<tr><td>${r[0]}</td><td>${r[1]}</td></tr>`).join("")}
$("fwUp").onclick=()=>{const f=$("fwFile").files[0];if(!f)return msg("Vyber soubor firmware.bin");const fd=new FormData();fd.append("firmware",f,f.name);
 const x=new XMLHttpRequest(),p=$("fwProg");p.style.display="";p.value=0;$("fwUp").disabled=true;x.upload.onprogress=e=>{if(e.lengthComputable)p.value=e.loaded/e.total*100};
 x.onload=()=>{if(x.status===200&&/Success/.test(x.responseText)){msg("Nahráno, modul se restartuje…",10000);setTimeout(()=>location.reload(),12000)}else{msg("Aktualizace selhala: "+x.responseText.replace(/<[^>]+>/g," ").trim(),8000);$("fwUp").disabled=false}};
 x.onerror=()=>{msg("Spojení přerušeno");$("fwUp").disabled=false};x.open("POST","/update");x.send(fd)};
$("reboot").onclick=async()=>{if(!confirm("Restartovat modul?"))return;try{await api("/api/reboot",{});msg("Restartuji…",8000);setTimeout(()=>location.reload(),9000)}catch(e){msg("Chyba: "+e.message)}};
$("reset").onclick=async()=>{if(!confirm("Opravdu smazat veškeré nastavení? Modul se spustí jako AP."))return;try{await api("/api/factory-reset",{});msg("Nastavení smazáno, restartuji…",8000)}catch(e){msg("Chyba: "+e.message)}};
async function loadLog(){try{const r=await api("/api/logs?since="+logSeq);const box=$("logBox"),atEnd=box.scrollTop+box.clientHeight>=box.scrollHeight-5;
 r.lines.forEach(l=>{const d=document.createElement("div");d.className="l"+l.l;d.textContent=`${l.t} [${l.l}][${l.tag}] ${l.msg}`;box.appendChild(d)});
 while(box.childElementCount>300)box.firstChild.remove();logSeq=r.last;if(atEnd)box.scrollTop=box.scrollHeight}catch(e){}}
document.querySelector("nav").onclick=e=>{const t=e.target.dataset.t;if(!t)return;tab=t;document.querySelectorAll("nav button").forEach(b=>b.classList.toggle("a",b===e.target));
 document.querySelectorAll("section").forEach(s=>s.classList.toggle("a",s.id===t));if(t==="set")loadSettings();if(t==="fw")renderInfo();if(t==="log")loadLog()};
setInterval(()=>{if(document.hidden)return;if(tab==="ctl"||tab==="fw")load().then(()=>{if(tab==="fw")renderInfo()});if(tab==="log")loadLog()},3000);
load();
</script></body></html>)HTML";
