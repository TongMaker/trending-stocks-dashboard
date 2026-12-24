/* ================= Options: how a trade works, in pictures ================= */
const OFAM={
  csp:{name:"Cash-secured put",does:k=>`Sell a put at $${k[0]}: you are paid now for promising to buy SPY at $${k[0]} until expiry. The cash to buy it is set aside.`,
       wins:"SPY stays flat or rises: you keep the whole premium.",loses:"SPY falls well below the strike: you lose $100 per contract for every $1 below it, minus the premium.",risk:"Large but known: like owning SPY from the strike down."},
  cc:{name:"Covered call",does:k=>`Own 100 SPY shares and sell a call at $${k[0]}: you are paid now and give up gains above $${k[0]}.`,
      wins:"SPY flat or up a little: you keep the premium plus the share gain up to the strike.",loses:"SPY falls: the shares lose, cushioned by the premium. Big rallies are capped.",risk:"Same as owning SPY, minus the premium."},
  bps:{name:"Bull put spread",does:k=>`Sell a put at $${k[0]} and buy a cheaper put at $${k[1]} below it as insurance.`,
       wins:"SPY stays above the short strike: you keep the credit.",loses:"SPY ends below the long strike: you lose the strike gap minus the credit, no more.",risk:"Defined: the worst case is known in advance."},
  bcs:{name:"Bear call spread",does:k=>`Sell a call at $${k[0]} and buy a higher call at $${k[1]} as insurance.`,
       wins:"SPY stays below the short strike: you keep the credit.",loses:"SPY rallies above the long strike: you lose the strike gap minus the credit.",risk:"Defined."},
  ic:{name:"Iron condor",does:k=>`Sell a put at $${k[0]} (insured at $${k[1]}) and a call at $${k[2]} (insured at $${k[3]}): a bet that SPY stays in a range.`,
      wins:"SPY ends between the two short strikes: you keep both credits.",loses:"A big move either way past a long strike: you lose that side's gap minus the credit.",risk:"Defined on both sides."},
  strangle:{name:"Short strangle",does:k=>`Sell a put at $${k[0]} and a call at $${k[1]}, with no insurance.`,
            wins:"SPY stays between the strikes.",loses:"A big move either way: losses keep growing.",risk:"Undefined: needs margin."},
  straddle:{name:"Long straddle",does:k=>`Buy a put and a call at $${k[0]}: a bet on a big move in either direction.`,
            wins:"SPY moves a lot either way before expiry.",loses:"SPY stays still: both options lose value every day.",risk:"Limited to the premium paid."},
  pput:{name:"Protective put",does:k=>`Own 100 SPY shares and buy a put at $${k[0]} as insurance.`,
        wins:"SPY rallies: you keep the upside, minus the insurance cost.",loses:"A small steady cost; a crash is cushioned below the strike.",risk:"Limited below the strike."}};
const famOf=k=>String(k).split("+")[0].split("_")[0], fltOf=k=>k.includes("+")?k.split("+")[1]:"", OFLT={"":"No filter",trend:"Trend filter",vix:"VIX filter",both:"Trend + VIX filter"}, OSHORT={trend:"trend filter",vix:"VIX filter",both:"trend + VIX"};
const FWHEN={trend:"while SPY is above its 200-day average",vix:"while the VIX is at or above its 1-year median",both:"in an uptrend with an elevated VIX"};
const daysOf=k=>(k.split("+")[0].match(/_(\d+)m?$/)||[])[1], ostruct=k=>(OFAM[famOf(k)]||{name:k}).name+(daysOf(k)?`, ${daysOf(k)} days`:""), oname=k=>ostruct(k)+(fltOf(k)?", "+OSHORT[fltOf(k)]:"");       // the days to expiry tell the versions of a structure apart

function ncdf(x){const t=1/(1+0.2316419*Math.abs(x)),d=0.3989423*Math.exp(-x*x/2),p=d*t*(0.3193815+t*(-0.3565638+t*(1.781478+t*(-1.821256+t*1.330274))));return x>0?1-p:p;}
function bsPx(kind,S,K,T,v){if(T<=0)return kind==="call"?Math.max(0,S-K):Math.max(0,K-S);const r=0.04,q=0.013,sq=v*Math.sqrt(T),d1=(Math.log(S/K)+(r-q+v*v/2)*T)/sq,d2=d1-sq;
  return kind==="call"?S*Math.exp(-q*T)*ncdf(d1)-K*Math.exp(-r*T)*ncdf(d2):K*Math.exp(-r*T)*ncdf(-d2)-S*Math.exp(-q*T)*ncdf(-d1);}
