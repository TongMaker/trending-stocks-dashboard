/* ================= Trading page: every bot reports in the same shape, so every bot has the same blocks ================= */
const rep=k=>bot(k)||{}, held=k=>(rep(k).positions||[]).map(p=>({...p,bot:k})), closed=k=>(rep(k).trades||[]).map(t=>({...t,bot:k})), stat=k=>rep(k).stats||{trades:0,wins:0,net_pnl:0};
const openGain=k=>sum(rep(k).positions||[],p=>p.upl), total=k=>(stat(k).net_pnl||0)+openGain(k), todayOf=k=>(acct().today||{})[k]??null, limit=k=>(rep(k).alloc||0)*(acct().equity||0);
/* money a position ties up: its value, or the cash set aside for options that were sold */
function used(p){const L=p.legs||[],s=L.find(l=>l.side==="sell"),b=L.find(l=>l.side==="buy"&&s&&l.kind===s.kind);return s?Math.abs(s.k-(b?b.k:0))*100*p.qty:Math.abs(p.qty)*p.price*(L.length?100:1);}
const usedBy=k=>sum(rep(k).positions||[],used);
const noRoom=()=>usedBy("options")>0&&usedBy("options")>=limit("options");                    // its open trades fill its share: nothing new until they end
function state(k){
  const s=rep(k).status;return !bot(k)?["","Not run yet"]:s==="error"?["err","Error"]:s==="halted"?["warn","Daily loss limit"]:rep(k).enabled===false?["","Paused"]:s==="market closed"?["","Market closed"]:["on",s==="in cash"?"In cash":"Running"];
}
function clockState(){                                              // exchange clock from the last account report; the regular hours are the fallback
  const now=Date.now(),C=acct().clock||{},no=Date.parse(C.next_open),nc=Date.parse(C.next_close);
  if(no&&nc&&now<Math.max(no,nc)+36e5){const open=nc<no?now<nc:now>=no&&now<nc;return {open,at:open?nc:now<no?no:null};}
  const p=Object.fromEntries(new Intl.DateTimeFormat("en-US",{timeZone:"America/New_York",weekday:"short",hour:"numeric",minute:"numeric",hour12:false}).formatToParts(new Date()).map(x=>[x.type,x.value])),m=(+p.hour%24)*60+ +p.minute;
  return {open:!["Sat","Sun"].includes(p.weekday)&&m>=570&&m<960,at:null};
}
const mktOpen=()=>clockState().open;

