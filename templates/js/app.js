/* ================= Navigation, search, live refresh ================= */
const VIEWS={market:["Market",marketView],trade:["Trading",tradeView],strat:["Strategies",stratView]};
function saveHash(){history.replaceState(null,"",`#v=${st.v}&m=${st.m}&b=${st.b}&r=${st.r}&l=${st.list}&h=${st.h}&s=${st.sel}&c=${st.cmp.join(",")}`);}
/* the one way anything gets on the page: build the open view, draw its charts, put focus and scroll positions back */
function update(){
  const V=$("view"),same=V.dataset.v===st.v,scroll=same?[...V.querySelectorAll(".tscroll,.seg")].map(e=>[e.scrollLeft,e.scrollTop]):[],focus=document.activeElement&&document.activeElement.dataset?document.activeElement.dataset.f:null;
  for(const v in VIEWS)$("tab-"+v).setAttribute("aria-selected",String(st.v===v));
  $("title").textContent=VIEWS[st.v][0];V.dataset.v=st.v;V.setAttribute("aria-labelledby","tab-"+st.v);V.style.minHeight=V.offsetHeight+"px";                // keeps the page from jumping while it is rebuilt
  V.replaceChildren(...VIEWS[st.v][1]().flat().filter(Boolean));drawAll();V.style.minHeight="";
  if(same)[...V.querySelectorAll(".tscroll,.seg")].forEach((e,i)=>{if(scroll[i]){e.scrollLeft=scroll[i][0];e.scrollTop=scroll[i][1];}});
  if(focus){const e=[...V.querySelectorAll("[data-f]")].find(x=>x.dataset.f===focus);if(e)e.focus({preventScroll:true});}
  tape();shell();saveHash();
}
/* prices strip: SPY, Bitcoin, Ether and the most active stocks; today's change */
function tape(){
  const M=DATA.market.trend,by=new Map(M.stocks.map(s=>[s.sym,s])),coins=rep("crypto").ranking||[];
  const S=x=>{const s=by.get(x);return s?[s.sym,s.price,s.chg,()=>openStock(s.sym,"trend")]:null;},C=x=>{const r=coins.find(r=>r.sym===x+"/USD");return r&&r.price!=null?[x,r.price,r.day_pct,()=>go("trade",{b:"crypto"})]:null;};
  $("tape").replaceChildren(...[S("SPY"),C("BTC"),C("ETH"),...((M.lists||{}).active||[...by.keys()]).filter(x=>x!=="SPY").map(S)].filter(Boolean).map(([k,p,ch,f])=>el("button",{onclick:f,title:`Open ${k}`},el("b",{text:k}),el("span",{"data-px":k,text:money(p).slice(1)}),ch==null?null:el("span",{class:cls(ch),text:pct(ch)}))));
}
/* top bar and status bar */
function shell(){
  const c=clockState(),A=acct(),left=c.at?Math.max(1,Math.round((c.at-Date.now())/6e4)):0,dur=left<60?`${left} min`:`${Math.floor(left/60)} h ${left%60} min`,age=(Date.now()-new Date(DATA.updated))/6e4;
  const when=!c.at?"":c.open?`closes in ${dur}`:left<1440?`opens in ${dur}`:`opens ${tf({weekday:"short",...T1})(c.at)} ET`,open=c.open?"Market open":"Market closed",fresh=age<(c.open?10:45)?" on":c.open?" warn":"";
  $("mktdot").className="dot"+(c.open?" on beat":"");$("mkttxt").textContent=phone()&&when?when[0].toUpperCase()+when.slice(1).replace(" ET",""):open+(when&&", "+when);$("mktchip").title=c.at?`${c.open?"Closes":"Opens"} ${et.long(c.at)} ET`:"Regular hours 9:30 AM to 4:00 PM ET, Monday to Friday";
  $("acctv").textContent=usd(A.equity);const b=$("trbadge");b.className="pill num "+tone(A.day_pl);b.replaceChildren(A.day_pl!=null?susd(A.day_pl,Math.abs(A.day_pl)<100?2:0):"—",A.day_pl!=null?el("span",{class:"td",text:" today"}):"");
  document.title=(A.day_pl!=null?susd(A.day_pl)+" today · ":"")+"Market Pulse";
  const n=BOTS.filter(k=>bot(k)),off=n.filter(k=>rep(k).enabled===false).length,bad=n.filter(k=>["error","halted"].includes(rep(k).status)),L=learnt("small").to;
  $("status").replaceChildren(...[["dot"+fresh,`Data ${ago(DATA.updated)}`],["dot"+(bad.length?" err":" on"),bad.length?`${bad.map(k=>BNAME[k]).join(", ")}: check failed`:`${n.length-off} bots on, ${off} paused`],L?["",`Rankings trained on data up to ${dayFull(L)}`]:null,DATA.source?["",DATA.source]:null,["","Paper money only"],DATA.code?["",`Version ${DATA.code}`]:null].filter(Boolean).map(([d,t])=>el("span",{},d&&el("i",{class:d}),t)));
}
const go=(v,x)=>{Object.assign(st,{v},x);update();scrollTo(0,0);};
function init(){
  prep();const q=new URLSearchParams(location.hash.slice(1)),v=q.get("v"),old={intraday:"trending_5min",bot:"all",smbot:"small",opt:"options"},name=x=>old[x]||x;      // links to earlier versions of the page keep working
  if(["trend","small"].includes(q.get("m")))st.m=q.get("m");else if(v==="small")st.m="small";
  if(VIEWS[v])st.v=v;else if(old[v]){st.v="trade";st.b=old[v];}else if(v==="small")st.v="market";
  if(H.includes(q.get("h")))st.h=q.get("h");if(BNAME[name(q.get("b"))])st.b=name(q.get("b"));if(TESTED.includes(name(q.get("r"))))st.r=name(q.get("r"));
  const l=q.get("l");if(l&&(l==="active"||((mk().lists||{})[l]||[]).length))st.list=l;
  const syms=mk().stocks.map(s=>s.sym),c=cur().map(s=>s.sym),s=q.get("s");st.sel=syms.includes(s)?s:c.includes(st.sel)?st.sel:c[0]||syms[0];
  const want=q.has("c")?q.get("c").split(",").filter(x=>syms.includes(x)):c;st.cmp=[];st.slot={};want.slice(0,3).forEach(addCmp);
  update();
}
/* search (/ or Ctrl+K): stocks, coins, bots, pages */
function found(){
  const S=(m,g)=>((DATA.market[m]||{}).stocks||[]).map(s=>({t:s.sym,s:s.name,g,r:`${money(s.price)}  ${pct(s.chg)}`,c:cls(s.chg),f:()=>{openStock(s.sym,m);scrollTo(0,0);}}));
  return [...["all",...BOTS].map(k=>({t:BNAME[k],s:k==="all"?"Account, positions and trades":"Bot: positions, trades and rules",g:"Trading",f:()=>go("trade",{b:k})})),...TESTED.map(k=>({t:BNAME[k]+" test",s:"Results of the strategy in the test",g:"Strategies",f:()=>go("strat",{r:k})})),
    {t:"Guide",s:"How it works: every bot, formula and test explained",g:"Page",f:()=>$("guide").click()},{t:"Light or dark",s:"Switch the theme",g:"Setting",f:()=>$("theme").click()},...S("trend","Trending stock"),...S("small","Small company"),
    ...(rep("crypto").ranking||[]).map(r=>({t:r.sym.split("/")[0],s:`Rank ${r.rank}, ${r.note||""}`,g:"Coin",r:r.price!=null?`${money(r.price)}  ${r.day_pct!=null?pct(r.day_pct):""}`:"",c:r.day_pct!=null?cls(r.day_pct):"",f:()=>go("trade",{b:"crypto"})}))];
}
const pal={i:0,L:[]};
function palDraw(){
  const q=$("palq").value.trim().toLowerCase(),all=found(),rank=x=>{const t=x.t.toLowerCase();return t===q?0:t.startsWith(q)?1:t.includes(q)?2:(x.s||"").toLowerCase().includes(q)?3:9;};
  pal.L=(q?all.map(x=>[rank(x),x]).filter(x=>x[0]<9).sort((a,b)=>a[0]-b[0]).map(x=>x[1]):all.slice(0,7)).slice(0,12);pal.i=Math.min(pal.i,Math.max(0,pal.L.length-1));
  $("pall").replaceChildren(...(pal.L.length?pal.L.map((x,i)=>el("li",{role:"option",id:"pal"+i,"aria-selected":String(i===pal.i),onclick:()=>palGo(i)},el("span",{},el("b",{text:x.t}),el("small",{text:x.s||""})),
    el("span",{class:"g num"},el("span",{class:x.c||"",text:x.r||""}),el("small",{text:x.g})))):[el("li",{class:"mut",text:"Nothing found. Try a ticker, a company name or a bot."})]));
  $("palq").setAttribute("aria-activedescendant","pal"+pal.i);const on=$("pall").children[pal.i];if(on)on.scrollIntoView({block:"nearest"});
}
function palOpen(){$("palq").value="";pal.i=0;$("pal").showModal();palDraw();$("palq").focus();}
function palGo(i){const x=pal.L[i];if(!x)return;$("pal").close();x.f();}

