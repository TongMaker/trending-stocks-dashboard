/* ================= Strategies page: every test in one shape, so every strategy has the same blocks ================= */
const isBench=k=>k==="spy"||k==="btc", ruleColor=(T,s)=>isBench(s.key)?css("--mut"):css("--s"+(T.strategies.indexOf(s)+1)), best=x=>x.improved||x.base;
const rname=s=>s.key==="spy"?"Holding SPY":s.key==="btc"?"Holding Bitcoin":s.name.split(" · ").pop().replace(" (improved)","").replace(/^./,c=>c.toUpperCase());
const METHOD_INFO={
  bbmr:"<b>Bollinger reversal.</b> Buys after a close below the lower Bollinger band (20 bars, 2 deviations) with RSI(14) under 30, shorts after a close above the upper band with RSI over 70, never against the daily trend. Closes when the price is back at the middle band; stop 1.5 ATR away.",
  gapgo:"<b>Gap and go.</b> When a stock opens at least 2% away from yesterday's close and its first 5-minute candle goes on in that direction on 1.5 times the usual opening volume, trades with the gap. Stop behind that candle, held until the end of the day.",
  st:"<b>Supertrend flip.</b> Buys when the Supertrend line (3 ATR) turns up with the price above VWAP, shorts when it turns down with the price below VWAP. Closes at the opposite turn; stop 3 ATR away.",
  ema:"<b>EMA 9/21 cross.</b> Buys when the 9-bar average crosses above the 21-bar average with the price above VWAP, shorts on the mirror image. Closes at the opposite cross; stop 1.5 ATR away.",
  core:"<b>SPY trend, month turn and year end.</b> Holds SPY while it closes above its 200-day average. Below that average it holds SPY only from the last trading day of a month to the 4th of the next, and in the last five sessions of the year.",
  v3:"<b>VWAP trend pullback.</b> SPY and the stock above VWAP, a dip to the 21-bar average or VWAP, then a strong close; stop under the dip.",
  orb:"<b>Opening-range breakout.</b> The first 30 minutes set the range; buys the first close above it between 10:00 and 12:00 on 1.2 times the usual volume; stop at the middle of the range, closes after 120 minutes at the latest.",
  mr:"<b>RSI(2) reversal.</b> In an uptrend buys when RSI(2) is under 10; closes when the price is back above its 5-bar average.",
  v2:"<b>First version.</b> Lower Bollinger band with RSI(5) under 25, stop 0.3% and target 0.2% away.",
  spy:"<b>Holding SPY.</b> The yardstick: bought once and held the whole time, same costs.",
  ldm:"<b>Late-day momentum.</b> When SPY and the stock rose in the first 30 minutes, buys at 3:30 PM and sells at the close (Gao, Han, Li and Zhou, 2018).",
  trend:"<b>Trend breakout.</b> Buys a close above the highest price of the last 20 days while above the 50-day average; sells on a 10-day low or a stop 2.5 ATR away. Holds for weeks.",
  pullback:"<b>Pullback in an uptrend.</b> Above the 200-day average, buys when RSI(2) is under 10; sells when the close is back above the 5-day average, after a few days, or at a stop 3 ATR away.",
  regime:"<b>SPY above its average.</b> Holds SPY while it closes above its moving average, otherwise cash.",
  rotation:"<b>Fund momentum.</b> Each week holds the strongest index, sector, Treasury and gold funds by 3-month return, only those that rose; otherwise cash.",
  picks:"<b>Swing list momentum.</b> Holds the top 10 of the Swing list in equal parts, changed weekly; sells a stock when it falls below rank 15.",
  tom:"<b>Turn of the month.</b> Buys SPY at the open of the month's last trading day and sells at the open of the 4th trading day of the next. About 12 trades a year."};
