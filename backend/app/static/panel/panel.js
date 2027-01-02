// The page for displays on a wall (app/panels.py): only ES5, the browser of an old e-reader has to understand it.
(function(){
var D=document.body,v=D.getAttribute("data-v"),build=D.getAttribute("data-build"),room="",code="",learn=false,busy=false,touched=0,bad=0,again=null,$=function(i){return document.getElementById(i)};
// places of the tiles: as many next to each other as fit, a wide one only where there is room for it
function lay(){
 var W=document.documentElement.clientWidth,H=window.innerHeight,g=$("g"),n=Math.max(2,Math.round(W/250)),gap=14,t,i,w,h,c=0,r=0,put=[];
 document.body.style.fontSize=Math.max(13,Math.min(W/31.5,H/32,34))+"px";
 if(!g)return;
 t=g.children;w=Math.floor((W-gap*(n+1))/n);g.style.fontSize=(w/10)+"px";
 for(i=0;i<t.length;i++){if(c===n){c=0;r++}var wide=/ wide/.test(t[i].className),s=wide&&n>2&&c<=n-2?2:1;if(wide)t[i].className=s===2?"t wide":"t wide narrow";put.push([c,r,s]);c+=s}
 r=put.length?put[put.length-1][1]+1:1;
 h=Math.floor((H-g.offsetTop-gap*r)/r);h=Math.max(Math.floor(w*.78),Math.min(Math.floor(w*1.15),h));
 for(i=0;i<t.length;i++){var q=t[i].style,p=put[i];q.left=gap+p[0]*(w+gap)+"px";q.top=p[1]*(h+gap)+"px";q.width=w*p[2]+gap*(p[2]-1)+"px";q.height=h+"px"}
 g.style.height=r*(h+gap)+"px";
}
function say(t,ms){var e=$("e");if(!e)return;e.style.display=t?"block":"none";if(t)e.innerHTML=t;if(ms)setTimeout(function(){if(!bad)say("")},ms)}
function ask(what,then){
 var x=new XMLHttpRequest(),done=false;busy=true;
 function end(ok){if(done)return;done=true;busy=false;clearTimeout(limit);bad=ok?0:bad+1;if(!ok&&(what||bad>1))say(D.getAttribute("data-off"))}
 var limit=setTimeout(function(){end(false);x.abort()},15000);
 x.onreadystatechange=function(){if(x.readyState!==4||done)return;var d=null;try{d=JSON.parse(x.responseText)}catch(e){}
  if(!d||x.status>=500&&!d.v){end(false);return}end(true);
  if(d.code)return;
  if(d.reload||d.build!==build||!$("p")){location.reload();return}
  if(then&&(!d.failed||what.say||what.cmd)){then(d);return}
  mic(d.voice);say("");if(what||room!==(d.room||"")){code="";learn=false}room=d.room||"";if($("c").innerHTML!==d.time)$("c").innerHTML=d.time;
  if(d.v!==v){v=d.v;$("p").innerHTML=d.html;lay();door()}else if(what)door();
  if(d.failed)say(d.failed,6000)};
 x.open("POST","/panel/view",true);x.setRequestHeader("Content-Type","application/json");x.setRequestHeader("X-Housecontrol","panel");
 x.send(JSON.stringify({room:room,"do":what||null}));
}
// a gate that wants a PIN, a pattern or a finger
var web=window.PublicKeyCredential&&navigator.credentials&&window.isSecureContext&&window.Uint8Array;
function at(n){var l=$("lk");return l?l.getAttribute("data-"+n):""}
function b64(b){var s="",a=new Uint8Array(b),i;for(i=0;i<a.length;i++)s+=String.fromCharCode(a[i]);return btoa(s).replace(/\+/g,"-").replace(/\//g,"_").replace(/=+$/,"")}
function raw(t){var s=atob(t.replace(/-/g,"+").replace(/_/g,"/")),a=new Uint8Array(s.length),i;for(i=0;i<s.length;i++)a[i]=s.charCodeAt(i);return a}
function door(){var i,d,l=$("lk");if(!l)return;
 if(/bio/.test(at("ways"))&&web)$("lb").style.display="";
 var pat=$("lg").style.display!=="none";d=l.getElementsByTagName("span");
 for(i=0;i<d.length;i++)if(d[i].getAttribute("data-d")&&/ d/.test(d[i].className))d[i].className="k d"+(pat&&code.indexOf(d[i].getAttribute("data-d"))>=0?" on":"");
 $("ln").innerHTML=!pat&&code?new Array(code.length+1).join("● "):learn?at("learn"):$("ln").getAttribute(pat?"data-pattern":"data-pin");
 if($("lp").style.display==="none"&&!pat)$("ln").innerHTML=""}
function way(w){code="";learn=learn&&w==="pin";$("lp").style.display=w==="pin"?"":"none";$("lg").style.display=w==="pattern"?"":"none";
 var t=$("lt").getElementsByTagName("span"),i;for(i=0;i<t.length;i++)t[i].className=t[i].getAttribute("data-w")===w?"m on":"m";door()}
function send(x){x.k=at("k");return x}
function no(){busy=false;say(at("no"),6000)}
function finger(){ask(send({a:"challenge"}),function(d){var i,ids=[];
 if(!d.ids.length){learn=true;way("pin");return}
 for(i=0;i<d.ids.length;i++)ids.push({type:"public-key",id:raw(d.ids[i]),transports:["internal"]});busy=true;
 navigator.credentials.get({publicKey:{challenge:raw(d.challenge),allowCredentials:ids,userVerification:"required",timeout:60000}}).then(function(c){busy=false;
  ask(send({a:"open",bio:{id:b64(c.rawId),challenge:d.challenge,sig:b64(c.response.signature),client:b64(c.response.clientDataJSON),auth:b64(c.response.authenticatorData)}}))},no)})}
function teach(pin){ask(send({a:"learn",pin:pin}),function(d){busy=true;code="";
 navigator.credentials.create({publicKey:{challenge:raw(d.learn),rp:{name:"Housecontrol"},user:{id:raw(d.learn).slice(0,16),name:d.user,displayName:d.user},pubKeyCredParams:[{type:"public-key",alg:-7},{type:"public-key",alg:-257}],
  authenticatorSelection:{authenticatorAttachment:"platform",userVerification:"required"},timeout:60000}}).then(function(c){busy=false;learn=false;
  ask(send({a:"key",challenge:d.learn,id:b64(c.rawId),pub:b64(c.response.getPublicKey())}),function(){finger()})},no)})}
function digit(n){if(n==="ok"){if(!code)return;if(learn)teach(code);else ask(send({a:"open",pin:code}));return}
 code=n==="del"?code.slice(0,-1):(code+n).slice(0,8);door()}
function dot(n){if(n==="ok"){if(code)ask(send({a:"open",pattern:code}));return}if(code.indexOf(n)<0){code+=n;door()}}
// the pattern can be drawn with a finger, too; on a display that knows only taps the dots are tapped one by one
var drawn=false;
function drag(ev){var l=$("lg"),t=ev.touches&&ev.touches[0],e;if(!l||l.style.display==="none"||!t||busy)return;e=document.elementFromPoint(t.clientX,t.clientY);
 while(e&&e.getAttribute&&!e.getAttribute("data-d"))e=e.parentNode;if(!e||!e.getAttribute)return;
 if(ev.preventDefault)ev.preventDefault();var n=e.getAttribute("data-d");if(n!=="ok"&&code.indexOf(n)<0){dot(n);if(code.length>1)drawn=true}}
if(document.addEventListener){document.addEventListener("touchmove",drag,false);document.addEventListener("touchend",function(){if(drawn){drawn=false;touched=new Date().getTime();dot("ok")}},false)}
document.onclick=function(ev){var e=(ev||window.event).target,k;
 for(var q=e;q&&q.getAttribute&&$("lk");q=q.parentNode){touched=new Date().getTime();if(busy)break;
  if(q.getAttribute("data-n")){digit(q.getAttribute("data-n"));return}if(q.getAttribute("data-d")){dot(q.getAttribute("data-d"));return}
  if(q.getAttribute("data-w")){way(q.getAttribute("data-w"));return}if(q.id==="lb"){finger();return}if(q.id==="lk")return}
 while(e&&e.getAttribute&&!e.getAttribute("data-k")&&e.getAttribute("data-room")===null)e=e.parentNode;
 if(!e||!e.getAttribute||busy)return;touched=new Date().getTime();k=e.getAttribute("data-k");
 if(!k){room=e.getAttribute("data-room");ask();return}
 ask({k:k,a:e.getAttribute("data-a"),v:e.getAttribute("data-v")});
 clearTimeout(again);again=setTimeout(function(){if(!busy)ask()},/^(ask|yes)$/.test(e.getAttribute("data-a"))?13000:4000)};
// voice: only where the browser can do it – https, a microphone and its own recognition of speech
var Ear=window.SpeechRecognition||window.webkitSpeechRecognition,M=$("m"),tongue={cs:"cs-CZ",en:"en-US"}[document.documentElement.lang],ear=null,hide=0;
function word(n){return M.getAttribute("data-"+n)}
function mic(yes){if(M)M.style.display=yes&&Ear&&tongue&&window.isSecureContext&&navigator.mediaDevices?"block":"none"}
function row(t,c,f){var e=document.createElement("div");e.className=c;e.appendChild(document.createTextNode(t));if(f)e.onclick=function(ev){ev.stopPropagation();f()};$("h").appendChild(e)}
function open(ms){var h=$("h");clearTimeout(hide);h.innerHTML="";h.style.display="block";if(ms)hide=setTimeout(shut,ms)}
function shut(){clearTimeout(hide);$("h").style.display="none";if(ear){var x=ear;ear=null;x.abort()}}
function heard(d){var r=d.heard,i;if(!r){shut();say(d.failed||"",6000);return}
 open(r.ask?20000:r.no?5000:4000);if(r.text)row("„"+r.text+"“","q1");if(r.no)row(word(r.no),"l");
 if(r.ask){row(word("ask"),"l");for(i=0;i<r.ask.length;i++)(function(a){row(a.name+" – "+a.word,"o",function(){tell({cmd:a.cmd})})})(r.ask[i])}
 if(r.done)for(i=0;i<r.done.length;i++)row((r.done[i].error?"":"✓ ")+r.done[i].name+" – "+(r.done[i].error||r.done[i].word),"l");
 setTimeout(function(){if(!busy)ask()},r.done?300:0)}
function tell(x){if(busy){setTimeout(function(){tell(x)},300);return}ask(x,heard)}
function listen(){if(ear){ear.stop();return}var got=[],bad="";ear=new Ear();var me=ear;me.lang=tongue;me.maxAlternatives=5;me.interimResults=true;open();row(word("on"),"q1");
 me.onresult=function(ev){var r=ev.results[ev.results.length-1],i;if(ear!==me)return;open();row(r[0].transcript,"q1");if(r.isFinal)for(i=0;i<r.length;i++)got.push(r[i].transcript)};
 me.onerror=function(ev){bad=/not-allowed|service/.test(ev.error)?"perm":ev.error==="no-speech"?"none":ev.error==="aborted"?"":"net"};
 me.onend=function(){if(ear!==me)return;ear=null;if(got.length)tell({say:got});else{open(5000);row(word(bad||"none"),"l")}};
 try{me.start()}catch(e){ear=null;shut()}}
if(M){M.onclick=function(ev){ev.stopPropagation();listen()};$("h").onclick=function(ev){ev.stopPropagation();shut()};mic(M.getAttribute("data-yes")!==null)}
window.onresize=lay;lay();door();
setInterval(function(){if(room&&new Date().getTime()-touched>120000)room="";if(!busy)ask()},$("p")?60000:4000);
})();