/* ---------- words: what a bot does, and what it does next */
function learnHow(k){
  const t=learnt(k),M=(DATA.training||{}).month;if(!t.to||!M)return "";
  const next=Date.UTC(+M.slice(0,4),+M.slice(5,7),1),late=Date.now()-next>8*864e5;
  return `Its ranking is trained again at the start of every month on ${memo(k)}. Last trained on data up to ${dayFull(t.to)}.`+(late?" The next training is overdue.":` Next: ${utc.year(next)}.`);
}
function testsOf(k,bench,what){
  const T=tests(k);if(!T||!T.strategies)return "";const a=T.strategies.find(s=>s.live),b=T.strategies.find(s=>s.key===bench),v=(s,x)=>pct(s.split[x].base.total_return*100,0),y=d=>d.slice(0,4);
  return `${what}: ${v(a,"is")} in ${y(T.split.is[0])}–${y(T.split.is[1])} and ${v(a,"oos")} since ${y(T.split.oos[0])} (${b.name}: ${v(b,"is")} and ${v(b,"oos")}). Worst drop ${pct(a.metrics.max_drawdown*100,0)}.`;
}
const PAUSED=["Paused","It opens no new trades. Its share of the account stays in cash."];
function rules(k){
  const R=rep("small").rules||{top:10,keep:30,stop:.15},S=rep("daily").schedule,X=rep("crypto").rule,F=rep("crypto").filter,paused=rep(k).enabled===false?[PAUSED]:[];
  return [...paused,...({
    trending_5min:()=>[["Trades","Today's top 10 trending stocks on 5- and 15-minute bars. It buys, or shorts when prices fall."],["Closes","At its stop or target, and everything before the market closes."],["News","It reads the headlines of all 40 stocks and compares them. It skips a trade that goes against the stock's news of the last hours."],["In tests","No proven edge. The methods lost about 2% in the months they were not tuned on; with the news rule about 0.6%."]],
    small_5min:()=>[["Trades","The ten newer companies with the busiest opening at 9:36 AM ET, on 5-minute bars. It skips a stock whose buying and selling prices are more than 0.3% apart."],["Closes","At its stop or target, and everything before the market closes."],["In tests","None of 205 setups made money after costs. Of 36 ways to trade them, most of them cheaper, none made money in both 2025 and 2026."]],
    small:()=>[["Buys",`The top ${R.top} newer companies, in equal parts. It trades from 10:35 AM ET, when the gap between buying and selling prices costs about 0.06%; at 9:31 it is 0.4%.`],["Sells",`When a company falls out of the top ${R.keep}, or ${Math.round(R.stop*100)}% below its buying price.`],
      ["Market filter",R.weak?`It buys at ${Math.round(R.weak*100)}% size while SPY is below its 200-day average.`:"It stays in cash while SPY is below its 200-day average."],["Learns",learnHow("small")],["In tests",testsOf("small","spy","After costs")+" No proven edge over SPY."]],
    daily:()=>[["Holds","SPY while it closes above its 200-day average, and always around the turn of the month and in the last days of the year."],["Dates",S?`Buys at the open on ${dayTxt(S.buy_open)} at the latest, and sells at the open on ${dayTxt(S.sell_open)} if SPY is below its average then.`:""],["In tests","1994–2026, after costs: +8% to +12% a year, against +8% to +14% for always holding SPY. Its worst drop was −25%, against −55%."]],
    options:()=>[["Sells","Weekly SPY put spreads while SPY is above its 200-day average: it is paid now, and loses if SPY falls below the strikes."],["Old trades","A put from the earlier strategy is managed until it expires."+(noRoom()?" Until then there is no room for new spreads.":"")],["In tests","On real option prices since 2024 it earned less than holding SPY; over 18 years of modelled prices it earned about nothing."]],
    crypto:()=>X&&X.n?[["Buys",`Once a day, at midnight UTC: up to ${X.N} coins that closed above their highest price of the last ${X.n} days, best score first. It never bets on falling prices.`],["Sells",`After ${X.hold} days${X.renew?", later if the coin keeps making new highs":""}, or earlier if the price falls below its ${X.n/2}-day low${X.stop?` or ${Math.round(X.stop*100)}% below the buying price`:""}.`],
      ["Market filter",F?`It buys only while Bitcoin is above its ${F.days}-day average.`:""],["Learns",learnHow("crypto")],["In tests",testsOf("crypto","btc","After fees")+" Promising, not proven: seven rules that ranked above it failed later, and two coins made most of the later gain."]]:[],
  }[k]||(()=>[]))()].filter(r=>r[1]);
}
function next(k){                                                   // one sentence per bot, from its last report
  const B=rep(k),open=mktOpen(),T=acct().trend||{},F=rep("crypto").filter,today=etDay(Date.now()),C=acct().clock||{},later=C.next_open&&etDay(C.next_open)===today;
  const wait=(what,avg,last)=>`Waits until ${what} closes above ${money(avg)}, its long-term average. Last close: ${money(last)}.`;
  if(!bot(k))return "Has not reported yet.";
  if(B.status==="error")return "Its last check failed. It tries again within minutes.";
  if(k.endsWith("5min")){
    if(B.enabled===false)return "Paused: no new trades, its share stays in cash.";
    const at=(B.methods||[]).map(m=>(m.window||"").split("–")[0]).filter(Boolean).sort()[0];
    return open?"Checks its ten stocks every minute and closes everything before the end of the day.":`Starts looking for trades${at?` at ${at.replace(/^0/,"")} AM ET`:""} ${later?"today":"on the next trading day"}.`;
  }
  if(k==="small")return (open?"Checks its stops and its list every minute.":"Its stops wait at Alpaca. It updates its holdings from 10:35 AM ET on the next trading day.")+(T.on===false&&(B.rules||{}).weak?` Buys at ${Math.round(B.rules.weak*100)}% size while SPY is weak.`:"");
  if(k==="daily"){
    const o=(B.pending||[])[0],h=(B.positions||[])[0],s=B.schedule;
    if(o)return `Has an order in: ${o.side} ${o.qty} ${o.sym}${open?"":" at the next open"}.`;
    if(h)return `Holds ${h.qty} ${h.sym}.`+(s?T.on===false?` Sells at the open on ${dayTxt(s.sell_open)} unless SPY is above its 200-day average.`:" Keeps it while SPY closes above its 200-day average.":"");
    return !s?"":s.buy_open===today?(open?"Buys SPY today.":"Buys SPY at today's open."):`Buys SPY at the open on ${dayTxt(s.buy_open)}, or earlier if SPY closes above its 200-day average.`;
  }
  if(k==="options"&&noRoom()){const p=B.positions[0];return `Opens nothing new until its old put ends${p.exp?` on ${dayFull(p.exp)}`:""}: the put ties up ${usd(usedBy(k))}, and the bot's limit is ${usd(limit(k))}.`;}
  if(k==="options")return T.on==null?"":T.on?"Can open a new put spread between 10:00 AM and 3:00 PM ET.":wait("SPY",T.ma200,T.spy);
  return F?F.on?"Looks for new highs at midnight UTC.":wait("Bitcoin",F.average,F.btc):"";
}