const SMALL_TXT=T=>({
  win:"“Trained every month” uses only what was known before each month",cols:["2019–2023","2024 until now"],
  note:`$${compact.format(T.capital)} per rule, each on its own. Cost: 0.3% on every buy and every sell; All newer companies and SPY pay nothing.`,
  after:"The data includes companies that were later taken off the market. Results swing a lot with single stocks: compare the line without the best one. No proven edge over SPY.",
  info:{trained:"<b>Trained every month.</b> The ranking learns again at every month's end from the last 3 years of data, then trades the next month. Buys the 10 best-ranked small companies, keeps each while it stays in the top 30, sells 15% below the buying price. Buys at half size while SPY is below its 200-day average.",
    fixed:"<b>Fixed weights.</b> The same rule, ranked with the weights set by hand in December 2026. Those were tuned on Nov 2023 – Jun 2025, so that stretch looks better than it should.",
    nobest:"<b>Live rule without its best stock.</b> The same rule, with its biggest finished winner since 2024 taken off the list.",
    cash:"<b>Cash in weak markets.</b> The live rule, but it buys nothing and sells everything while SPY is below its 200-day average.",
    nostop:"<b>No stop.</b> The live rule without the 15% stop.",all:"<b>All newer companies.</b> Every company on the list in equal amounts, as a yardstick.",
    spy:"<b>Holding SPY.</b> The yardstick."},
  items:["<b>Fills.</b> Ranked at the day's close, traded at the next day's opening price. Stops are checked against the day's low and filled at the stop, or at the open if the price gaps below it.",
    "<b>Costs.</b> 0.3% of the amount on every buy and every sell.",
    "<b>Which companies.</b> First listed within the last three years, at least $2 a share and $10M traded a day. Ranked again every day with data known that day; the bot trades from the same list.",
    "<b>Limits.</b> Some companies that failed early have no price data, which flatters every rule here except SPY.",
    "<b>Trading time.</b> The bot itself trades from 10:35 AM ET instead of at the open, because the gap between buying and selling prices is about 0.06% then, against 0.4% at 9:31.",
    "<b>The 5-minute bot.</b> Tested separately on 747 days (Jan 2024 – Dec 2026) with measured price gaps: none of 205 setups made money after costs, and neither did switching every week to the setups that had worked best lately. On Dec 28, 36 ways to trade them were compared: waiting for a better price, only stocks with a small price gap, fewer trades. None made money in both 2025 and 2026. It is paused.",
    "<b>Company numbers.</b> On Dec 28 seven numbers from the companies' SEC reports were tested. They do help to rank, but add almost nothing to calm prices and closeness to the high. Leaving out the weakest third did better in the test (+169% against +121%), which was only noticed afterwards. It is tracked without trading on the Trading tab.",
    "<b>Tested and rejected.</b> Buying at the close and selling at the next open: it gained about 0.2% per night before costs, but selling right at the open costs about 0.7%."]});
const CRYPTO_TXT=T=>({
  note:`$${compact.format(T.capital)} per rule, each on its own. Cost: 0.25% fee plus half of each coin's price gap on every buy and every sell.`,
  after:"Of 1,712 rules, this buying rule ranked 8th in the first period. The seven above it lost money in the later months, so those months helped to choose it and its later result looks better than it should. Two coins (GRT, UNI) made most of the later gain.",
  info:{trained:"<b>KPI weights trained every month.</b> Buys up to 3 coins that closed above their 20-day high, best KPI score first; sells after 7 days or below the 10-day low. Buys only while Bitcoin is above its 100-day average. The score learns again every month from the last 3 years of data.",
    fixed:"<b>Fixed weights.</b> The same rule, with the weights learned from 2021–2024 and never changed.",
    nofilter:"<b>Without the Bitcoin filter.</b> The live rule, but it buys in weak markets too.",
    volume:"<b>Most traded first.</b> The live rule, but it picks among new highs by trading volume instead of the KPI score.",
    rotate:"<b>Weekly rotation.</b> The 5 most traded coins above their 20-day average, changed once a week, only while Bitcoin is above its 50-day average.",
    btctrend:"<b>Bitcoin trend.</b> Holds Bitcoin while it is above its 100-day average, cash otherwise.",btc:"<b>Holding Bitcoin.</b> The yardstick, no costs."},
  items:["<b>Fills.</b> Decided on completed days (midnight UTC), traded at the next hour's opening price.",
    "<b>Fees.</b> Alpaca's 0.25% per order, plus half of the gap between buying and selling price, measured per coin when the test runs. A round trip costs 0.5% to 1.1%.",
    "<b>No fixed stop.</b> Stops at 15%, 25% and 35% all lowered the result in both periods. The worst single trade lost 40%.",
    "<b>Limits.</b> Coins that Alpaca removed from trading are partly missing, which flatters every rule here except Bitcoin.",
    "<b>Fast trading.</b> Tested first on 5- and 10-minute bars: none of 792 rules made money after fees."]});