/* a newer build: take its data; a newer version of the page itself: load it once */
async function poll(){
  try{const r=await fetch("data.json?t="+Date.now(),{cache:"no-store"});
    if(r.ok){const d=await r.json();
      if(d.code&&DATA.code&&d.code!==DATA.code&&sessionStorage.getItem("mp-code")!==d.code){sessionStorage.setItem("mp-code",d.code);location.reload();return;}
      if(d.updated&&d.updated!==DATA.updated&&d.market&&d.market.trend&&d.market.trend.stocks.length){
        const px=()=>new Map(Object.values(DATA.market).flatMap(M=>(M&&M.stocks||[]).map(s=>[s.sym,s.price]))),was=px();DATA=d;init();const is=px();     // changed prices flash once
        document.querySelectorAll("[data-px]").forEach(x=>{const a=was.get(x.dataset.px),b=is.get(x.dataset.px);if(a!=null&&b!=null&&a!==b)x.classList.add(b>a?"fu":"fd");});return;}}}catch(e){}
  shell();
}
const setTheme=t=>{document.documentElement.dataset.theme=t;$("guide").href="how-it-works.html?theme="+t;INK={};document.querySelector("meta[name=theme-color]").content=css("--bg");};
try{st.c=localStorage.getItem("mp-chart")==="candles"?"candles":"line";const t=localStorage.getItem("mp-theme");if(t)setTheme(t);}catch(e){}
for(const v in VIEWS)$("tab-"+v).onclick=()=>go(v);
$("acct").onclick=()=>go("trade",{b:"all"});$("find").onclick=palOpen;$("palq").oninput=()=>{pal.i=0;palDraw();};
$("theme").onclick=()=>{const t=document.documentElement.dataset.theme==="dark"?"light":"dark";setTheme(t);try{localStorage.setItem("mp-theme",t);}catch(e){}update();};
$("palq").onkeydown=e=>{const d={ArrowDown:1,ArrowUp:-1}[e.key];if(d){e.preventDefault();pal.i=(pal.i+d+pal.L.length)%Math.max(1,pal.L.length);palDraw();}else if(e.key==="Enter"){e.preventDefault();palGo(pal.i);}};
$("pal").onclick=e=>{if(e.target===$("pal"))$("pal").close();};
let wide=innerWidth,rt;addEventListener("resize",()=>{if(innerWidth===wide)return;wide=innerWidth;clearTimeout(rt);rt=setTimeout(update,150);});          // phones resize in height while scrolling
document.addEventListener("keydown",e=>{
  if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="k"||e.key==="/"&&!e.target.closest("input,textarea")){e.preventDefault();if(!$("pal").open)palOpen();return;}
  if(e.metaKey||e.ctrlKey||e.altKey||$("pal").open||e.target.closest("input,textarea")||st.v!=="market")return;const i="1234567".indexOf(e.key);if(i>=0){st.h=H[i];update();}});
init();setInterval(poll,60000);                                     // the page is rebuilt every 2 minutes or so while the market is open (live.py)