/* ---------- blocks */
const what=r=>mname(r.method)+(r.side==="short"&&!r.legs?", short":""), many=r=>Math.abs(r.qty).toLocaleString("en-US",{maximumFractionDigits:4});
const who=r=>{const w=what(r),one=st.b!=="all";return one||r.bot==="options"?w:w===BNAME[r.bot]?w:`${BNAME[r.bot]}, ${w}`;};
const reason=r=>{const t=String(r.reason||"").replace(/_/g," ").replace(/^eod$/,"end of day");return t?t[0].toUpperCase()+t.slice(1):"—";};
function botCards(){
  const gain=v=>v==null?"—":Math.abs(v)<.005?"$0":susd(v,Math.abs(v)<999.5?2:0);              // small cards: from $1,000 on without cents
  const A=acct(),h1=((A.history||{})["1D"]||{}).e||[],n=sum(BOTS,k=>(rep(k).positions||[]).length);
  const card=(k,dot,note,v,tot,line,base)=>el("button",{class:"bot","aria-pressed":String(st.b===k),"data-f":"bot"+k,onclick:()=>{st.b=k;update();}},el("span",{class:"n"},k!=="all"&&key(`var(${BCOL[k]})`),el("b",{text:BNAME[k]}),el("span",{class:"dot "+dot,title:note})),
    el("span",{class:"v num "+tone(v),text:gain(v)}),spark(line,base),el("small",{class:"num",text:tot}));
  const gains=BOTS.reduce((a,k)=>a+total(k),0);
  return el("div",{class:"bots",role:"group","aria-label":"Choose a bot"},card("all","on","",A.day_pl??null,`${n} open, total ${gain(gains)}`,h1,A.last_equity),
    ...BOTS.map(k=>{const [dot,s]=state(k),p=(rep(k).positions||[]).length;return card(k,dot,s,todayOf(k),`${p&&["Running","Market closed"].includes(s)?p+" open":s==="Market closed"?"None open":s}, total ${gain(total(k))}`,((DATA.curves||{})[k]||[]).map(x=>x[1]),0);}));
}
function numbers(k){
  const ks=k==="all"?BOTS:[k],A=acct(),n=sum(ks,x=>stat(x).trades),w=sum(ks,x=>stat(x).wins),pl=sum(ks,x=>stat(x).net_pnl),pos=ks.flatMap(held),up=sum(pos,p=>p.upl),use=sum(ks,usedBy),max=k==="all"?A.equity:limit(k);
  const rest=[["Open gain",gain(pos.length?up:0),pos.length?tone(up):"",`${pos.length||"no"} open position${pos.length===1?"":"s"}`],["Closed gain",gain(n?pl:0),n?tone(pl):"",`${n||"no"} closed trade${n===1?"":"s"}`],["Win rate",n?Math.round(w/n*100)+"%":"—","",n?`${w} won, ${n-w} lost`:"no closed trades yet"]];
  if(k==="all")return tiles([["Account value",usd(A.equity,2),"",A.day_pl==null?"":`${arrow(A.day_pl)} ${susd(A.day_pl)} (${pct(A.day_pct??A.day_pl/A.last_equity*100)}) today`,tone(A.day_pl)],...rest,["Cash",usd(A.cash),"",A.equity?`${Math.round(A.cash/A.equity*100)}% of the account`:"","",A.equity?meter(A.cash/A.equity,css("--mut")):null],
    ["Fees and other",gain((A.today||{}).rest??null),tone((A.today||{}).rest),"today: fees, tests, timing"]],1);
  const t=todayOf(k),[,s]=state(k);
  return tiles([["Total gain",gain(total(k)),tone(total(k)),t==null?"open and closed trades":`${gain(t)} today`,tone(t)],...rest,["Money in use",usd(use),"",`of ${usd(max)}, ${Math.round((rep(k).alloc||0)*100)}% of the account`,"",meter(max?use/max:0,css(BCOL[k]))],["Status",s,"",`checked ${ago(rep(k).as_of)}`]],1);
}
function gainBlock(k){
  const A=acct(),hz=k==="all"?seg([["1D","1D"],["3M","3M"]],st.bh,h=>{st.bh=h;},1,"Account period"):null,H_=phone()?230:318,none=t=>[empty(t)];
  if(k==="all"){
    const h=(A.history||{})[st.bh]||{t:[],e:[]},t=[...h.t],e=[...h.e],day=st.bh==="1D";if(A.equity!=null&&t.length&&day){const n=Math.floor(Date.parse(A.as_of)/1000);if(n>t[t.length-1]){t.push(n);e.push(A.equity);}}
    const pts=t.map((x,i)=>({k:x,x:x*1000,y:e[i]})),base=day&&A.last_equity!=null?A.last_equity:(pts[0]||{}).y;
    return block({w:8,title:"Account value",sub:day?"today, against yesterday's close":"end of each day, past 3 months",tools:hz},...(pts.length<2?none(h.error?"Account history unavailable: "+h.error:"No account history for this period yet."):
      [chart(c=>lineChart(c,{lines:[mkLine("Account",pts,"",{xl:(p,long)=>(day?long?et.short:et.time:long?et.long:et.day)(p.x)})],height:H_,base,live:day&&mktOpen(),label:"Account value "+st.bh,yFmt:v=>"$"+Math.round(v).toLocaleString("en-US"),rows:p=>[[usd(p.y,2),`${susd(p.y-base)} (${pct((p.y/base-1)*100)})`,cls(p.y-base)]]}))]));
  }
  const C=((DATA.curves||{})[k]||[]).map(([t,y])=>({k:t,x:Date.parse(t),y})),hi=C.length?Math.max(...C.map(p=>p.y)):0,lo=C.length?Math.min(...C.map(p=>p.y)):0,long_=C.length&&C[C.length-1].x-C[0].x>72e6;
  return block({w:8,title:"Gain since the first trade",sub:"open and closed trades",note:C.length>1?`Highest ${gain(hi)}, lowest ${gain(lo)}. ${["options","crypto"].includes(k)?"Drawn from the bot's own reports.":"Rebuilt from price bars; the last point is live."}`:""},...(C.length<2?none("The chart starts with this bot's first trade."):
    [chart(c=>lineChart(c,{lines:[mkLine("Gain",C,"",{xl:(p,l)=>(l?et.short:long_?et.day:et.time)(p.x)})],height:H_,base:0,live:mktOpen(),label:`Total gain of ${BNAME[k]}`,yFmt:v=>v?susd(v,Math.abs(v)<10&&v%1?1:0):"$0",tagFmt:v=>susd(v),rows:p=>[["Gain",susd(p.y),cls(p.y)]]}))]));
}
function gauges(ks){
  const T=acct().trend,F=rep("crypto").filter,uses=ks.filter(k=>["daily","options","small"].includes(k)),out=[];
  const says={daily:"SPY daily holds",options:noRoom()?"Options may sell spreads once its old put has ended":"Options sells spreads",small:"Small companies buys full size"};
  if(T&&T.ma200&&uses.length)out.push(gauge("SPY",T.spy,T.ma200,"200-day average",`Above it: ${uses.map(k=>says[k]).join(", ")}.`));
  if(F&&F.average&&ks.includes("crypto"))out.push(gauge("Bitcoin",F.btc,F.average,`${F.days}-day average`,"Above it: Crypto may buy."));
  return out;
}
const nextBlock=(ks,w=4)=>block({w,title:"What happens next"},el("ul",{class:"list"},...ks.map(k=>el("li",{},ks.length>1&&key(`var(${BCOL[k]})`),ks.length>1&&el("b",{text:BNAME[k]+". "}),next(k)))),...(ks.length===1?gauges(ks):[]));
/* when each bot may trade in the session on the clock, in New York time */
function daylines(){
  const C=acct().clock||{},end=Date.parse(C.next_close);if(!end)return null;
  const hm=t=>{const p=Object.fromEntries(new Intl.DateTimeFormat("en-US",{timeZone:"America/New_York",hour:"numeric",minute:"numeric",hour12:false}).formatToParts(new Date(t)).map(x=>[x.type,+x.value]));return p.hour%24+p.minute/60;};
  const O=9.5,Z=hm(end),utc0=hm(noon(etDay(end))+432e5),A=8,B=21,X=h=>(Math.max(A,Math.min(B,h))-A)/(B-A)*100,isToday=etDay(end)===etDay(Date.now()),now=isToday?hm(Date.now()):null,win=k=>{const w=(rep(k).methods||[]).map(m=>(m.window||"").match(/(\d+):(\d+)\D+(\d+):(\d+)/)).filter(Boolean).map(m=>[+m[1]+m[2]/60,+m[3]+m[4]/60]);return w.length?[Math.min(...w.map(x=>x[0])),Math.max(...w.map(x=>x[1]))]:[9.6,15.83];};
  const clip=([a,b])=>[a,Math.min(b,Z-.15)],bar=(k,[a,b],t)=>el("i",{class:rep(k).enabled===false||k==="options"&&noRoom()?"off":"",title:t,style:`left:${X(a)}%;width:${X(b)-X(a)}%;background:var(${BCOL[k]})`}),pt=(k,h,t)=>el("i",{class:"pt",title:t,style:`left:${X(h)}%;background:var(${BCOL[k]})`}),L={
    trending_5min:()=>bar("trending_5min",clip(win("trending_5min")),"looks for trades"),small_5min:()=>bar("small_5min",clip(win("small_5min")),"looks for trades"),small:()=>bar("small",[10+35/60,Math.min(Z,15.5)],"updates its holdings"),
    daily:()=>pt("daily",O,"trades at the open"),options:()=>bar("options",[10,Math.min(Z-.5,15)],"may open spreads"),crypto:()=>pt("crypto",utc0,"checks for new highs")};
  const tick=h=>`${h%12||12} ${h<12?"AM":"PM"}`,labels=phone()?[9,12,15,18,21]:[8,10,12,14,16,18,20];
  return block({w:5,title:isToday?"When each bot trades today":`When each bot trades on ${et.day(end)}`,sub:`New York time, the market is open 9:30 AM to ${et.time(end)}`,note:"Stops work outside these times too. A dashed bar means no new trades for now."},
    el("div",{class:"lanes num"},...BOTS.flatMap(k=>[el("div",{class:"n"},key(`var(${BCOL[k]})`),BNAME[k]),el("div",{class:"ln"},el("s",{style:`left:${X(O)}%;width:${X(Z)-X(O)}%`}),L[k](),now!=null&&now>A&&now<B&&el("u",{style:`left:${X(now)}%`}))]),
      el("div"),el("div",{class:"ax"},...labels.filter(h=>now==null||Math.abs(X(h)-X(now))>8).map(h=>el("span",{style:`left:${X(h)}%`,text:tick(h)})),now!=null&&now>A&&now<B&&el("span",{class:"now",style:`left:${X(now)}%`,text:"now"}))));
}
const moneyBlock=()=>block({w:4,title:"Money in use",sub:"line = the bot's limit",note:"For sold options it is the cash set aside in case they go wrong."+(usedBy("options")>limit("options")*1.05?" Options is above its limit because a put from the earlier strategy is still open; it opens nothing new until then.":"")},el("div",{class:"meters num"},...BOTS.map(k=>{const E=acct().equity||1,u=usedBy(k);
  return el("div",{class:"mrow"},el("div",{class:"h"},el("b",{},key(`var(${BCOL[k]})`),BNAME[k]),el("span",{text:`${usd(u)} of ${usd(limit(k))}`})),meter(u/E,css(BCOL[k]),rep(k).alloc||0));})));