/* a trade T: {legs [{kind, side +1 bought / -1 sold, k, iv}], open (net paid per share, credit < 0), qty, days, shares (owns 100 SPY), s0} */
const worth=(T,S,days)=>T.legs.reduce((v,l)=>v+l.side*bsPx(l.kind,S,l.k,days/365,l.iv||.18),0)-T.open+(T.shares?S-T.s0:0);
const example=(ex,spot)=>{const f=spot/100;return {legs:ex.legs.map(l=>({kind:l.kind,side:l.side,k:Math.round(l.k*f),iv:.18})),open:ex.net*f,qty:1,days:ex.dte,shares:ex.shares,s0:spot,dte:ex.dte,manage:ex.manage};};
const fromPosition=p=>({legs:p.legs.map(l=>({kind:l.kind,side:l.side==="sell"?-1:1,k:l.k,iv:l.iv||.18})),open:p.side==="short"?-p.entry:p.entry,qty:p.qty,days:Math.max(0,p.dte),s0:p.entry,dte:p.dte});

function legDiagram(host,T,spot){
  const H=116,[svg,W]=svgIn(host,H,"The options on the SPY price axis"),ks=T.legs.map(l=>l.k),lo=Math.min(spot,...ks)*.97,hi=Math.max(spot,...ks)*1.03,m=16,X=v=>m+(v-lo)/(hi-lo)*(W-2*m),ay=62,tx=(x,y,s,c,a)=>svg.append(sv("text",{x,y,"text-anchor":a||"middle",class:c?"o":"",style:c?`fill:${c}`:null},s));
  svg.append(sv("line",{x1:m,x2:W-m,y1:ay,y2:ay,stroke:css("--faint"),"stroke-width":1.5}));[0,.5,1].forEach(f=>tx(m+f*(W-2*m),ay+48,"$"+(lo+(hi-lo)*f).toFixed(0),null,f===0?"start":f===1?"end":"middle"));
  if(T.shares){svg.append(sv("rect",{x:m,y:ay-6,width:W-2*m,height:4,fill:css("--s3"),opacity:.6}));tx(m+4,ay-10,"own 100 SPY shares",css("--s3"),"start");}
  svg.append(sv("polygon",{points:`${X(spot)-6},${ay+14} ${X(spot)+6},${ay+14} ${X(spot)},${ay+4}`,fill:css("--txt")}));tx(X(spot),ay+30,`SPY now $${spot.toFixed(0)}`,css("--txt"));
  const used_=[];[...T.legs].sort((a,b)=>a.k-b.k).forEach(l=>{const x=X(l.k),c=css(l.side<0?"--s2":"--s1");let r=0;while((used_[r]||[]).some(p=>Math.abs(p-x)<124))r++;(used_[r]=used_[r]||[]).push(x);const y=ay-24-r*18;
    svg.append(sv("line",{x1:x,x2:x,y1:y+4,y2:ay,stroke:c,"stroke-width":2}),sv("circle",{cx:x,cy:ay,r:5,fill:c}));tx(Math.max(58,Math.min(W-58,x)),y,`${l.side<0?"SELL":"BUY"} ${l.kind.toUpperCase()} $${l.k}`,c);});
}
function payoffChart(host,T,spot,height=260){
  const [svg,W]=svgIn(host,height,"Profit or loss of the trade at expiry"),m={l:58,r:12,t:14,b:26},pw=W-m.l-m.r,ph=height-m.t-m.b,N=160,lo=spot*.88,hi=spot*1.12,mult=100*T.qty,xs=[...Array(N+1)].map((_,i)=>lo+(hi-lo)*i/N),ye=xs.map(S=>worth(T,S,0)*mult),yt=T.days>0?xs.map(S=>worth(T,S,T.days)*mult):null;
  let y0=Math.min(...ye,...(yt||[])),y1=Math.max(...ye,...(yt||[]));const pad=(y1-y0)*.12||1;y0-=pad;y1+=pad;const X=S=>m.l+(S-lo)/(hi-lo)*pw,Y=v=>m.t+(y1-v)/(y1-y0)*ph,add=(...x)=>svg.append(...x);
  niceTicks(y0,y1,4).forEach(t=>add(sv("line",{class:t?"gridl":"zero",x1:m.l,x2:W-m.r,y1:Y(t),y2:Y(t)}),sv("text",{x:m.l-8,y:Y(t)+4,"text-anchor":"end"},usd(t))));
  for(const [up,c]of[[1,"--up"],[0,"--down"]])add(sv("path",{d:`M${X(lo)},${Y(0)}`+xs.map((S,i)=>`L${X(S)},${Y(up?Math.max(0,ye[i]):Math.min(0,ye[i]))}`).join("")+`L${X(hi)},${Y(0)}Z`,fill:css(c),opacity:.18}));
  const path=ys=>"M"+xs.map((S,i)=>`${X(S).toFixed(1)},${Y(ys[i]).toFixed(1)}`).join("L");
  if(yt)add(sv("path",{d:path(yt),fill:"none",stroke:css("--s1"),"stroke-width":1.6,"stroke-dasharray":"5 4"}));add(sv("path",{d:path(ye),fill:"none",stroke:css("--txt"),"stroke-width":2.2}));
  const labels=[],mark=(S,c,s,y,dash)=>{if(S<lo||S>hi)return;const end=X(S)>W-150;add(sv("line",{x1:X(S),x2:X(S),y1:m.t,y2:height-m.b,stroke:c,"stroke-dasharray":dash||null,"stroke-width":1.2}));labels.push(sv("text",{x:X(S)+(end?-5:5),y,class:"o",style:`fill:${c}`,"text-anchor":end?"end":"start"},s));};
  [...new Set(T.legs.map(l=>l.k))].forEach((k,i)=>mark(k,css("--mut"),`strike $${k}`,height-m.b-8-16*i,"3 3"));
  let b=0;for(let i=1;i<=N;i++)if((ye[i-1]<0)!==(ye[i]<0)){const S=xs[i-1]+(xs[i]-xs[i-1])*(0-ye[i-1])/(ye[i]-ye[i-1]);mark(S,css("--s4"),`break-even $${S.toFixed(2)}`,height-m.b-8-16*(new Set(T.legs.map(l=>l.k)).size+b++),"2 2");}
  mark(spot,css("--acc"),`SPY now $${spot.toFixed(2)}`,m.t+10);add(...labels);
  [0,.25,.5,.75,1].forEach(f=>add(sv("text",{x:X(lo+(hi-lo)*f),y:height-7,"text-anchor":f===0?"start":f===1?"end":"middle"},"$"+(lo+(hi-lo)*f).toFixed(0))));
  const line=sv("line",{class:"xh",y1:m.t,y2:height-m.b,opacity:0}),hit=sv("rect",{x:m.l,y:0,width:pw,height:height,fill:"transparent"}),tip=tipOf(host);add(line,hit);
  hover(hit,ev=>{const [sx,hx]=atX(svg,ev,W),i=Math.max(0,Math.min(N,Math.round((sx-m.l)/pw*N)));line.setAttribute("x1",X(xs[i]));line.setAttribute("x2",X(xs[i]));line.setAttribute("opacity",1);
    tip.show(`SPY at $${xs[i].toFixed(0)}`,[["At expiry",susd(ye[i],0),cls(ye[i])],yt&&["Today",susd(yt[i],0),cls(yt[i])]],hx);},()=>{line.setAttribute("opacity",0);tip.hide();});
}
function miniPayoff(ex){
  const W=92,H=28,N=48,T={legs:ex.legs.map(l=>({...l,iv:.18})),open:ex.net,shares:ex.shares,s0:100},ys=[...Array(N+1)].map((_,i)=>worth(T,80+40*i/N,0)),a=Math.max(...ys.map(Math.abs))||1,X=i=>2+i/N*(W-4),Y=v=>H/2-v/a*(H/2-3),svg=sv("svg",{viewBox:`0 0 ${W} ${H}`,width:W,height:H,role:"img","aria-label":"Shape of the result"});
  svg.append(sv("line",{class:"gridl",x1:0,x2:W,y1:H/2,y2:H/2}));for(const up of[1,0])svg.append(sv("path",{d:`M${X(0)},${H/2}`+ys.map((v,i)=>`L${X(i)},${Y(up?Math.max(0,v):Math.min(0,v))}`).join("")+`L${X(N)},${H/2}Z`,fill:css(up?"--up":"--down"),opacity:.3}));
  svg.append(sv("path",{d:"M"+ys.map((v,i)=>`${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join("L"),fill:"none",stroke:css("--txt"),"stroke-width":1.4}));return svg;
}
/* what you do, what you are paid, what can go wrong */
function steps(k,T){
  const F=OFAM[famOf(k)]||{does:()=>"",wins:"",loses:"",risk:""},cr=-T.open*100*T.qty,flt=fltOf(k),card=(b,p,c)=>el("div",{class:"st "+(c||"")},el("b",{class:{ok:"up",bad:"down"}[c]||"",text:b}),el("p",{text:p}));
  return el("div",{class:"steps"},card("What you do",F.does(T.legs.map(l=>l.k))),
    card(cr>=0?`Collect ${usd(cr)} now`:`Pay ${usd(-cr)} now`,`${T.qty} contract${T.qty>1?"s":""} of 100 shares, ${T.dte} days to expiry. ${T.manage?"Closed early at half of the credit, at 21 days left, or at a loss of twice the credit.":"Held to expiry; bought back on expiry day if it is still worth more than 5 cents."}`),
    card("Risk",F.risk+(flt?` Opens only ${FWHEN[flt]}.`:"")),el("div",{class:"out"},card("Wins when",F.wins,"ok"),card("Loses when",F.loses,"bad")));
}
const tradePictures=(k,T,spot,title,sub)=>[block({w:7,title,sub},chart(h=>legDiagram(h,T,spot)),steps(k,T)),
  block({w:5,title:"Profit or loss at expiry",sub:`${T.qty} contract${T.qty>1?"s":""}`,note:"Solid: the result at expiry. Dashed: its value today, from a model. Point at the chart to read any price."},chart(h=>payoffChart(h,T,spot,phone()?250:300)))];
/* Trading page: the open option trades explained, or the next one as an example */
function optionBlocks(){
  const B=rep("options"),spot=B.spot,EX=(tests("options")||{}).examples||{},L=B.positions||[];if(!spot)return [];
  if(!L.length){const b=(B.books||[]).find(x=>!x.retired),ex=b&&EX[b.key];return ex?tradePictures(b.key,example(ex,spot),spot,"What the next trade would look like",oname(b.key)):[];}
  return L.flatMap(p=>{
    const T=fromPosition(p),credit=-T.open,value=p.side==="short"?p.price:-p.price,kept=credit>0?(credit-value)/credit:null,days=Math.max(1,Math.round((Date.parse(p.exp+"T21:00:00Z")-Date.parse(p.t0))/864e5)),gone=Math.max(0,days-p.dte);
    let zero=null;for(let i=1;i<=200&&!zero;i++){const S=spot*(1-i*.002);if(worth(T,S,0)<0)zero=S;}
    const cushion=zero?(spot-zero)/spot:null,delta=sum(p.legs,l=>(l.delta||0)*(l.side==="sell"?-1:1))*100*p.qty,bar=(x,c)=>meter(x,css(c));
    return [...tradePictures(p.method,T,spot,`${p.sym}, explained`,`${oname(p.method)}, expires ${dayFull(p.exp)}`),tiles([
      ["Safety cushion",cushion!=null?(cushion*100).toFixed(1)+"%":"—","",cushion!=null?`SPY can fall to ${money(zero)} before this loses`:"no break-even below","",bar((cushion||0)*10,"--up")],
      ["Time passed",`${gone} of ${days} days`,"",`expires ${dayFull(p.exp)}`,"",bar(gone/days,"--acc")],
      ["Premium earned so far",kept==null?"—":Math.round(kept*100)+"%",kept==null?"":tone(kept),kept==null?"":`${gain(p.upl)} of ${usd(credit*100*p.qty)}`,"",bar(kept||0,"--up")],
      ["Moves like",isFinite(delta)?`${Math.round(delta)} SPY shares`:"—","","when SPY moves a little","",bar(Math.abs(delta)/100/p.qty,"--s4")]])];});
}
/* ---------- Strategies page: every option strategy that was tested */
function explorer(){
  const B=tests("options");if(!B||!B.rows||!B.examples)return [];
  const lv=new Set(B.live||[]),keys=B.rows.map(r=>r.method),k=keys.includes(st.ox)?st.ox:(B.live||[])[0]||keys[0],base=k.split("+")[0],flt=fltOf(k),bases=[...new Set(keys.map(x=>x.split("+")[0]))],go=x=>{st.ox=x;update();},row=B.rows.find(r=>r.method===k),R=row.real,T=example(B.examples[k],rep("options").spot||B.spy_spot||100),cyc=(R&&R.cycles)||[];
  const pick=(label,items)=>el("div",{class:"chips",role:"group","aria-label":label},el("span",{text:label}),...items.map(([x,l,ok])=>el("button",{"aria-pressed":String(x===k||x===base&&label==="Structure"),"data-f":"ox"+label+x,disabled:ok?null:"",onclick:()=>go(x),text:l})));
  const num=(v,d=2)=>v==null?"—":neg(v,d),line=(n,m)=>({n,m}),L=[line("Model, 2018–2023, used to choose",row.is),line("Model, 2024–2026",row.oos),...(R?[line("Real prices, since Feb 2024",R)]:[]),line("Holding SPY, same time",B.spy_real||B.spy.oos)];
  const win=cyc.filter(c=>c.ret>0),avg=a=>a.length?sum(a,c=>c.ret)/a.length*100:0;
  return [block({title:"Explore every option strategy",sub:`${keys.length} tested: ${bases.length} structures, each with and without a filter`,c:"pad"},pick("Structure",bases.map(b=>[keys.includes(flt?`${b}+${flt}`:b)?flt?`${b}+${flt}`:b:b,ostruct(b),1]).map(x=>[x[0].split("+")[0]===base?base:x[0],x[1],1])),
      pick("Filter",Object.entries(OFLT).map(([f,l])=>{const x=f?`${base}+${f}`:base;return [x,l,keys.includes(x)];})),el("p",{class:"note"},row.robust_rank?`Ranked ${row.robust_rank} of ${B.rows.length} by its weaker Sharpe ratio (${num(row.robust_is)}) in 2018–2023.${R?"":" Not replayed on real prices: only the best strategies and the live ones are."}`:"")),
    ...tradePictures(k,T,T.s0,oname(k),lv.has(k)?"used live":"example at today's SPY price"),
    block({w:7,title:"How it did",sub:oname(k)},table([{h:"Test",l:1,f:r=>r.n},{h:"Return",f:r=>pc1(r.m.total_return),c:r=>cls(r.m.total_return)},{h:"Sharpe",f:r=>num(r.m.sharpe)},{h:"Worst drop",f:r=>pc1(r.m.max_drawdown)},{h:"Trades",f:r=>String(r.m.trades??"—")},{h:"Won",f:r=>r.m.win_rate==null?"—":Math.round(r.m.win_rate*100)+"%"}],L,{card:r=>[r.n,pc1(r.m.total_return),cls(r.m.total_return),`Worst drop ${pc1(r.m.max_drawdown)}`,`Sharpe ${num(r.m.sharpe)}`]})),
    block({w:5,title:"Every trade on real prices",sub:cyc.length?`${cyc.length} trades, ${Math.round(win.length/cyc.length*100)}% won`:"",note:cyc.length?`Average win ${pct(avg(win))}, average loss ${pct(avg(cyc.filter(c=>c.ret<=0)))}, worst ${pct(Math.min(...cyc.map(c=>c.ret))*100)} of the account.`:""},
      cyc.length?chart(h=>barChart(h,cyc.map(c=>({v:c.ret*100,group:c.t1.slice(0,4),title:`${dayFull(c.t0)} to ${dayFull(c.t1)}`,rows:[["Result",pct(c.ret*100),cls(c.ret)],["Ended",String(c.reason).replace(/_/g," ")]]})),{label:"Result of every trade"})):empty("Only the best strategies and the live ones were replayed on real prices.")),
    more("oall","Compare all option strategies",()=>allOptions(B,lv,k,go))];
}
function allOptions(B,lv,k,go){
  const real=B.rows.filter(r=>r.real).length>=3,of=r=>real?r.real:r.oos,spy=real?B.spy_real:B.spy.oos,num=v=>v==null?"—":neg(v),C=B.calibration,rows=[...B.rows].sort((a,b)=>(a.robust_rank||999)-(b.robust_rank||999));
  return [block({title:"Risk against return",sub:real?"real prices, since Feb 2024":"model, 2024–2026",note:"Higher is a better return, further right is a deeper worst drop; the upper left is best. Blue is live, white is SPY."},
      chart(h=>scatter(h,[...B.rows.filter(of).map(r=>({x:Math.abs(of(r).max_drawdown||0),y:of(r).total_return||0,name:oname(r.method),live:lv.has(r.method)})),{x:Math.abs(spy.max_drawdown||0),y:spy.total_return||0,name:"Holding SPY",bench:1}]))),
    block({title:"All strategies",sub:"click one to see it above",note:(C?`The model was matched today to ${C.n} real SPY option prices (typical error ${Math.round(C.err*100)}%). `:"")+"Ranked by each strategy's weaker Sharpe ratio in 2018–2023, with and without that matching. No interest is credited on idle cash."},
      table([{h:"Shape",l:1,f:r=>B.examples[r.method]?miniPayoff(B.examples[r.method]):""},{h:"#",f:r=>r.robust_rank?String(r.robust_rank):"—"},{h:"Strategy",l:1,f:r=>el("span",{},oname(r.method),lv.has(r.method)&&live())},{h:"Sharpe 2018–23",f:r=>num(r.robust_is)},{h:"Model 2024–26",f:r=>pc1(r.oos.total_return),c:r=>cls(r.oos.total_return)},
        {h:"Real return",f:r=>r.real?pc1(r.real.total_return):"—",c:r=>r.real?cls(r.real.total_return):""},{h:"Real worst drop",f:r=>r.real?pc1(r.real.max_drawdown):"—"}],rows,{go:r=>{go(r.method);scrollTo({top:0});},on:r=>r.method===k,card:r=>[oname(r.method),r.real?pc1(r.real.total_return):pc1(r.oos.total_return),cls((r.real||r.oos).total_return),r.method.replace(/\+.*/,"").replace(/_/g," "),r.robust_rank?`rank ${r.robust_rank}`:""]}))];
}
function scatter(host,pts){
  const H=phone()?280:320,[svg,W]=svgIn(host,H,"Risk against return of every strategy"),m={l:48,r:14,t:14,b:36},pw=W-m.l-m.r,ph=H-m.t-m.b,xm=Math.max(...pts.map(p=>p.x))*1.1||1,lo=Math.min(0,...pts.map(p=>p.y))*1.15,hi=Math.max(...pts.map(p=>p.y))*1.15||1,X=v=>m.l+v/xm*pw,Y=v=>m.t+(hi-v)/(hi-lo)*ph,add=(...x)=>svg.append(...x),text=(x,y,s,a,c)=>add(sv("text",{x,y,"text-anchor":a||"start",class:c||""},s));
  niceTicks(lo*100,hi*100,4).forEach(t=>{add(sv("line",{class:t?"gridl":"zero",x1:m.l,x2:W-m.r,y1:Y(t/100),y2:Y(t/100)}));text(m.l-8,Y(t/100)+4,axPct(t),"end");});niceTicks(0,xm*100,4).forEach(t=>t&&text(X(t/100),H-m.b+16,"−"+t+"%","middle"));text(W-m.r,H-4,"worst drop","end");
  const tip=tipOf(host),shown=[];[...pts].sort((a,b)=>(a.live||a.bench?1:0)-(b.live||b.bench?1:0)).forEach(p=>{const x=X(p.x),y=Y(p.y),c=sv("circle",{cx:x,cy:y,r:p.live||p.bench?7:5,fill:css(p.live?"--s1":p.bench?"--txt":p.y>=0?"--up":"--down"),stroke:css("--panel"),"stroke-width":2,opacity:.95}),hit=sv("circle",{cx:x,cy:y,r:13,fill:"transparent"});
    add(c,hit);if(p.live||p.bench)text(x>W-170?x-12:x+12,y+4,p.name,x>W-170?"end":"start","o t");hover(hit,ev=>{const [,hx,hy]=atX(svg,ev,W);tip.show(p.name,[["Return",pc1(p.y),cls(p.y)],["Worst drop","−"+(p.x*100).toFixed(1)+"%"]],hx,hy+12);},()=>tip.hide());});
}
