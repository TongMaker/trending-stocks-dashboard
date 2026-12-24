/* Data injected by render.py on every build; refreshed live from data.json when a newer build lands. */
let DATA = __DATA__;

/* ---------- state and names */
const H=["1D","5D","1M","3M","6M","YTD","1Y"], DAYS={"1M":21,"3M":63,"6M":126,"1Y":252};
const PERIOD={"1D":"latest session","5D":"past 5 sessions","1M":"past month","3M":"past 3 months","6M":"past 6 months","YTD":"this year","1Y":"past year"};
const st={v:"market",m:"trend",b:"all",r:"trending_5min",list:"active",h:"1M",sel:null,sort:{k:"rank",dir:1},cmp:[],slot:{},bh:"1D",c:"line",line:{},ox:null,open:new Set()};
const BOTS=["trending_5min","small","small_5min","daily","options","crypto"], TESTED=["trending_5min","small","daily","options","crypto"];
const BNAME={all:"All bots",trending_5min:"Trending stocks",small:"Small companies",small_5min:"Small 5-minute",daily:"SPY daily",options:"Options",crypto:"Crypto"};
const BCOL={trending_5min:"--s1",small:"--s3",small_5min:"--s2",daily:"--s4",options:"--s5",crypto:"--s7"};      // a bot keeps its colour everywhere
const MNAME={bbmr:"Bollinger reversal",gapgo:"Gap and go",st:"Supertrend",v3:"VWAP pullback",ema:"EMA cross",ldm:"Late-day momentum",orb:"Opening breakout",drive:"Opening drive",swing:"Top-10 holding",core:"SPY trend",tom:"Month turn",crypto:"New high"};
const mname=k=>MNAME[k]||(OFAM[famOf(k||"")]||{}).name||(k?k.toUpperCase():"—");
const bot=k=>(DATA.bots||{})[k]||null, acct=()=>DATA.account||{}, tests=k=>(DATA.tests||{})[k]||null, learnt=k=>(DATA.training||{})[k]||{};

/* ---------- elements */
const $=id=>document.getElementById(id), NS="http://www.w3.org/2000/svg";
let INK={};                                                         // colours of the current theme, read once
const css=v=>INK[v]||(INK[v]=getComputedStyle(document.documentElement).getPropertyValue(v).trim());
function el(tag,attrs={},...kids){
  const e=document.createElement(tag);
  for(const[k,v]of Object.entries(attrs)){if(v==null||v===false)continue;
    if(k==="class")e.className=v;else if(k==="text")e.textContent=v;else if(k.startsWith("on"))e.addEventListener(k.slice(2),v);else e.setAttribute(k,v);}
  for(const c of kids.flat())if(c!=null&&c!==false)e.append(c);
  return e;
}
function sv(tag,attrs={},text){const e=document.createElementNS(NS,tag);for(const[k,v]of Object.entries(attrs))if(v!=null)e.setAttribute(k,v);if(text!=null)e.textContent=text;return e;}
const phone=()=>innerWidth<=700;