function positionBlocks(pos){
  if(!pos.length||pos.length===1&&!pos[0].stop)return [];const stops=pos.filter(p=>p.stop),w=stops.length?6:12;
  return [block({w,title:"Gain or loss per position",sub:"open now, in dollars"},chart(h=>positionChart(h,pos,"gain"))),
    stops.length?block({w:6,title:"How far from the stop?",sub:"price change since buying"},chart(h=>positionChart(h,stops,"room")),el("div",{class:"legend"},el("span",{},el("i",{class:"key",style:"background:var(--down);width:2px;height:12px"}),"Stop: sold here"),el("span",{},el("i",{class:"key",style:"background:var(--mut);border-radius:50%"}),"Price now"))):null];
}
function openBlock(pos){
  const pc=r=>r.price?` (${pct((r.side==="short"?-1:1)*(r.price/r.entry-1)*100,1)})`:"";
  return block({title:"Open positions",sub:pos.length?String(pos.length):""},table([{h:"Position",l:1,f:r=>two(el("span",{class:"sym",text:r.sym}),who(r),1)},{h:"Quantity",f:many},{h:"Bought at",f:r=>two(money(r.entry),et.short(r.t0))},{h:"Price now",f:r=>money(r.price)},{h:"Value",f:r=>usd(Math.abs(r.qty)*r.price*(r.legs?100:1))},{h:"Stop",f:r=>r.stop?money(r.stop):"—"},{h:"Gain",f:r=>pill(r.upl||0,gain(r.upl||0)+pc(r))}],pos,
    {none:"Nothing open right now.",card:r=>[r.sym,gain(r.upl||0)+pc(r),cls(r.upl||0),who(r),`${many(r)} × ${money(r.entry)} → ${money(r.price)}`]}));
}
function closedBlocks(tr,n){
  const T=table([{h:"Trade",l:1,f:r=>two(el("span",{class:"sym",text:r.sym}),who(r),1)},{h:"Why it closed",l:1,f:r=>el("span",{class:"tag",text:reason(r)})},{h:"Opened",f:r=>two(money(r.entry),et.short(r.t0))},{h:"Closed",f:r=>two(money(r.exit),et.short(r.t1))},{h:"Gain",f:r=>pill(r.pnl,gain(r.pnl))}],tr.slice(0,40),
    {none:"No closed trades yet.",wide:520,card:r=>[r.sym,gain(r.pnl),cls(r.pnl),who(r),`${et.short(r.t1)}, ${reason(r).toLowerCase()}`]});
  if(tr.length<3)return [block({title:"Closed trades",sub:tr.length?String(n):""},T)];
  const old=[...tr].reverse();
  return [block({w:7,title:"Closed trades",sub:tr.length>40||n>tr.length?`latest ${Math.min(40,tr.length)} of ${n}`:String(n)},T),
    el("div",{class:"col c5"},block({title:"Gain per closed trade",sub:"oldest first"},chart(h=>barChart(h,old.map(r=>({v:r.pnl,group:et.day(r.t1),title:`${r.sym}, ${who(r)}`,rows:[["Gain",susd(r.pnl),cls(r.pnl)],["Closed",et.short(r.t1)],["Why",reason(r)]]})),{height:230,fmt:v=>v?susd(v,Math.abs(v)<10&&v%1?1:0):"$0",label:"Gain per closed trade"}))),byMethod())];
}
function byMethod(){                                                     /* from the reports' own totals: the trade list holds only the latest ones */
  const all=st.b==="all",g=all?Object.fromEntries(BOTS.map(k=>[k,rep(k).stats||{}])):rep(st.b).by_method||{},L=Object.entries(g).filter(([,x])=>x.trades).map(([k,x])=>[all?BNAME[k]:mname(k),x.net_pnl,x.trades,x.wins]).sort((a,b)=>b[1]-a[1]),mx=Math.max(1e-9,...L.map(x=>Math.abs(x[1])));
  return block({title:all?"Closed gain per bot":"Closed gain per method"},el("div",{class:"facts num",style:"padding-top:10px"},...L.map(([l,v,n,w])=>el("div",{class:"rw"},el("span",{text:`${l}, ${w} of ${n} won`}),el("span",{class:"tk"},el("em"),el("i",{style:`left:${v>=0?50:50-Math.abs(v)/mx*50}%;width:${Math.abs(v)/mx*50}%;background:var(${v>=0?"--up":"--down"})`})),el("span",{class:tone(v),text:gain(v)})))));
}
/* what a bot is watching: today's stocks, the top of the ranking, or the coins */
function watchBlock(k){
  const B=rep(k),ago_=`checked ${ago(B.as_of)}`;
  if(k==="crypto")return coinBlock(B);
  if(k.endsWith("5min")){
    if(!(B.scanner||[]).length)return null;
    const note=r=>{const p=(B.positions||[]).find(x=>x.sym===r.sym);if(p)return `${p.side==="short"?"Short":"Holds"} ${many(p)}`;if(r.note==="no recent bar")return mktOpen()?"No new prices":"Waits for the open";if(r.action)return r.action.replace(/(^|; )(\w+): /g,(_,a,m)=>a+mname(m)+": ");if(r.signal)return "Signal";
      return String(r.note||"No signal").split(" · ").filter(x=>!/outside .* entry window/.test(x)).map(x=>x.replace(/^(\w+): /,(_,m)=>mname(m)+": ")).join(", ")||"Outside trading hours for its methods";};
    const news=B.scanner.some(r=>r.news!=null),tell=v=>v==null?"—":el("span",{class:v>.3?"up":v<-.3?"down":"mut",text:v>.3?"good":v<-.3?"bad":"neutral",title:`${v>0?"+":""}${v.toFixed(2)} on a scale from −1 to +1, compared with the other stocks`});
    return block({title:"What it is watching",sub:ago_,note:news?"News: the headlines of the last hours compared with the other stocks. No long trade when they are bad, no short trade when they are good.":""},table([{h:"Stock",l:1,f:r=>el("span",{class:"sym",text:r.sym})},{h:"Price",f:r=>money(r.price)},{h:"Today",f:r=>r.day_pct!=null?pct(r.day_pct):"—",c:r=>r.day_pct!=null?cls(r.day_pct):""},...(news?[{h:"News",f:r=>tell(r.news)}]:[]),{h:"What it sees",l:1,f:note}],B.scanner,{card:r=>[r.sym,r.day_pct!=null?pct(r.day_pct):"",r.day_pct!=null?cls(r.day_pct):"",note(r)+(Math.abs(r.news||0)>.3?`, news ${r.news>0?"good":"bad"}`:""),money(r.price)]}));
  }
  if(k!=="small"||!(B.universe||[]).length)return null;
  const by=Object.fromEntries(((DATA.small_caps||{}).rows||[]).map(r=>[r.sym,r])),pos=Object.fromEntries((B.positions||[]).map(p=>[p.sym,p])),L=B.universe.map((s,i)=>({sym:s,rank:i+1,...(by[s]||{}),q:stock(s,"small")||{}}));
  const out=new Set((B.trades||[]).filter(t=>/stop/.test(t.reason)&&Date.now()-Date.parse(t.t1)<6048e5).map(t=>t.sym)),note=r=>pos[r.sym]?`Holds ${many(pos[r.sym])}`:out.has(r.sym)?"Hit its stop, waits a week":"Waits for a free place";
  return block({title:"What it is watching",sub:`the top ${L.length} of the ranking, ${ago_}`},table([{h:"#",f:r=>el("span",{class:"mut",text:r.rank})},{h:"Company",l:1,f:r=>two(el("span",{class:"sym",text:r.sym}),r.name||"",1)},{h:"Score",f:r=>r.score==null?"—":el("b",{text:r.score.toFixed(0)})},{h:"Price",f:r=>money(r.price??r.q.price)},{h:"Today",f:r=>r.q.chg!=null?pct(r.q.chg):"—",c:r=>r.q.chg!=null?cls(r.q.chg):""},{h:"6 months",f:r=>pc1(r.mom6),c:r=>r.mom6!=null?cls(r.mom6):""},{h:"What it does",l:1,f:note}],L,
    {card:r=>[`${r.rank}. ${r.sym}`,r.q.chg!=null?pct(r.q.chg):"",r.q.chg!=null?cls(r.q.chg):"",note(r),money(r.price??r.q.price)]}));
}
/* something that is only followed, without orders: its numbers, and its line next to a yardstick */
const followed=(o,cells,lines,label,none)=>block({w:7,...o,note:`${o.note} No orders are sent.`},el("div",{class:"tiles",style:`--n:${cells.length}`},...cells.map(tile)),
  ...(lines?[chart(h=>lineChart(h,{lines,height:210,base:0,yFmt:v=>v?pct(v,Math.abs(v)<10&&v%1?1:0):"0%",label})),el("div",{class:"legend"},...lines.map(l=>el("span",{},key(l.color,1),l.name)))]:[empty(none)]));
