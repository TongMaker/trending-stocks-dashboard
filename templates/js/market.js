/* ================= Market page ================= */
const LISTS=[["active","Active"],["day","Day picks"],["swing","Swing"],["position","Position"],["hold","Hold picks"],["newest","Newest"]];
/* the market on screen: trending stocks or small companies, both {stocks, lists, picks} */
const mk=()=>(DATA.market||{})[st.m]||DATA.market.trend, isSmall=()=>st.m==="small", stock=(sym,m)=>((DATA.market[m||st.m]||{}).stocks||[]).find(s=>s.sym===sym);
function cur(){const M=mk(),L=(M.lists||{})[st.list];if(!L)return M.stocks;const by=new Map(M.stocks.map(s=>[s.sym,s]));return L.map(x=>by.get(x)).filter(Boolean);}
function pickOf(sym,list){const P=(mk().picks||{}).periods,L=P&&P[list||st.list];return L?L.top.find(r=>r.sym===sym):null;}
function openList(k){st.list=k;const c=cur();st.sel=c[0]&&c[0].sym;st.cmp=[];st.slot={};c.slice(0,3).forEach(x=>addCmp(x.sym));}
function addCmp(sym){const used=new Set(Object.values(st.slot));let k=0;while(used.has(k))k++;st.slot[sym]=k;st.cmp.push(sym);}
function select(sym){st.sel=sym;update();const d=document.querySelector(".detail"),r=d&&d.getBoundingClientRect();
  if(r&&r.top>innerHeight-160)d.scrollIntoView({behavior:matchMedia("(prefers-reduced-motion:reduce)").matches?"auto":"smooth",block:"start"});}
function openStock(sym,m){st.v="market";if(st.m!==m){st.m=m;openList("active");}st.sel=sym;update();}

/* ---------- prices of one stock over a period: {pts [{k,x,y,v,o,h,l}], base, price, ret, intraday, label} */
function prep(){
  ((DATA.small_caps||{}).rows||[]).forEach(r=>{r.name=brief(r.name);});
  Object.values(DATA.market||{}).forEach(M=>(M&&M.stocks||[]).forEach(s=>{
    s.name=brief(s.name);s.intra=s.intra||{t:[],c:[],v:[]};s._days=s.intra.t.map(t=>etDay(t*1000));s._sessions=[...new Set(s._days)];s.pos=(s.price-s.lo)/((s.hi-s.lo)||1);}));
}
function series(s,h){
  const D=s.daily,n=D.c.length,price=D.c[n-1];
  if(h==="1D"||h==="5D"){
    const want=h==="1D"?1:5,days=s._sessions.slice(-want);
    if(days.length){
      const set=new Set(days),I=s.intra,pts=[];I.t.forEach((t,i)=>{if(set.has(s._days[i]))pts.push({k:t,x:t*1000,y:I.c[i],v:I.v[i]});});
      let bi=D.d.indexOf(days[0])-1;if(bi<0)bi=Math.max(0,n-1-want);const base=D.c[bi];
      if(pts.length>1)return {pts,base,price,ret:(price/base-1)*100,intraday:true,label:h==="1D"?"Previous close":"Close "+dayTxt(D.d[bi])};
    }
    return daily(s,Math.max(0,n-1-want),price);                     // no 5-minute bars: daily closes
  }
  let start=Math.max(0,n-1-(DAYS[h]||0));
  if(h==="YTD"){const y=D.d[n-1].slice(0,4)+"-01-01";start=0;for(let i=n-1;i>=0;i--)if(D.d[i]<y){start=i;break;}}
  return daily(s,start,price);
}
function daily(s,start,price){
  const D=s.daily,base=D.c[start],pts=[];for(let i=start;i<D.c.length;i++)pts.push({k:D.d[i],x:noon(D.d[i]),y:D.c[i],v:D.v[i],h:D.h[i],l:D.l[i],o:D.o?D.o[i]:null});
  return {pts,base,price,ret:(price/base-1)*100,intraday:false,label:"Close "+dayTxt(D.d[start]),partial:start===0};
}
const dateOf=(S,h)=>(p,long)=>S.intraday?long?et.long(p.x):(h==="1D"?et.time:et.wd)(p.x):long?utc.long(p.x):S.pts.length>80?utc.mon(p.x):utc.day(p.x);