/* ---------- numbers, times */
const compact=new Intl.NumberFormat("en-US",{notation:"compact",maximumFractionDigits:1});
const cls=v=>v>=0?"up":"down", arrow=v=>v>=0?"▲":"▼", tone=v=>v==null||Math.abs(v)<.005?"":cls(v);
const pct=(v,d=2)=>(v>=0?"+":"−")+Math.abs(v).toFixed(d)+"%", pc1=v=>v==null?"—":pct(v*100,1), axPct=v=>(v>0?"+":v<0?"−":"")+Math.abs(v).toFixed(Math.abs(v)<10&&v%1?1:0)+"%";
const money=v=>v==null?"—":"$"+(v>0&&v<.01?v.toFixed(8).replace(/0+$/,""):v.toLocaleString("en-US",{minimumFractionDigits:v<1?4:2,maximumFractionDigits:v<1?4:2}));
const usd=(v,d=0)=>v==null?"—":(v<0?"−":"")+"$"+Math.abs(v).toLocaleString("en-US",{minimumFractionDigits:d,maximumFractionDigits:d});
const susd=(v,d=2)=>v==null?"—":(v>=0?"+":"−")+"$"+Math.abs(v).toLocaleString("en-US",{minimumFractionDigits:d,maximumFractionDigits:d});
const gain=v=>v==null?"—":Math.abs(v)<.005?"$0":susd(v), big=v=>v==null?"—":"$"+compact.format(v), sum=(L,f)=>L.reduce((a,x)=>a+(f(x)||0),0);
const tf=(o,timeZone="America/New_York")=>{const f=new Intl.DateTimeFormat("en-US",{timeZone,...o});return d=>d==null||isNaN(new Date(d))?"—":f.format(new Date(d));};
const D1={month:"short",day:"numeric"}, T1={hour:"numeric",minute:"2-digit"};
const et={time:tf(T1),day:tf(D1),short:tf({...D1,...T1}),long:tf({weekday:"short",...D1,...T1}),wd:tf({weekday:"short",day:"numeric"})};
const utc={day:tf(D1,"UTC"),year:tf({...D1,year:"numeric"},"UTC"),long:tf({weekday:"short",...D1,year:"numeric"},"UTC"),mon:d=>tf({month:"short"},"UTC")(d)+" ’"+String(new Date(d).getUTCFullYear()).slice(2),my:tf({month:"short",year:"numeric"},"UTC")};
const etDay=d=>new Intl.DateTimeFormat("en-CA",{timeZone:"America/New_York",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date(d));
const noon=d=>Date.parse(String(d).slice(0,10)+"T12:00:00Z"), dayTxt=d=>utc.day(noon(d)), dayFull=d=>utc.year(noon(d)), monYear=d=>utc.my(noon(d));
function ago(s){if(!s)return "not yet";const m=(Date.now()-new Date(s))/6e4;return m<1?"just now":m<60?Math.round(m)+" min ago":m<2880?Math.round(m/60)+" h ago":Math.round(m/1440)+" days ago";}
const stdev=a=>{if(a.length<2)return 0;const m=sum(a,x=>x)/a.length;return Math.sqrt(sum(a,x=>(x-m)**2)/(a.length-1));};
const brief=n=>String(n||"").replace(/[\s,]+(Class [A-Z]\b|Common S(tock|hares)|Ordinary Shares|American Depositary|Series [A-Z]\b).*$/i,"");       // without the share class

/* ---------- blocks: every block on the page is made here, so they all share one shape */
const Q=[], later=f=>Q.push(f), drawAll=()=>{while(Q.length)Q.shift()();};             // charts are drawn once their block is on the page and has a width; what they add runs last
const chart=(draw,c="")=>{const h=el("div",{class:"chart "+c});later(()=>draw(h));return h;};
const empty=text=>el("div",{class:"empty",text}), key=(c,line)=>el("i",{class:"key"+(line?" line":""),style:`background:${c}`});
function block({w=12,title,sub,tools,note,c=""},...kids){
  return el("section",{class:`b c${w} ${c}`},title&&el("header",{},el("div",{},el("h2",{text:title}),sub&&el("span",{class:"sub",text:sub})),tools),...kids,note&&el("p",{class:"note"},note));
}
/* one number: label, value, colour class, line below, its class, extra picture */
const tile=([l,v,c,s,sc,extra])=>el("div",{class:"tile"},el("div",{class:"l",text:l}),el("div",{class:"v num "+(c||""),text:v,title:v}),el("div",{class:"s num "+(sc||""),text:s||""}),extra);
const tiles=(list,hero)=>el("section",{class:"b tiles"+(hero?" hero":""),style:`--n:${list.length}`},...list.map(tile));
const meter=(share,color,mark)=>el("div",{class:"meter"},el("i",{style:`left:0;width:${Math.max(0,Math.min(1,share))*100}%;background:${color}`}),mark!=null&&el("em",{style:`left:${Math.min(1,mark)*100}%`}));
const two=(a,b,l,c)=>el("span",{class:"two"+(l?" l":"")},a instanceof Node?a:el("span",{text:a}),el("small",{class:c||"",text:b,title:b}));
const pill=(v,text)=>el("span",{class:"pill num "+cls(v),text});
const live=k=>{const off=k&&rep(k).enabled===false;return el("span",{class:"live"+(off?" off":""),text:off?"PAUSED":"LIVE"});};
function seg(items,on,set,sm,label){return el("div",{class:"seg"+(sm?" sm":""),role:"group","aria-label":label},...items.map(([k,l])=>el("button",{"aria-pressed":String(k===on),text:l,"data-f":(label||"")+k,onclick:()=>{set(k);update();}})));}
/* one table: cols [{h, f, l (left), c (class of a cell), k (sort key), t (hover text)}]; card(r) gives the two-line row for phones */
function table(cols,rows,{none="Nothing here yet.",card,go,on,sort,wide}={}){
  if(!rows.length)return empty(none);
  const act=r=>go?{tabindex:"0","aria-selected":on?String(!!on(r)):null,"data-f":"row"+(r.sym||r.method||""),onclick:()=>go(r),onkeydown:e=>{
    if(e.key==="Enter"||e.key===" "){e.preventDefault();go(r);}const n={ArrowDown:"nextElementSibling",ArrowUp:"previousElementSibling"}[e.key],x=n&&e.currentTarget[n];if(n){e.preventDefault();if(x)x.focus();}}}:{};
  if(card&&phone())return el("ul",{class:"cards num"},...rows.map(r=>{const c=card(r);return el("li",act(r),el("div",{},el("b",{text:c[0]}),el("b",{class:c[2],text:c[1]})),el("div",{class:"mut"},el("span",{text:c[3]}),el("span",{text:c[4]})));}));
  const klass=(c,r)=>[c.l&&"l",c.w&&"wide",r&&c.c&&c.c(r)].filter(Boolean).join(" ");
  return el("div",{class:"tscroll",style:wide?`max-height:${wide}px`:null},el("table",{class:"tbl num"},el("thead",{},el("tr",{},...cols.map(c=>el("th",{class:klass(c)+(c.k?" s":""),title:c.t,onclick:c.k&&sort?()=>sort.set(c.k):null,
      "aria-sort":c.k&&sort&&sort.k===c.k?(sort.dir>0?"ascending":"descending"):null,text:c.h+(c.k&&sort&&sort.k===c.k?(sort.dir>0?" ↑":" ↓"):"")})))),
    el("tbody",{},...rows.map(r=>el("tr",{class:go?"go":"",...act(r)},...cols.map(c=>el("td",{class:klass(c,r)},c.f(r)??"—")))))));
}
/* a section that is built only while it is open, and stays open when new data arrives */
function more(id,title,build){
  const box=el("div",{class:"grid"}),d=el("details",{class:"more"},el("summary",{text:title}),box),fill=()=>{box.replaceChildren(...(d.open?[build()].flat().filter(Boolean):[]));};
  d.open=st.open.has(id);fill();
  d.addEventListener("toggle",()=>{if(d.open===st.open.has(id))return;d.open?st.open.add(id):st.open.delete(id);fill();drawAll();});
  return d;
}
const defs=rows=>el("dl",{class:"defs"},...rows.filter(r=>r[1]).flatMap(([l,t])=>[el("dt",{text:l}),el("dd",{},t)]));
const trusted=(tag,html,...kids)=>{const e=el(tag);e.innerHTML=html;e.append(...kids);return e;};                     // only for texts written in these files