const dayLab=(p,l)=>(l?utc.long:utc.day)(p.x), afterDays=n=>`after ${n} day${n===1?"":"s"}`;
/* a second ranking (tracked.py, livecheck.py): the same engine, start and costs */
function trackBlocks(){
  const C=DATA.compare||{},X=((C.bots||{}).small||{}).tracked;if(!X)return [];
  const n=X.days,end=a=>a[a.length-1]*100,a=end(X.line),b=end(X.now),name=s=>{const r=((DATA.small_caps||{}).rows||[]).find(r=>r.sym===s);return r?r.name||"":"";};
  const lines=n?[mkLine("No weak companies",dayPts(X.d,i=>X.line[i]*100),css("--s3"),{on:1,xl:dayLab}),mkLine("Live ranking",dayPts(X.d,i=>X.now[i]*100),css("--mut"),{dash:1,xl:dayLab})]:null;
  const verdict=n<20?"After so few days the difference is mostly chance.":Math.abs(a-b)>200*(X.gap_error||0)?"The difference is larger than chance explains.":"The difference is no larger than chance explains.",syms=L=>L.length?L.join(", "):"none";
  return [followed({title:"Tracked, not traded: no weak companies",sub:`since ${dayFull(C.start)}`,note:`Both lines use the prices and costs of the backtest and started with the bot's holdings, so only the ranking differs. ${n?verdict+" ":""}It is judged after ${dayFull(X.until)}.`},
      [["No weak companies",n?pct(a):"—",n?cls(a):"",n?afterDays(n):"starts next day"],["Live ranking",n?pct(b):"—",n?cls(b):"","same calculation"],["Difference",n?pct(a-b):"—",n?cls(a-b):"","of the money it may use"]],
      lines,"Gain without weak companies and with the live ranking","The first result comes in the evening after the next trading day."),
    block({w:5,title:"What it leaves out",sub:X.rated?`from the top 30 of ${dayFull(X.rated)}`:"",note:`Quality runs from 0 to 100 and compares what companies report to the SEC: profit, cash flow, sales growth, new shares sold and the reaction to the last report. The worst third of all candidates is left out.${n?` Now it would hold ${syms(X.only)} instead of ${syms(X.instead)}.`:""}`},
      table([{h:"#",f:r=>el("span",{class:"mut",text:r[1]})},{h:"Company",l:1,f:r=>two(el("span",{class:"sym",text:r[0]}),name(r[0]),1)},{h:"Quality",f:r=>r[2]==null?"—":r[2].toFixed(0)},{h:"Live bot",f:r=>r[3]?"Holds it":"—"}],X.out||[],
        {none:X.rated?"No company of the top 30 is in the worst third.":"The first rating comes this evening, after the market closes.",card:r=>[`${r[1]}. ${r[0]}`,`Quality ${r[2]==null?"—":r[2].toFixed(0)}`,"",name(r[0]),r[3]?"the live bot holds it":""]}))];
}
/* a rule for the Nasdaq fund (tracked_qqq.py): its result since the start, its trades, and what it saw in the last session */
const hour=s=>{const [h,m]=s.split(":");return `${h%12||12}:${m} ${h<12?"AM":"PM"}`;}, tint=v=>`color-mix(in srgb,var(${v}) 34%,var(--panel))`;
function ruleBlocks(){
  const X=DATA.qqq_rule;if(!X)return [];
  const n=X.days,D=X.last,C=X.cost,end=a=>a[a.length-1]*100,a=end(X.line),b=end(X.hold),col=s=>s>0?"--up":"--down",word=s=>s>0?"Long":"Short",cost=v=>(v/100).toFixed(3)+"%",T=X.recent.slice(0,phone()?6:12);
  const lines=n?[mkLine("QQQ rule",dayPts(X.d,i=>X.line[i]*100),css("--s1"),{on:1,xl:dayLab}),mkLine("Holding QQQ",dayPts(X.d,i=>X.hold[i]*100),css("--mut"),{dash:1,xl:dayLab})]:null;
  const verdict=X.worst<=X.drop?`It fell more than ${-X.drop*100}% below its highest point and is out.`:`${!n?"":n<20?"After so few days the result is mostly chance. ":Math.abs(X.t)<1.65?"So far the result is no larger than chance explains. ":`So far the ${X.t>0?"gain":"loss"} is larger than chance usually explains. `}It is judged after ${dayFull(X.until)}, or dropped when it stands ${-X.drop*100}% below its highest point.`;
  const at=t=>(D.held.find(([f,to])=>f<=t&&t<to)||[])[2],line=(name,k,color,o)=>mkLine(name,D.t.map((t,i)=>({k:t,y:D[k][i],side:at(t)})),color,{xl:(p,l)=>l?hour(p.k):hour(p.k).replace(":00",""),...o});
  const L=[line("QQQ","price",css("--s1"),{on:1,tag:1}),line("Average price of the day","average",css("--s4")),line("Usual range, top","top",css("--mut"),{dash:1}),line("Usual range, bottom","low",css("--mut"),{dash:1})];
  return [followed({title:"Tracked, not traded: the QQQ rule",sub:`since ${dayFull(X.start)}`,note:`QQQ is the Nasdaq fund. During the day the rule buys it or bets against it, always with all of its money, and keeps nothing overnight. ${verdict}`},
      [["QQQ rule",n?pct(a):"—",n?cls(a):"",n?`${n} day${n===1?"":"s"}, after costs`:`starts ${dayTxt(X.first)}`],["Holding QQQ",n?pct(b):"—",n?cls(b):"","same days"],["Trades",X.trades,"",X.trades?`${Math.round(X.won/X.trades*100)}% won`:"none yet"],["Worst fall",n?pct(X.worst*100,1):"—",X.worst<0?"down":"","from its highest point"]],
      lines,"Gain of the QQQ rule and of holding QQQ",`The first day that counts is ${dayFull(X.first)}. Its result comes that evening.`),
    block({w:5,title:"Its last trades",sub:T.length?`${T.length} of ${X.trades}`:"",note:`Every order is charged ${cost(C.assumed)}, as in the test.${C.n?` At the real prices five seconds after each decision, the ${C.n} orders so far would have cost ${cost(C.measured)} on average.`:""}`},
      table([{h:"Day",l:1,f:r=>dayTxt(r.day)},{h:"Trade",l:1,f:r=>two(word(r.side),`${hour(r.from)} to ${hour(r.to)}`,1)},{h:"In and out",f:r=>two(money(r.entry),money(r.exit))},{h:"Gain",f:r=>pct(r.gain*100),c:r=>cls(r.gain)}],T,
        {none:"No trade yet.",wide:380,card:r=>[`${word(r.side)}, ${dayTxt(r.day)}`,pct(r.gain*100),cls(r.gain),`${hour(r.from)} to ${hour(r.to)}`,`${money(r.entry)} to ${money(r.exit)}`]})),
    block({title:"What the QQQ rule saw",sub:`${dayFull(D.day)}${D.day<=X.start?", before the start":""}`,note:`Gray: how far QQQ usually is from its opening price at that time of day. The rule looks every half hour from 10:00 AM to 3:30 PM. Above the gray area and the day's average price it is long, which earns when QQQ rises. Below both it is short, which earns when QQQ falls. Otherwise it waits. Everything is closed at 3:55 PM.${D.held.length?"":" On this day it did nothing."}`},
      chart(h=>lineChart(h,{lines:L,between:[L[2],L[3]],zones:D.held.map(([from,to,s])=>({from,to,label:word(s),color:css(col(s))})),xAt:["10:00",...(phone()?[]:["11:00"]),"12:00",...(phone()?[]:["13:00"]),"14:00",...(phone()?[]:["15:00"]),"16:00"],height:phone()?230:290,yFmt:v=>"$"+(v%1?v.toFixed(1):v),tagFmt:money,label:"Price of QQQ, its usual range and the rule's trades in its last session",
        rows:(p,l)=>[...(l===L[0]?[["Rule",p.side?word(p.side):"waits"]]:[]),[l.name,money(p.y),"",l.color]]})),
      el("div",{class:"legend"},...L.slice(0,2).map(l=>el("span",{},key(l.color,1),l.name)),el("span",{},key(tint("--mut")),"Usual range"),...[1,-1].filter(s=>D.held.some(x=>x[2]===s)).map(s=>el("span",{},key(tint(col(s))),`The rule is ${word(s).toLowerCase()}`))))];
}
function coinBlock(X){
  const all=X.ranking||[],W=Object.entries(X.weights||{}).sort((a,b)=>b[1]-a[1]),rows=all.filter((r,i)=>i<12||/holding|buying|new high/.test(r.note)&&!/waiting/.test(r.note)),coin=r=>r.sym.split("/")[0],lab=k=>(X.labels||{})[k]||k;
  const cell=v=>v==null?"—":el("span",{class:"kc",style:`background:color-mix(in srgb,var(${v>=50?"--up":"--down"}) ${Math.round(Math.abs(v-50)*.7)}%,transparent)`,text:Math.round(v)});
  return block({title:"What it is watching",sub:all.length?`${rows.length} of ${all.length} coins, checked ${ago(X.as_of)}`:"the first check is running",note:!all.length?"":"Scores run from 0 to 100, compared with the other coins; higher is better. "+W.map(([k,w])=>`${lab(k)}: ${(X.kpis||{})[k]} (counts ${Math.round(w*100)}%)`).join(". ")+`. The weights come from how well each KPI ranked the next week's returns${learnt("crypto").to?`, learned again every month on ${memo("crypto")} up to ${dayFull(learnt("crypto").to)}`:""}.`},
    table([{h:"#",f:r=>el("span",{class:"mut",text:r.rank})},{h:"Coin",l:1,f:r=>two(el("span",{class:"sym",text:coin(r)}),r.note,1)},{h:"Score",f:r=>r.score==null?"—":el("b",{text:r.score.toFixed(0)})},{h:"Price",f:r=>money(r.price)},{h:"24 h",f:r=>r.day_pct!=null?pct(r.day_pct,1):"—",c:r=>r.day_pct!=null?cls(r.day_pct):""},{h:"To new high",f:r=>r.to_high==null?"—":r.to_high>=0?"reached":pct(-r.to_high,1)},...W.map(([k])=>({h:lab(k),f:r=>cell((r.parts||{})[k])}))],rows,
      {none:"The ranking appears after the bot's first check.",card:r=>[`${r.rank}. ${coin(r)}`,`Score ${r.score==null?"—":r.score.toFixed(0)}`,"",r.note,`${money(r.price)}${r.day_pct!=null?`, ${pct(r.day_pct,1)} in 24 h`:""}`]}));
}
function ordersBlock(ks){
  const L=ks.flatMap(k=>(rep(k).pending||[]).map(o=>({...o,bot:k})));if(!L.length)return null;
  const kind=o=>/^\w+x-/.test(o.tag||"")?/stop/.test(o.tag)?"Stop, waits for its price":"Sale":"Purchase";
  return more("orders",`Orders waiting at Alpaca: ${L.length}`,()=>block({},table([{h:"Order",l:1,f:o=>two(el("span",{class:"sym",text:o.sym}),BNAME[o.bot],1)},{h:"What",l:1,f:kind},{h:"Side",f:o=>o.side},{h:"Quantity",f:o=>String(o.qty)},{h:"Status",f:o=>o.status},{h:"Sent",f:o=>et.short(o.t)}],L,{card:o=>[o.sym,`${o.side} ${o.qty}`,"",kind(o),et.short(o.t)]})));
}
function logBlock(ks){
  const L=ks.flatMap(k=>(rep(k).actions||[]).map(a=>({...a,bot:k})));if(!L.length)return null;
  return block({title:"Log of the last check"},el("ul",{class:"list"},...L.slice(0,40).map(a=>el("li",{},ks.length>1&&key(`var(${BCOL[a.bot]})`),el("b",{class:a.kind==="entry"?"up":a.kind==="error"?"down":"",text:`${a.kind}: `}),a.msg))));
}
function tradeView(){
  const k=st.b,all=k==="all",ks=all?BOTS:[k],pos=ks.flatMap(held).sort((a,b)=>(b.upl||0)-(a.upl||0)),tr=ks.flatMap(closed).sort((a,b)=>String(b.t1).localeCompare(String(a.t1))),R=all?[]:rules(k),g=gauges(BOTS);
  return [botCards(),...ks.filter(x=>rep(x).error).map(x=>el("div",{class:"b err"},el("b",{class:"down",text:`${BNAME[x]}: the last check failed. `}),rep(x).error)),numbers(k),
    ...(all?[gainBlock(k),nextBlock(ks),daylines(),moneyBlock(),g.length?block({w:3,title:"Market filters"},...g):null,...positionBlocks(pos)]:                    // one bot: its charts on the left, its plan and rules on the right
      [el("div",{class:"col c8"},gainBlock(k),...(x=>x.length?[el("div",{class:"grid grow"},...x)]:[])(positionBlocks(pos))),el("div",{class:"col c4"},nextBlock(ks),R.length?block({title:"How it trades"},defs(R)):null)]),
    ...(k==="options"?optionBlocks():[]),openBlock(pos),all?null:watchBlock(k),...(k==="small"?trackBlocks():k==="trending_5min"?ruleBlocks():[]),...closedBlocks(tr,sum(ks,x=>stat(x).trades)),ordersBlock(ks),logBlock(ks)];
}