/* the two intraday and daily tests run on the page's own engine */
const ENGINE_TXT=T=>{const C=T.costs||{},day=T.timeframe==="1Day";return {info:METHOD_INFO,
  note:`$${compact.format(T.capital)} per method, each on its own. Cost of a fill: ${(((C.slippage_bps||0)+(C.half_spread_bps||0))/100).toFixed(2)}% for slippage and half of the price gap, plus the SEC and FINRA fees on sales. Run ${ago(T.as_of)}.`,
  after:"Each rule was improved using only the tuning months, from a short list, and then run unchanged on the later months. Only the later months count as a fair test."+(day?" One year says little: from 1994 to 2026 the live rule made 8% to 12% a year after costs, against 8% to 14% for holding SPY, and its worst drop was −25%, against −55%.":""),
  items:[day?"<b>Fills.</b> Decided at each day's close, traded at the next day's open; stops are checked against the day's low and high and filled at the stop, or at a worse opening price.":"<b>Fills.</b> Decided on completed 5-minute bars, filled at the next bar's open; stops and targets are checked against each bar, stop first if both are touched.",
    `<b>Costs.</b> Market and stop orders pay ${C.slippage_bps} hundredths of a percent slippage and ${C.half_spread_bps} for the price gap; target orders pay no slippage. Sales pay the SEC fee ($${C.sec_fee_per_million} per $1M) and the FINRA fee ($${C.taf_per_share} per share, at most $${C.taf_max}).`,
    day?"<b>Risk.</b> 1% of the money at risk per trade, at most 20% per position and 8 positions. The SPY rules hold one fund at full size.":"<b>Risk.</b> 0.5% of the money at risk per trade, at most 20% per position and 4 positions, a stop for the day at −2%. Everything is closed by 3:50 PM ET.",
    `<b>Which stocks.</b> A fixed list (${T.universe.join(", ")}), so the test does not lean towards stocks that already moved.`,day?"<b>Limits.</b> Every order is filled in full at the official opening price.":"<b>Limits.</b> Volume comes from one exchange (IEX), a few percent of the market; price gaps vary by stock and hour; every order is filled in full."]};};