/* ---------- blocks */
const listName=()=>st.list==="active"?"Most active":st.list==="newest"?"Newest":(((mk().picks||{}).periods||{})[st.list]||{}).label||st.list;
function listNote(){
  const K=mk().picks,P=K&&K.periods&&K.periods[st.list],small=isSmall();
  if(!P)return !small?"":st.list==="newest"?"The most recently listed companies that trade at least $20M a day. A company needs only 3 days of trading to appear.":`The most traded companies listed in the last ${mk().years} years, by yesterday's dollar volume.`;
  const FL=K.feature_label||{},w=Object.entries(P.weights).filter(x=>x[1]>=.05).map(([k,v])=>`${FL[k]||k} ×${+(+v).toFixed(2)}`).join(", ");
  let t=`${P.label}: top 10 of ${P.of||K.universe.length} ${small?"newer companies":"liquid large companies"}, ${P.live?"ranked at 9:36 AM ET today by":`scored at the ${dayTxt(K.session)} close from`} ${w}. `+(P.note?P.note+" ":"");
  const B=!small&&(tests("picks")||{})[st.list];
  if(B){const h=B.full.hits;t+=`Record over 1 year, top 5 held, after costs: ${pc1(B.full.total_return)}, against ${pc1(B.universe.total_return)} for all ${K.universe.length} stocks and ${pc1(B.spy.total_return)} for SPY. The picks beat the middle stock ${Math.round(h.beat/h.n*100)}% of the time; a coin flip gives 50%.`;}
  return t;
}
function watchlist(R){
  const {k,dir}=st.sort,P=((mk().picks||{}).periods||{})[st.list]||{},FL=(mk().picks||{}).feature_label||{},S=(mk().picks||{}).session;
  R.sort((a,b)=>(typeof a[k]==="string"?a[k].localeCompare(b[k]):a[k]-b[k])*dir);
  const why=r=>"Strongest: "+Object.entries(r.pk.parts).sort((a,b)=>b[1]-a[1]).slice(0,2).map(([f,v])=>`${FL[f]||f} ${v>=0?"+":""}${v.toFixed(1)}`).join(", ");
  const sub=st.list==="active"?isSmall()?`by dollar volume, ${dayTxt(S)}`:"by today's volume":st.list==="newest"?"newest first":P.live?"ranked at 9:36 AM ET":`by score, ${dayTxt(S)} close`;
  return block({title:(LISTS.find(x=>x[0]===st.list)||["",listName()])[1],sub,note:listNote()},table([
    {h:"#",k:"rank",f:r=>el("span",{class:"mut",text:r.rank})},{h:"Stock",l:1,k:"sym",f:r=>two(el("span",{class:"sym",text:r.sym,title:r.pk?why(r):null}),r.s.name,1)},{h:"Trend",l:1,f:r=>spark(r.S.pts.map(p=>p.y),r.S.base)},
    {h:"Price",k:"price",f:r=>el("span",{"data-px":r.sym,text:money(r.price)})},{h:st.h,k:"ret",f:r=>pill(r.ret,pct(r.ret))},...(P.weights?[{h:"Score",k:"score",w:1,t:"How far above the other stocks",f:r=>r.score==null?"—":(r.score>=0?"+":"−")+Math.abs(r.score).toFixed(1)}]:[{h:"Volume",k:"vol",w:1,f:r=>compact.format(r.vol)}]),
    {h:"52 weeks",k:"pos",w:1,t:"Where the price is between its 52-week low and high",f:r=>el("span",{class:"rbar",title:`${money(r.s.lo)} to ${money(r.s.hi)}`},el("i",{style:`left:calc(${Math.max(0,Math.min(1,r.pos))*100}% - 1px)`}))}],R,
    {go:r=>select(r.sym),on:r=>r.sym===st.sel,sort:{...st.sort,set:k=>{st.sort=st.sort.k===k?{k,dir:-dir}:{k,dir:["sym","rank"].includes(k)?1:-1};update();}},card:r=>[r.sym,pct(r.ret),cls(r.ret),r.s.name,money(r.price)]}));
}
function marketMap(){
  const L=mk().stocks,W=new Set(cur().map(s=>s.sym));
  return block({title:"Market map",sub:`all ${L.length} stocks: size is money traded, colour is ${st.h==="1D"?"today's":"the "+st.h} change`,c:"mapb"},(()=>{const h=el("div",{class:"map"});later(()=>treemap(h,L.map(s=>{const r=series(s,st.h).ret;
    return {k:s.sym,v:s.price*s.vol,ch:r,on:s.sym===st.sel,go:()=>{if(!W.has(s.sym)){st.list="active";}select(s.sym);},title:s.name,rows:[["Price",money(s.price)],["Change",pct(r),cls(r)],["Traded, IEX only",big(s.price*s.vol)]]};})));return h;})());
}
function detail(){
  const s=stock(st.sel)||cur()[0]||mk().stocks[0],S=series(s,st.h),can=S.pts.every(p=>p.o!=null),D=s.daily,n=D.c.length;
  const price=el("div",{class:"p num"}),chg=el("div",{class:"c num"}),head=p=>{const v=p?p.y:S.price,r=(v/S.base-1)*100;price.textContent=money(v);chg.className="c num "+cls(r);       // follows the pointer
    chg.textContent=`${arrow(r)} ${v>=S.base?"+":"−"}${money(Math.abs(v-S.base))} (${pct(r)}) ${p?dateOf(S,st.h)(p,true):PERIOD[st.h]}`;};head(null);
  const L=mkLine(s.sym,S.pts,"",{xl:dateOf(S,st.h)}),candles=can&&st.c==="candles";
  const his=S.pts.map(p=>p.h??p.y),los=S.pts.map(p=>p.l??p.y),w=S.intraday?Math.min(21,n-1):S.pts.length-1,lr=[],vols=S.pts.map(p=>p.v||0),all=sum(vols,x=>x);for(let i=Math.max(1,n-w);i<n;i++)lr.push(Math.log(D.c[i]/D.c[i-1]));
  const cells=[[S.partial?"Since listing":S.label,money(S.base)],[`${st.h} high`,money(Math.max(...his))],[`${st.h} low`,money(Math.min(...los))],[S.intraday?`${st.h} volume`:"Average volume",compact.format(S.intraday?all:all/vols.length)],
    [S.intraday?"Volatility, 1M":"Volatility",(stdev(lr)*Math.sqrt(252)*100).toFixed(1)+"%"],["52-week high",money(s.hi)],["52-week low",money(s.lo)],["From 52-week high",pct((S.price/s.hi-1)*100,1)]];
  return block({title:s.sym,sub:s.name,c:"detail",tools:can&&seg([["line","Line"],["candles","Candles"]],st.c,c=>{st.c=c;try{localStorage.setItem("mp-chart",c);}catch(e){}},1,"Chart style")},
    el("div",{class:"quote"},price,chg),chart(h=>lineChart(h,{lines:[L],candles,height:phone()?290:350,volume:true,base:S.base,onHover:head,live:S.intraday&&mktOpen(),label:`${s.sym} price over ${st.h}: ${pct(S.ret)}`,
      tagFmt:v=>v>=1000?v.toLocaleString("en-US",{maximumFractionDigits:0}):v.toFixed(v<1?4:2),yFmt:v=>v>=1000?compact.format(v):v.toFixed(v<10?2:v<100?1:0),
      rows:p=>[[money(p.y),pct((p.y/S.base-1)*100),cls(p.y-S.base)],p.o!=null&&["Open",p.o.toFixed(2)],p.h!=null&&["High, low",`${p.h.toFixed(2)}, ${p.l.toFixed(2)}`],p.v!=null&&["Volume",compact.format(p.v)]]})),
    cellGrid(cells),...whyPicked(s.sym),...fundamentals(s.sym));
}
const cellGrid=cells=>el("div",{class:"cells num"},...cells.map(([l,v])=>el("div",{},el("div",{class:"l",text:l,title:l}),el("div",{class:"v",text:v,title:v}))));
const sect=(title,text)=>el("div",{class:"sect"},el("b",{text:title}),el("span",{text}));
function whyPicked(sym){
  const pk=pickOf(sym);if(!pk)return [];const K=mk().picks,FL=K.feature_label||{};
  return [sect(`Why ${sym} is number ${pk.rank} in ${K.periods[st.list].label}`,"bars: how far above or below the other stocks"),el("div",{class:"facts num"},...Object.entries(pk.parts).sort((a,b)=>b[1]-a[1]).map(([k,v])=>{const w=Math.min(1,Math.abs(v)/3)*50;
    return el("div",{class:"rw"},el("span",{text:FL[k]||k}),el("span",{class:"tk"},el("em"),el("i",{style:`left:${v>=0?50:50-w}%;width:${w}%;background:var(${v>=0?"--up":"--down"})`})),el("span",{class:cls(v),text:(v>=0?"+":"−")+Math.abs(v).toFixed(1)}));}))];
}
function fundamentals(sym){
  const F=(DATA.fundamentals||{})[sym];
  if(!F)return [sect("Fundamentals",DATA.fundamentals_enabled?"not loaded yet, they are fetched once a day":"add a free Finnhub API key as repository secret FINNHUB_API_KEY to see them")];
  if(F.etf)return [sect("Fundamentals","a fund has none")];
  const n=(v,d=1)=>v==null?"—":v.toLocaleString("en-US",{maximumFractionDigits:d,minimumFractionDigits:d}).replace("-","−"),p=v=>v==null?"—":pct(v,1),pp=v=>v==null?"—":(v<0?"−":"")+Math.abs(v).toFixed(1)+"%",A=F.analysts,an=A?[A.strong_buy+A.buy,A.hold,A.sell+A.strong_sell]:null,tot=an?sum(an,x=>x):0;
  return [sect("Fundamentals",`Finnhub, ${dayTxt(F.as_of_day)}`),cellGrid([["Market value",big(F.market_cap||null)],["Price / earnings",n(F.pe)],["Forward P/E",n(F.fwd_pe)],["Price / sales",n(F.ps)],["Price / book",n(F.pb)],["Earnings per share",usd(F.eps,2)],
    ["Earnings growth",p(F.eps_growth)],["Sales growth",p(F.rev_growth)],["Gross margin",pp(F.gross_margin)],["Net margin",pp(F.net_margin)],["Return on equity",pp(F.roe)],["Debt / equity",n(F.de,2)],
    ["Dividend yield",pp(F.div_yield)],["Beta",n(F.beta,2)],["Industry",F.industry||"—"],["Country",F.country||"—"]]),
    tot?el("div",{class:"facts num",style:"padding-top:10px"},el("div",{class:"rw"},el("span",{text:`${tot} analysts`}),splitBar(an.map((x,i)=>[x,["--up","--faint","--down"][i]])),el("span",{text:`${an[0]} buy, ${an[1]} hold, ${an[2]} sell`}))):null];
}
const splitBar=(parts,label)=>el("div",{class:"split",role:"img","aria-label":label||null},...parts.map(([v,c])=>v?el("i",{style:`flex:${v};background:var(${c})`}):null));
/* every stock of the list with the same weight, bought at the start of the period and held */
function basket(list){
  const S=list.map(s=>({s,S:series(s,st.h)})).filter(x=>x.S.pts.length>1&&x.S.base>0);if(!S.length)return null;
  const keys=[...new Set(S.flatMap(x=>x.S.pts.map(p=>p.k)))].sort((a,b)=>a<b?-1:a>b?1:0),by=S.map(x=>new Map(x.S.pts.map(p=>[p.k,p.y]))),last=S.map(x=>x.S.base),at=new Map(S.flatMap(x=>x.S.pts.map(p=>[p.k,p.x])));
  const pts=keys.map(k=>{let v=0;S.forEach((x,i)=>{const y=by[i].get(k);if(y!=null)last[i]=y;v+=last[i]/x.S.base/S.length;});return {k,x:at.get(k),y:(v-1)*100};});
  return {pts,ret:pts[pts.length-1].y,intraday:S[0].S.intraday,members:S.map(x=>({sym:x.s.sym,ret:(x.S.pts[x.S.pts.length-1].y/x.S.base-1)*100})).sort((a,b)=>b.ret-a.ret)};
}
function together(B,spy){
  if(!B)return block({w:7,title:"All together"},empty("Not enough price history for this period."));
  const xl=dateOf(B,st.h),n=B.members.length,up=B.members.filter(m=>m.ret>0).length,lines=[mkLine(`All ${n}`,B.pts,css("--acc"),{xl,tag:1,on:1})];
  if(spy){const S=series(spy,st.h);lines.push(mkLine("SPY",S.pts.map(p=>({k:p.k,x:p.x,y:(p.y/S.base-1)*100})),css("--mut"),{xl,dash:1}));}
  return block({w:7,title:`All ${n} together`,sub:`same weight each, ${PERIOD[st.h]}`,note:`${pct(B.ret)} together${spy?`, SPY ${pct(series(spy,st.h).ret)}`:""}; ${up} of ${n} stocks are up. Bought at the start of the period and held, without costs.`},
    chart(h=>lineChart(h,{lines,height:250,base:0,tagFmt:v=>pct(v),label:`Equal-weight basket of the ${listName()} list over ${st.h}`})),
    el("div",{class:"legend num"},...B.members.map(m=>el("span",{class:"go",title:`Adds ${pct(m.ret/n)} to the basket`,onclick:()=>select(m.sym)},key(css(m.ret>=0?"--up":"--down")),`${m.sym} ${pct(m.ret,1)}`))));
}
function periods(){
  const data=cur().map(s=>({s,r:H.map(h=>series(s,h).ret)})),mx=H.map((h,j)=>Math.max(1e-9,...data.map(d=>Math.abs(d.r[j])))),go=(sym,h)=>{st.h=h;select(sym);};
  return block({w:5,title:"Returns by period",sub:"click a cell to open it"},el("div",{class:"tscroll"},el("table",{class:"heat num"},el("thead",{},el("tr",{},el("th"),...H.map(h=>el("th",{text:h})))),
    el("tbody",{},...data.map(d=>el("tr",{},el("td",{class:"l",text:d.s.sym}),...d.r.map((v,j)=>el("td",{class:"go"+(H[j]===st.h&&d.s.sym===st.sel?" cur":""),tabindex:"0",style:shade(v,mx[j]),title:`${d.s.sym}, ${H[j]}: ${pct(v)}`,text:pct(v,Math.abs(v)>=100?0:1).slice(0,-1),
      onclick:()=>go(d.s.sym,H[j]),onkeydown:e=>{if(e.key==="Enter")go(d.s.sym,H[j]);}}))))))));
}
const shade=(v,mx)=>`background:color-mix(in srgb,var(${v>=0?"--up":"--down"}) ${Math.round(8+Math.min(1,Math.abs(v)/mx)*42)}%,transparent)`;
function compare(){
  const pool=[...cur(),...mk().stocks.filter(x=>st.cmp.includes(x.sym)&&!cur().includes(x))],col=s=>css("--s"+(st.slot[s]+1));
  const lines=st.cmp.map(sym=>{const S=series(stock(sym),st.h);return mkLine(sym,S.pts.map(p=>({...p,raw:p.y,y:(p.y/S.base-1)*100})),col(sym),{xl:dateOf(S,st.h)});});
  return block({title:"Relative performance",sub:`change over the ${PERIOD[st.h]}, pick up to 3`},el("div",{class:"chips",role:"group","aria-label":"Stocks to compare"},...pool.map(s=>{const on=st.cmp.includes(s.sym);
      return el("button",{"aria-pressed":String(on),disabled:!on&&st.cmp.length>=3?"":null,"data-f":"cmp"+s.sym,onclick:()=>{if(on){st.cmp=st.cmp.filter(x=>x!==s.sym);delete st.slot[s.sym];}else addCmp(s.sym);update();}},key(on?col(s.sym):css("--faint"),1),s.sym);})),
    lines.length?chart(h=>lineChart(h,{lines,height:260,base:0,label:"Relative performance of "+st.cmp.join(", "),rows:(p,L)=>[[L.name,`${pct(p.y)}, ${money(p.raw)}`,cls(p.y),L.color]]})):empty("Pick up to 3 stocks above."),
    lines.length?el("div",{class:"legend num"},...lines.map(L=>el("span",{},key(L.color,1),`${L.name} ${pct(L.pts[L.pts.length-1].y)}`))):null);
}
/* ---------- small companies: the whole ranking behind the lists */
const scoreOf=(r,W)=>{let s=0,t=0;for(const[k,w]of Object.entries(W)){if(!w)continue;s+=w*((r.pct||{})[k]??50);t+=w;}return t?s/t:50;};
const memo=k=>{const m=learnt(k).memory;return m?`the last ${m/12} years of data`:"all past data"};
function ranking(D){
  const W=st.scw||(st.scw={...D.default_weights}),K=D.kpis,LBL=Object.fromEntries(K.map(k=>[k.key,k.label])),U=D.universe||{},N=D.rules.new_years,sk=st.scsort||"live",set=k=>{st.scsort=k;update();};
  const rows=D.rows.map(r=>({...r,live:scoreOf(r,W)})),of=(r,k)=>k==="live"?r.live:(r.pct||{})[k]??-1;rows.sort((a,b)=>of(b,sk)-of(a,sk));
  const sel=rows.find(r=>r.sym===st.scsel)||rows[0],age=r=>{const y=(Date.now()-noon(r.first))/31557600000;return y<1?Math.round(y*12)+" mo":y.toFixed(1)+" y";};
  const raw={mom3:r=>pc1(r.mom3),mom6:r=>pc1(r.mom6),momx:r=>pc1(r.momx),rs:r=>pc1(r.rs),trend:r=>r.trend==null?"—":Math.round(r.trend*3)+" of 3",high:r=>r.high==null?"—":"−"+((1-r.high)*100).toFixed(0)+"%",liq:r=>big(r.liq),range:r=>r.range==null?"—":(r.range*100).toFixed(1)+"%",
    lowvol:r=>r.range==null?"—":(r.range*100).toFixed(1)+"%",surge:r=>r.surge==null?"—":r.surge.toFixed(1)+"×",new:age,seasoned:age,small:r=>big(r.market_cap),rev:r=>pc1(r.ret1m)},show=(k,r)=>raw[k]?raw[k](r):"—";
  const col=(h,k,c)=>({h,k,f:r=>show(k,r),c:c?r=>r[k]==null?"":cls(r[k]):null,t:`Sort by ${LBL[k]}`}),end=noon(sel.w_end),n=sel.w.length,pts=sel.w.map((c,i)=>{const x=end-(n-1-i)*6048e5;return {k:new Date(x).toISOString().slice(0,10),x,y:c};});
  const best=K.filter(k=>W[k.key]).map(k=>[k.label,(sel.pct||{})[k.key]??50]).sort((a,b)=>b[1]-a[1]).slice(0,3).map(x=>x[0]).join(", ");
  return [
    block({title:"Ranked candidates",sub:`${rows.length} best of ${U.candidates}`},table([{h:"#",f:r=>el("span",{class:"mut",text:rows.indexOf(r)+1})},{h:"Stock",l:1,f:r=>two(el("span",{class:"sym",text:r.sym}),r.name,1)},{h:"Score",k:"live",f:r=>el("b",{text:r.live.toFixed(0)})},{h:"Listed",f:age},{h:"Price",f:r=>money(r.price)},
      col("3M","mom3",1),col("6M","mom6",1),col("vs SPY","rs",1),col("Off high","high"),col("Traded","liq"),col("Daily range","range"),col("Volume surge","surge"),col("Value","small")],rows,
      {go:r=>{st.scsel=r.sym;update();},on:r=>r.sym===sel.sym,sort:{k:sk,dir:-1,set},wide:560,card:r=>[r.sym,r.live.toFixed(0),"",r.name,`${money(r.price)}, 6M ${pc1(r.mom6)}`]})),
    block({w:5,title:sel.sym,sub:`${sel.name}, score ${sel.live.toFixed(0)}`,note:`First trade ${dayFull(sel.first)}${sel.industry?`, ${sel.industry}`:""}. Strongest KPIs: ${best}. The bars compare it with all ${U.candidates} candidates; green is the best third.`},
      chart(h=>lineChart(h,{lines:[mkLine(sel.sym,pts,"")],height:180,base:pts[0].y,yFmt:v=>"$"+v.toFixed(v<10?2:0),label:`${sel.sym} weekly closes`,rows:p=>[[money(p.y),pct((p.y/pts[0].y-1)*100),cls(p.y-pts[0].y)]]})),
      el("div",{class:"facts num"},...K.filter(k=>W[k.key]||D.default_weights[k.key]).map(k=>{const p=(sel.pct||{})[k.key]??50;return el("div",{class:"rw"},el("span",{text:k.label}),el("span",{class:"tk"},el("i",{style:`left:0;width:${p}%;background:var(${p>=67?"--up":p<=33?"--down":"--s4"})`})),el("span",{text:show(k.key,sel)}));}))),
    block({w:7,title:"How much each KPI counts",sub:"0 = ignore, 3 = most",tools:el("button",{class:"tag",text:"Reset",onclick:()=>{st.scw=null;update();}}),note:`The weights ${learnt("small").to?`are learned again every month from how well each KPI ranked the next month's returns, on ${memo("small")} up to ${dayFull(learnt("small").to)}`:"come from how well each KPI ranked the next month's returns"}. Your changes only re-rank this page; the bot keeps its own weights.`},
      el("div",{class:"kset"},...K.map(k=>el("div",{},el("span",{},k.label,W[k.key]%1?el("small",{text:" "+(+W[k.key]).toFixed(2)}):null),seg([0,1,2,3].map(v=>[v,String(v)]),Math.round(W[k.key]||0),v=>{W[k.key]=v;},1,k.label)))))];
}
function lookBack(D){
  const V=D.validation;if(!V)return block({title:"Did the ranking help?"},empty("Not enough history for this check yet."));
  const items=[[`Top ${V.n||20} by score`,V.top20],["All candidates",V.all],[`Bottom ${V.n||20}`,V.bottom20],["SPY",V.spy]],mx=Math.max(1e-9,...items.map(x=>Math.abs(x[1])));
  return block({title:"Did the ranking help?",sub:`the same ranking on ${dayFull(V.as_of)}, held until today`,note:`${Math.round(V.top20_beat_median*100)}% of the top group beat the middle company and ${Math.round(V.top20_up*100)}% rose. One period of 3 months is a small sample, so this is a check, not proof.`},
    el("div",{class:"facts num",style:"padding-top:12px"},...items.map(([l,v])=>el("div",{class:"rw"},el("span",{text:l}),el("span",{class:"tk"},el("em"),el("i",{style:`left:${v>=0?50:50-Math.abs(v)/mx*50}%;width:${Math.abs(v)/mx*50}%;background:var(${v>=0?"--up":"--down"})`})),el("span",{class:cls(v),text:pc1(v)})))),
    el("p",{class:"note"},"Best ranked then: "+(V.top||[]).slice(0,10).map(t=>`${t.sym} ${pc1(t.fwd)}`).join(", ")+"."));
}
function marketView(){
  const M=mk(),small=isSmall(),have=LISTS.filter(([k])=>k==="active"||((M.lists||{})[k]||[]).length),which=seg([["trend","Trending stocks"],["small","Small companies"]],st.m,k=>{st.m=k;openList("active");},0,"Which stocks");
  if(small&&!DATA.market.small)return [el("div",{class:"tools"},which),block({title:"Small companies"},empty("The small-company screen runs once a day. It has not reported yet."))];
  const list=cur(),R=list.map((s,i)=>{const S=series(s,st.h),pk=pickOf(s.sym);return {s,S,rank:i+1,sym:s.sym,price:S.price,ret:S.ret,vol:s.vol,pos:s.pos,score:pk?pk.score:null,pk};}),n=R.length,up=R.filter(r=>r.ret>=0).length,by=[...R].sort((a,b)=>b.ret-a.ret),B=basket(list),spy=stock("SPY","trend");
  const old=list.filter(s=>s.daily.c.length>=50),above=old.filter(s=>s.price>sum(s.daily.c.slice(-50),x=>x)/50).length,spyS=spy&&series(spy,st.h),D=DATA.small_caps,U=(D||{}).universe||{};
  return [el("div",{class:"tools"},which,seg(have,st.list,openList,0,"Stock list"),el("span",{class:"grow"}),seg(H.map(h=>[h,h]),st.h,h=>{st.h=h;},0,"Period")),
    tiles([[`All ${n} together`,B?pct(B.ret):"—",B&&cls(B.ret),`same weight each, ${PERIOD[st.h]}`],["SPY",spyS?pct(spyS.ret):"—",spyS&&cls(spyS.ret),"same period"],["Rising",`${up} of ${n}`,"","","",splitBar([[up,"--up"],[n-up,"--down"]],`${up} rising, ${n-up} falling`)],
      ["Above 50-day average",old.length?`${above} of ${old.length}`:"—","","","",old.length?splitBar([[above,"--up"],[old.length-above,"--down"]]):null],["Best",by[0].sym,"",`${arrow(by[0].ret)} ${pct(by[0].ret)}`,cls(by[0].ret)],["Weakest",by[n-1].sym,"",`${arrow(by[n-1].ret)} ${pct(by[n-1].ret)}`,cls(by[n-1].ret)]],1),
    el("div",{class:"col c5"},watchlist(R),marketMap()),el("div",{class:"col c7"},detail()),
    together(B,small||!list.includes(spy)?spy:null),periods(),
    more("cmp","Compare stocks",compare),
    ...(small&&D&&(D.rows||[]).length?[more("rank",`Full ranking: ${U.candidates} candidates, and what the score values`,()=>ranking(D)),more("back","Did the ranking help? A check on the last 3 months",()=>lookBack(D)),
      el("p",{class:"legal",style:"grid-column:1/-1;margin-top:2px"},`${(U.assets||0).toLocaleString("en-US")} stocks scanned ${ago(D.as_of)}: ${U.newer} first traded on Alpaca in the last ${D.rules.new_years} years, ${U.candidates} of them cost at least $${D.rules.min_price} and trade enough. Funds, warrants and preferred shares are left out. Companies taken off the market are missing, which flatters past results. New companies swing hard and can lose most of their value.`)]:[])];
}
