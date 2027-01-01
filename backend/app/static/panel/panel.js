// The page for displays on a wall (app/panels.py): only ES5, the browser of an old e-reader has to understand it.
(function(){
var D=document.body,v=D.getAttribute("data-v"),build=D.getAttribute("data-build"),room="",busy=false,touched=0,bad=0,again=null,$=function(i){return document.getElementById(i)};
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
function ask(what){
 var x=new XMLHttpRequest(),done=false;busy=true;
 function end(ok){if(done)return;done=true;busy=false;clearTimeout(limit);bad=ok?0:bad+1;if(!ok&&(what||bad>1))say(D.getAttribute("data-off"))}
 var limit=setTimeout(function(){end(false);x.abort()},15000);
 x.onreadystatechange=function(){if(x.readyState!==4||done)return;var d=null;try{d=JSON.parse(x.responseText)}catch(e){}
  if(!d||x.status>=500&&!d.v){end(false);return}end(true);
  if(d.code)return;
  if(d.reload||d.build!==build||!$("p")){location.reload();return}
  say("");room=d.room||"";if($("c").innerHTML!==d.time)$("c").innerHTML=d.time;
  if(d.v!==v){v=d.v;$("p").innerHTML=d.html;lay()}
  if(d.failed)say(d.failed,6000)};
 x.open("POST","/panel/view",true);x.setRequestHeader("Content-Type","application/json");x.setRequestHeader("X-Housecontrol","panel");
 x.send(JSON.stringify({room:room,"do":what||null}));
}
document.onclick=function(ev){var e=(ev||window.event).target,k;
 while(e&&e.getAttribute&&!e.getAttribute("data-k")&&e.getAttribute("data-room")===null)e=e.parentNode;
 if(!e||!e.getAttribute||busy)return;touched=new Date().getTime();k=e.getAttribute("data-k");
 if(!k){room=e.getAttribute("data-room");ask();return}
 ask({k:k,a:e.getAttribute("data-a"),v:e.getAttribute("data-v")});
 clearTimeout(again);again=setTimeout(function(){if(!busy)ask()},/^(ask|yes)$/.test(e.getAttribute("data-a"))?13000:4000)};
window.onresize=lay;lay();
setInterval(function(){if(room&&new Date().getTime()-touched>120000)room="";if(!busy)ask()},$("p")?60000:4000);
})();