const monthsOf=c=>{const L=new Map();c.d.forEach((d,i)=>L.set(d.slice(0,7),c.e[i]));let p=c.e[0];return [...L].map(([m,e])=>{const r=e/p-1;p=e;return {m,r};});};
const oparts=k=>k.split("+")[0].split("_").slice(1).map(x=>x==="atm"?"Strike at today's price.":/d$/.test(x)?`Strike with about a ${parseInt(x)}% chance of being reached.`:/m$/.test(x)?"Closed early at half of the profit.":k.startsWith("pput")&&x==="5"?"Strike 5% below today's price.":"").filter(Boolean).join(" ");
/* the options test, brought into the same shape: chosen on model prices, checked on real ones */
function optionsTest(){
  const B=tests("options"),C=(B||{}).curves||{};if(!B||!B.rows||!C.spy||!B.real_span)return null;
  const lv=new Set(B.live||[]),L=B.rows.filter(r=>r.real&&C[r.method]).sort((a,b)=>lv.has(b.method)-lv.has(a.method)||(a.robust_rank||999)-(b.robust_rank||999)).slice(0,6),one=(key,name,is,real,on)=>({key,name,live:on,metrics:real,curve:C[key],monthly:monthsOf(C[key]),split:{is:{base:is},oos:{base:real}}});
  const strategies=[...L.map(r=>one(r.method,oname(r.method)+" · "+oname(r.method),r.is,r.real,lv.has(r.method))),one("spy","Holding SPY",B.spy.is,B.spy_real,false)];
  return {strategies,capital:C.spy.e[0],split:{is:[B.window[0],B.split.is[1]],oos:B.real_span},window:{start:B.real_span[0],end:B.real_span[1]},texts:{cols:["2018–2023, model","Since Feb 2024, real"],win:"chosen on model prices, checked on real option prices",
    after:"The years 2018–2023 use option prices from a model; the years since 2024 use real ones. A longer check with model prices (2009–2026) made almost nothing.",note:"Each strategy with its own position size and all costs.",
    info:{...Object.fromEntries(L.map(r=>[r.method,`<b>${oname(r.method)}.</b> ${oparts(r.method)} ${OFAM[famOf(r.method)].wins} ${OFAM[famOf(r.method)].loses}`])),spy:METHOD_INFO.spy},
    items:["<b>Prices.</b> Since February 2024 every trade uses real SPY option prices from Alpaca, and picks its strikes by the market's own delta, as the live bot does; earlier years use a model fitted to today's prices.","<b>Costs.</b> Half of the gap between buying and selling price on every leg, plus the exchange fees per contract.","<b>Limits.</b> Early assignment is not modelled, and no interest is credited on idle cash."]}};
}
function report(k){
  if(k==="options")return optionsTest();const T=tests(k);if(!T||!T.strategies)return null;
  return {...T,universe:T.universe||[],texts:k==="small"?SMALL_TXT(T):k==="crypto"?CRYPTO_TXT(T):ENGINE_TXT({...T,universe:T.universe||[]})};
}
const neg=(v,d=2)=>(v<0?"−":"")+Math.abs(v).toFixed(d);
const chosen=(T,k)=>T.strategies.find(s=>s.key===st.line[k])||T.strategies.find(s=>s.live)||T.strategies[0], bench=T=>T.strategies.find(s=>isBench(s.key));

/* ---------- blocks */
function scoreTiles(T,k){
  const S=T.strategies.filter(s=>s.split&&s.split.oos),L=S.filter(s=>s.live),B=bench(T);if(!L.length||!B)return null;
  const o=L.map(s=>best(s.split.oos)),n=L.length,avg=f=>{const v=o.map(f).filter(x=>x!=null);return v.length?sum(v,x=>x)/v.length:null;},r=avg(m=>m.total_return)*100,b=best(B.split.oos),sh=avg(m=>m.sharpe),wr=avg(m=>m.win_rate??(m===o[0]?L[0].metrics.win_rate:null));
  return tiles([[n>1?`${n} methods, average`:"Live rule, later months",pct(r,1),cls(r),`${monYear(T.split.oos[0])} to ${monYear(T.split.oos[1])}, after costs`],[rname(B),pc1(b.total_return),cls(b.total_return),"same months"],["Worst drop",pc1(Math.min(...o.map(m=>m.max_drawdown??0))),"down",`${rname(B)}: ${pc1(b.max_drawdown)}`],
    ["Won",wr==null?"—":Math.round(wr*100)+"%","","of its trades"],["Sharpe ratio",sh==null?"—":neg(sh),"",`${rname(B)}: ${b.sharpe==null?"—":neg(b.sharpe)}`],["Trades",sum(o,m=>m.trades).toLocaleString("en-US"),"","in the later months"]],1);
}
function equityBlock(T,k){
  const on=st.line[k],oos=(T.split||{}).oos,lines=T.strategies.map(s=>{const pts=dayPts(s.curve.d,i=>(s.curve.e[i]/T.capital-1)*100),hot=isBench(s.key)||(on?s.key===on:s.live);return mkLine(rname(s),pts,ruleColor(T,s),{dash:isBench(s.key),on:hot&&!isBench(s.key),dim:!hot});});
  return block({w:8,title:"Growth in the test",sub:T.texts.win||`${dayFull(T.window.start)} to ${dayFull(T.window.end)}`,note:T.texts.note},lines.some(l=>l.pts.length>1)?chart(h=>lineChart(h,{lines,height:phone()?260:350,base:0,marker:oos?{k:oos[0],label:"Later months"}:null,label:"Growth of every rule in the test"})):empty("Not enough test data."));
}
function ruleList(T,k){
  const sel=chosen(T,k),t=s=>s.metrics.total_return;
  return block({w:4,title:"Rules compared",sub:"whole test, click one"},el("ul",{class:"pick num"},...T.strategies.map(s=>el("li",{role:"button",tabindex:"0","aria-pressed":String(s===sel),"data-f":"rule"+s.key,onclick:()=>{st.line[k]=s.key;update();},onkeydown:e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();e.currentTarget.click();}}},
      key(ruleColor(T,s),1),el("span",{},el("b",{text:rname(s)}),s.live&&live(k)),el("b",{class:cls(t(s)),text:pct(t(s)*100,1)})))),
    el("div",{class:"about"},trusted("span",(T.texts.info||{})[sel.key]||""),sel.variant?` Changed in the improved version: ${sel.variant}.`:""));
}
const fallsOf=c=>{let top=-Infinity;return c.e.map(e=>{top=Math.max(top,e);return (e/top-1)*100;});};
function dropBlock(T,k){
  const s=chosen(T,k),B=bench(T),f=x=>{const y=fallsOf(x.curve);return mkLine(rname(x),dayPts(x.curve.d,i=>y[i]),isBench(x.key)?css("--mut"):css("--down"),{dash:isBench(x.key)});},L=[f(s),...(B&&B!==s?[f(B)]:[])];
  return block({w:6,title:"How far below its peak",sub:rname(s)},chart(h=>lineChart(h,{lines:L,height:Math.max(200,Object.keys(yearsOf(s)).length*34+90),base:L.length>1?0:null,label:"Loss since the highest point"})),el("div",{class:"legend"},...[s,...(L.length>1?[B]:[])].map((x,i)=>el("span",{},key(L[i].color,1),`${rname(x)}, worst ${pc1(x.metrics.max_drawdown)}`))));
}
/* one row per year of the chosen rule; the last column is the same year of its yardstick */
const yearsOf=s=>{const Y={};(s.monthly||[]).forEach(m=>{const y=m.m.slice(0,4);(Y[y]=Y[y]||{})[m.m.slice(5)]=m.r;});return Y;}, compound=o=>Object.values(o||{}).reduce((a,v)=>a*(1+(v||0)),1)-1;
function monthBlock(T,k){
  const s=chosen(T,k),B=bench(T),Y=yearsOf(s),V=B&&B!==s?yearsOf(B):null,M=[...Array(12)].map((_,i)=>String(i+1).padStart(2,"0")),mx=Math.min(.25,Math.max(1e-9,...(s.monthly||[]).map(m=>Math.abs(m.r)))),txt=v=>(v>=0?"+":"−")+Math.abs(v*100).toFixed(Math.abs(v)<.0995?1:0),tot=v=>el("td",{class:cls(v),text:pct(v*100,0)});
  return block({w:6,title:"Return per month",sub:`${rname(s)}, in %`},el("div",{class:"tscroll"},el("table",{class:"heat num"},el("thead",{},el("tr",{},el("th"),...M.map(m=>el("th",{text:tf({month:"short"},"UTC")(`2024-${m}-15T12:00:00Z`)})),el("th",{text:"Year"}),V&&el("th",{text:B.key==="btc"?"BTC":"SPY"}))),
    el("tbody",{},...Object.keys(Y).sort().map(y=>el("tr",{},el("td",{class:"l mut",text:y}),...M.map(m=>{const v=Y[y][m];return el("td",v==null?{}:{style:shade(v,mx),title:`${y}-${m}: ${pct(v*100)}`,text:v===0?"0":txt(v)});}),tot(compound(Y[y])),V&&tot(compound(V[y]))))))),monthFacts((s.monthly||[]).filter(m=>m.r)));
}
function monthFacts(R){
  if(!R.length)return null;
  const top=R.reduce((a,b)=>b.r>a.r?b:a),low=R.reduce((a,b)=>b.r<a.r?b:a),avg=sum(R,m=>m.r)/R.length,when=m=>monYear(m.m+"-15");
  return el("div",{class:"tiles foot",style:"--n:4"},...[["Months up",`${R.filter(m=>m.r>0).length} of ${R.length}`,"","with trades"],["Average month",pc1(avg),cls(avg),"after costs"],["Best month",pc1(top.r),cls(top.r),when(top)],["Weakest month",pc1(low.r),cls(low.r),when(low)]].map(tile));
}
function heldUp(T,k,w){
  const c=T.texts.cols||["Tuning months","Later months"],sp=T.split,B=bench(T),lead=best(B.split.oos).total_return,cell=(v,b)=>v==null?"—":el("span",{class:cls(v),style:b?"font-weight:700":null,text:pc1(v)}),a=s=>best(s.split.is),o=s=>best(s.split.oos),win=s=>s!==B&&o(s).total_return>lead;
  return block({w,title:"Did it hold up in months it was not tuned on?",sub:T.texts.cols?"":`tuned on ${monYear(sp.is[0])} to ${monYear(sp.is[1])}`,note:`Bold: did better than ${rname(B)} in the later months. ${T.texts.after}`},
    table([{h:"Rule",l:1,f:s=>el("span",{},key(ruleColor(T,s),1)," ",rname(s),s.live&&live(k))},{h:c[0],f:s=>cell(a(s).total_return)},{h:"Worst drop",w:1,f:s=>cell(a(s).max_drawdown)},{h:c[1],f:s=>cell(o(s).total_return,win(s))},{h:"Worst drop",w:1,f:s=>cell(o(s).max_drawdown)},{h:"Trades",w:1,f:s=>o(s).trades?o(s).trades.toLocaleString("en-US"):"—"}],T.strategies.filter(s=>s.split)));
}
/* live results next to the test on the same days (livecheck.py) */
function liveBlock(k){
  const C=DATA.compare||{},b=(C.bots||{})[k];if(!b)return null;
  const c=b.cost||{},bp=v=>v&&Math.abs(v)<1?"<0.01%":(v/100).toFixed(2)+"%",n=b.days,run=b.live!=null,R=b.normal,L=b.line||{d:[]},out=run&&n&&R&&(b.live<R[0]||b.live>R[1]),gap=run?b.live-b.test:0,d=R&&Math.max(-R[0],R[1])<.1?1:0;
  const cells=[...(run?[["Live",n?pct(b.live*100):"—",n?cls(b.live):"",n?`after ${n} day${n===1?"":"s"}`:"starts next day"],["Test",n?pct(b.test*100):"—",n?cls(b.test):"","same days"],["Normal range",R?`${pct(R[0]*100,d).slice(0,-1)} to ${pct(R[1]*100,d)}`:"—","","for this many days"]]:[]),
    ["Cost per order",c.measured!=null?bp(c.measured):"—","",(c.assumed!=null?`test: ${bp(c.assumed)}`:"")+(c.n?`, ${c.n} fills`:"")]];
  const say=(!run?"This bot is paused, so only the cost of its past trades is shown. ":out?"Live is outside the range the test allows for. ":n>=20?Math.abs(gap)>2*(b.gap_error||0)?"The gap between live and test is larger than chance explains. ":"The gap between live and test is no larger than chance explains. ":n?"After so few days the difference is mostly chance. ":"")
    +(run?"In % of the money this bot may use. ":"")+`The cost is measured against the middle of buying and selling price${c.enough?"":" and needs at least 20 fills to mean much"}. Real money would pay more: paper orders do not move the market. `;
  const lines=run&&L.d.length>1?[mkLine("Live",dayPts(L.d,i=>L.live[i]*100),css("--acc"),{on:1,xl:(p,l)=>(l?utc.long:utc.day)(p.x)}),mkLine("Test",dayPts(L.d,i=>L.test[i]*100),css("--mut"),{dash:1,xl:(p,l)=>(l?utc.long:utc.day)(p.x)})]:null;
  return block({w:5,title:"Live against the test, same days",sub:run?`since ${dayFull(C.start)}`:"paused"},el("div",{class:"tiles",style:`--n:${cells.length}`},...cells.map(tile)),
    lines?[chart(h=>lineChart(h,{lines,height:190,base:0,yFmt:v=>v?pct(v,Math.abs(v)<10&&v%1?1:0):"0%",label:"Live gain and test gain"})),el("div",{class:"legend"},...lines.map(l=>el("span",{},key(l.color,1),l.name)))]:run?empty(`The first result comes after the next trading day. Both lines start at the close of ${dayFull(C.start)} with the same holdings.`):null,
    el("p",{class:"note"},say,el("a",{href:"https://github.com/TongMaker/trending-stocks-dashboard/tree/main/data/live",target:"_blank",rel:"noopener",text:"Every order, fill and ranking"})));
}
function fullNumbers(T){
  const S=T.strategies,X=[["Return after costs",m=>m.total_return,pc1,1],["Return with the first rules",(m,s)=>s.base&&s.split.is.improved?s.base.total_return:null,pc1],["Return before costs",m=>m.gross_return,pc1],["All costs",m=>m.cost_total,v=>usd(v)],["Worst drop",m=>m.max_drawdown,pc1,1],["Sharpe ratio",m=>m.sharpe,v=>neg(v),1],
    ["Trades",m=>m.trades,v=>v.toLocaleString("en-US")],["Won",m=>m.win_rate,v=>Math.round(v*100)+"%"],["Won per dollar lost",m=>m.profit_factor,v=>usd(v,2),1],["Average trade",m=>m.avg_trade,v=>susd(v,0),1]].map(([l,f,fmt,max])=>{const v=S.map(s=>f(s.metrics,s)??null),ok=v.filter((x,i)=>x!=null&&!isBench(S[i].key)),top=max&&ok.length>1?Math.max(...ok):null;return {l,v,fmt,top};}).filter(r=>r.v.some(x=>x!=null));
  const mx=Math.max(1,...S.map(s=>s.metrics.cost_total||0));
  return [block({title:"All numbers",sub:"bold is best"},table([{h:"",l:1,f:r=>r.l},...S.map((s,i)=>({h:rname(s),f:r=>r.v[i]==null?"—":el("span",{style:r.v[i]===r.top&&!isBench(s.key)?"font-weight:700":null,text:r.fmt(r.v[i])})}))],X)),
    block({w:6,title:"What the costs took",sub:"in the whole test"},el("div",{class:"facts num",style:"padding-top:10px"},...S.map(s=>{const m=s.metrics;return el("div",{class:"rw",title:`${rname(s)}: ${pc1(m.gross_return)} before costs, ${pc1(m.total_return)} after`},el("span",{text:rname(s)}),el("span",{class:"tk"},el("i",{style:`left:0;width:${Math.max(.5,(m.cost_total||0)/mx*100)}%;background:${ruleColor(T,s)}`})),el("span",{text:`${usd(m.cost_total)}, ${pc1(m.gross_return)} → ${pc1(m.total_return)}`}));}))),
    block({w:6,title:"How the test works"},el("ul",{class:"list"},...(T.texts.items||[]).map(h=>trusted("li",h))))];
}
function stratView(){
  const k=st.r,T=report(k),tools=el("div",{class:"tools"},seg(TESTED.map(x=>[x,BNAME[x]]),k,x=>{st.r=x;},0,"Which strategy")),end=el("p",{class:"legal",style:"grid-column:1/-1;margin-top:2px",text:"Tests use simplified fills and limited data. They do not predict future results."});
  if(!T)return [tools,block({title:BNAME[k]},empty("The test runs once a day. It has not reported yet.")),...(k==="options"?explorer():[]),end];
  const L=liveBlock(k);
  return [tools,scoreTiles(T,k),equityBlock(T,k),ruleList(T,k),dropBlock(T,k),monthBlock(T,k),heldUp(T,k,L?7:12),L,...(k==="options"?explorer():[]),more("full","All numbers, costs and how the test works",()=>fullNumbers(T)),end];
}
