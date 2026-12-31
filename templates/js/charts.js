/* ---------- charts: every one draws into a host element and shares one tooltip */
/* rows: [label, value, colour class, key colour] */
function tipOf(host){
  const t=el("div",{class:"tip num"});host.append(t);
  return {show(title,rows,x,y=8){
      t.replaceChildren(el("div",{class:"t",text:title}),...rows.filter(Boolean).map(([l,v,c,k])=>el("div",{class:"rw"},el("span",{},k&&el("i",{style:`background:${k}`}),l),el("b",{class:c||"",text:v}))));t.style.opacity=1;
      t.style.left=Math.max(4,x+t.offsetWidth+24>host.clientWidth?x-t.offsetWidth-12:x+16)+"px";t.style.top=Math.max(0,Math.min(y,host.clientHeight-t.offsetHeight))+"px";},
    hide(){t.style.opacity=0;}};
}
const hover=(node,move,out)=>{for(const e of["pointermove","pointerdown"])node.addEventListener(e,move);for(const e of["pointerleave","pointercancel"])node.addEventListener(e,out);};
const svgIn=(host,H,label,min=270)=>{host.replaceChildren();const W=Math.max(min,host.clientWidth-20),svg=sv("svg",{viewBox:`0 0 ${W} ${H}`,height:H,role:"img","aria-label":label});host.append(svg);return [svg,W];};
const atX=(svg,ev,W)=>{const r=svg.getBoundingClientRect();return [(ev.clientX-r.left)*W/r.width,ev.clientX-svg.parentElement.getBoundingClientRect().left,ev.clientY-svg.parentElement.getBoundingClientRect().top];};
function niceTicks(min,max,count=5){
  if(min===max){min-=1;max+=1;}
  const step0=(max-min)/count,mag=10**Math.floor(Math.log10(step0)),err=step0/mag,step=(err>=7.5?10:err>=3.5?5:err>=1.5?2:1)*mag,t=[];
  for(let v=Math.floor(min/step)*step;v<=max+step/2;v+=step)t.push(+v.toFixed(10));
  return t.filter(v=>v>=min&&v<=max);
}
/* a line: pts [{k (key shared by all lines), x (time), y}]; xl(point, long) writes its date */
const mkLine=(name,pts,color,o={})=>({name,pts,color,byKey:new Map(pts.map(p=>[p.k,p])),xl:(p,long)=>(long?utc.long:utc.mon)(p.x),...o});
const dayPts=(d,y)=>d.map((k,i)=>({k,x:noon(k),y:y(i)}));

/* line chart with crosshair. One line with a base: green above it, red below. Optional: candles, volume, marker {k,label}, between [line, line] (the area between them), zones [{from,to,label,color}] (stretches of time), xAt [keys that get a label] */
function lineChart(host,o){
  drawLines(host,o);
  later(()=>{const free=host.clientHeight-16-(o.height||300);if(free>20){host.replaceChildren();drawLines(host,{...o,height:(o.height||300)+free});}});       // a taller block next to it leaves room: use it
}
function drawLines(host,{lines,candles,height=300,yFmt=axPct,tagFmt,rows,base,volume,label,marker,onHover,live,between,zones=[],xAt}){
  const [svg,W]=svgIn(host,height,label),H=height,one=lines.length===1,L0=lines[0],toned=one&&base!=null,volH=volume?44:0,gap=volume?12:0;
  const keys=[...new Set(lines.flatMap(L=>L.pts.map(p=>p.k)))].sort((a,b)=>a<b?-1:a>b?1:0),ys=lines.flatMap(L=>L.pts.flatMap(p=>candles?[p.h,p.l]:[p.y]));if(base!=null)ys.push(base);
  let lo=Math.min(...ys),hi=Math.max(...ys);const pad=(hi-lo)*.08||Math.abs(hi)*.02||1;lo-=pad;hi+=pad;
  const ends=one||lines[0].tag?[L0]:[],end=ends.length?L0.pts[L0.pts.length-1]:null,tag=end?(tagFmt||yFmt)(end.y):"",ticks=niceTicks(lo,hi,4),ink=v=>toned?css(v>=base?"--up":"--down"):L0.color;
  const m={l:6,r:Math.max(46,...ticks.map(t=>yFmt(t).length*7.2+14),tag.length*7.2+22),t:12,b:25},pw=W-m.l-m.r,ph=H-m.t-m.b-volH-gap,foot=m.t+ph;
  const xi=new Map(keys.map((k,i)=>[k,i])),N=Math.max(1,keys.length-1),bw=volume?Math.max(1,pw/(N+1)*.7):0,X=i=>m.l+bw/2+i/N*(pw-bw),Y=v=>m.t+(1-(v-lo)/(hi-lo))*ph,PX=p=>X(xi.get(p.k));
  const add=(...x)=>svg.append(...x),text=(x,y,s,a={})=>sv("text",{x,y,...a},s);
  ticks.forEach(t=>{add(sv("line",{class:"gridl",x1:m.l,x2:m.l+pw,y1:Y(t),y2:Y(t)}));if(!end||Math.abs(Y(t)-Y(end.y))>16)add(text(m.l+pw+10,Y(t)+4,yFmt(t)));});
  const nT=Math.min(W<460?4:6,keys.length),marks=xAt?xAt.map(k=>xi.get(k)):[...Array(nT)].map((_,j)=>Math.round(j*(keys.length-1)/Math.max(1,nT-1))),lab=k=>{for(const L of lines){const p=L.byKey.get(k);if(p)return L.xl(p,false);}return "";};let seen="";
  marks.forEach(i=>{const s=lab(keys[i]);if(s!==seen)add(text(X(i),H-6,s,{"text-anchor":i===0?"start":i===keys.length-1?"end":"middle"}));seen=s;});
  if(marker){const mi=keys.findIndex(k=>k>=marker.k);if(mi>0){const x=X(mi);
    add(sv("rect",{x,y:m.t,width:m.l+pw-x,height:ph,fill:css("--acc"),opacity:.06}),sv("line",{x1:x,x2:x,y1:m.t,y2:foot,stroke:css("--acc"),"stroke-dasharray":"3 3",opacity:.7}),text(x+7,m.t+13,marker.label,{class:"t b"}));}}
  zones.forEach(z=>{const a=X(xi.get(z.from)),b=X(xi.get(z.to));add(sv("rect",{x:a,y:m.t,width:b-a,height:ph,fill:z.color,opacity:.14}));if(b-a>z.label.length*8+8)add(text(a+6,m.t+14,z.label,{class:"t b"}));});
  if(between){const at=L=>L.pts.map(p=>PX(p).toFixed(1)+","+Y(p.y).toFixed(1));add(sv("path",{d:"M"+[...at(between[0]),...at(between[1]).reverse()].join("L")+"Z",fill:css("--mut"),opacity:.13}));}
  if(base!=null)add(sv("line",{class:"base",x1:m.l,x2:m.l+pw,y1:Y(base),y2:Y(base)}));
  if(candles)L0.pts.forEach(p=>{const x=PX(p),w=Math.max(1.5,Math.min(13,bw*.92)),c=css(p.y>=p.o?"--up":"--down"),t=Y(Math.max(p.o,p.y));
    add(sv("line",{x1:x,x2:x,y1:Y(p.h),y2:Y(p.l),stroke:c,"stroke-width":w>4?1.4:1}),sv("rect",{x:x-w/2,y:t,width:w,height:Math.max(1,Y(Math.min(p.o,p.y))-t),rx:w>6?1.5:0,fill:c}));});
  else{
    const path=L=>L.pts.map((p,i)=>(i?"L":"M")+PX(p).toFixed(1)+","+Y(p.y).toFixed(1)).join(""),stroke=(d,c,o={})=>sv("path",{d,fill:"none",stroke:c,"stroke-width":2,"stroke-linejoin":"round","stroke-linecap":"round",...o});
    if(toned&&L0.pts.length>1){                                    // one line against its base
      const id="g"+Math.random().toString(36).slice(2),defs=sv("defs"),yb=Math.max(m.t,Math.min(foot,Y(base))),d=path(L0),area=d+`L${PX(L0.pts[L0.pts.length-1])},${yb}L${PX(L0.pts[0])},${yb}Z`;
      const part=(k,y0,y1,c,a0,a1)=>{const g=sv("linearGradient",{id:id+k,gradientUnits:"userSpaceOnUse",x1:0,x2:0,y1:y0,y2:y1}),cp=sv("clipPath",{id:id+k+"c"});g.append(sv("stop",{offset:0,"stop-color":c,"stop-opacity":a0}),sv("stop",{offset:1,"stop-color":c,"stop-opacity":a1}));
        cp.append(sv("rect",{x:0,y:k==="u"?-20:yb,width:W,height:k==="u"?yb+20:H-yb}));defs.append(g,cp);add(sv("path",{d:area,fill:`url(#${id+k})`,"clip-path":`url(#${id+k}c)`}),stroke(d,c,{"clip-path":`url(#${id+k}c)`}));};
      add(defs);part("u",m.t,yb,css("--up"),.3,.02);part("d",yb,foot,css("--down"),.02,.3);
    }else [...lines].sort((a,b)=>(a.on?1:0)-(b.on?1:0)).forEach(L=>add(stroke(path(L),L.color,{"stroke-dasharray":L.dash?"5 4":null,"stroke-width":L.on?2.6:2,opacity:L.dim?.32:1})));
  }
  if(volume){const vmax=Math.max(...L0.pts.map(p=>p.v||0))||1,top=foot+gap;
    L0.pts.forEach((p,i)=>{const h=(p.v||0)/vmax*volH;add(sv("rect",{x:PX(p)-bw/2,y:top+volH-h,width:bw,height:Math.max(.5,h),rx:Math.min(2,bw/2),fill:css(p.y>=(i?L0.pts[i-1].y:base??p.y)?"--up":"--down"),opacity:.34}));});
    add(text(m.l+pw+10,top+volH-2,"Volume"));}
  if(end){const x=PX(end),y=Y(end.y),c=ink(end.y),w=tag.length*7.2+12;
    if(live)add(sv("circle",{class:"pulse",cx:x,cy:y,r:4,fill:c}));if(!candles)add(sv("circle",{cx:x,cy:y,r:4,fill:c,stroke:css("--panel"),"stroke-width":2}));
    add(sv("rect",{x:x+8,y:y-10.5,width:w,height:21,rx:6,fill:c}),sv("text",{x:x+8+w/2,y:y+4.3,"text-anchor":"middle",style:`fill:${css("--on")};font-weight:640`},tag));}
  const xh=sv("line",{class:"xh",y1:m.t,y2:foot+gap+volH,opacity:0}),dots=lines.map(L=>sv("circle",{r:4,fill:L.color||css("--acc"),stroke:css("--panel"),"stroke-width":2,opacity:0})),hit=sv("rect",{x:m.l,y:0,width:pw,height:H-m.b+6,fill:"transparent"});
  add(xh,...dots,hit);const tip=tipOf(host);
  hover(hit,ev=>{const [sx]=atX(svg,ev,W),i=Math.max(0,Math.min(keys.length-1,Math.round((sx-m.l-bw/2)/(pw-bw)*N))),k=keys[i],x=X(i),at=lines.map(L=>L.byKey.get(k));
    xh.setAttribute("x1",x);xh.setAttribute("x2",x);xh.setAttribute("opacity",1);
    dots.forEach((c,j)=>{const p=at[j];c.setAttribute("opacity",p?1:0);if(p){c.setAttribute("cx",x);c.setAttribute("cy",Y(p.y));if(toned)c.setAttribute("fill",ink(p.y));}});
    const f=at.findIndex(Boolean);if(f<0)return;if(onHover)onHover(at[0]||null);
    tip.show(lines[f].xl(at[f],true),lines.flatMap((L,j)=>at[j]?rows?rows(at[j],L):[[L.name,pct(at[j].y),cls(at[j].y),L.color]]:[]),x*svg.getBoundingClientRect().width/W+10);
  },()=>{xh.setAttribute("opacity",0);dots.forEach(c=>c.setAttribute("opacity",0));tip.hide();if(onHover)onHover(null);});
}
/* small line without axes; base is the value to compare with */
function spark(v,base=0,w=62,h=24){
  const s=sv("svg",{width:w,height:h,viewBox:`0 0 ${w} ${h}`,"aria-hidden":"true"});if(!v||v.length<2)return s;
  const lo=Math.min(base,...v),hi=Math.max(base,...v),Y=x=>h-2-(x-lo)/((hi-lo)||1)*(h-4);
  s.append(sv("line",{class:"base",x1:0,x2:w,y1:Y(base),y2:Y(base)}),sv("path",{d:v.map((x,i)=>(i?"L":"M")+(i/(v.length-1)*w).toFixed(1)+","+Y(x).toFixed(1)).join(""),fill:"none",stroke:css(v[v.length-1]>=base?"--up":"--down"),"stroke-width":1.6,"stroke-linejoin":"round"}));
  return s;
}
/* bars in time order, green up and red down: items [{v, title, rows, group}]; group starts get a label below */
function barChart(host,items,{height=210,fmt=v=>axPct(v),label}={}){
  if(!items.length){host.replaceChildren(empty("Nothing to show yet."));return;}
  const [svg,W]=svgIn(host,height,label),m={l:52,r:8,t:10,b:22},pw=W-m.l-m.r,ph=height-m.t-m.b,lo=Math.min(0,...items.map(x=>x.v)),hi=Math.max(0,...items.map(x=>x.v)),pad=(hi-lo)*.06||1,bw=Math.min(46,pw/items.length);
  const Y=v=>m.t+(hi+pad-v)/(hi-lo+2*pad)*ph;niceTicks(lo-pad,hi+pad,4).forEach(t=>svg.append(sv("line",{class:t?"gridl":"zero",x1:m.l,x2:W-m.r,y1:Y(t),y2:Y(t)}),sv("text",{x:m.l-8,y:Y(t)+4,"text-anchor":"end"},fmt(t))));
  const tip=tipOf(host);let last="",px=-99;
  items.forEach((c,i)=>{const x=m.l+i*bw,y=Math.min(Y(c.v),Y(0)),r=sv("rect",{x:x+bw*.14,y,width:Math.max(1,bw*.72),height:Math.max(1.5,Math.abs(Y(c.v)-Y(0))),rx:Math.min(3,bw*.2),fill:css(c.v>=0?"--up":"--down")}),hit=sv("rect",{x,y:m.t,width:bw,height:ph,fill:"transparent"});
    svg.append(r,hit);hover(hit,ev=>{const [,hx,hy]=atX(svg,ev,W);r.setAttribute("opacity",.7);tip.show(c.title,c.rows,hx,hy);},()=>{r.setAttribute("opacity",1);tip.hide();});
    if(c.group&&c.group!==last){if(x-px>46){svg.append(sv("text",{x,y:height-5},c.group));px=x;}last=c.group;}});
}
/* one row per open position. gain: dollars won or lost; room: stop, buying price and price now, in % */
function positionChart(host,pos,mode){
  const isGain=mode==="gain",rh=28,R=pos.map(p=>{const g=p.side==="short"?-1:1;return {...p,pc:g*(p.price/p.entry-1)*100,sp:p.stop?g*(p.stop/p.entry-1)*100:null};}).sort((a,b)=>(b.upl||0)-(a.upl||0));
  const top=8,bot=top+R.length*rh,H=bot+(isGain?6:24),[svg,W]=svgIn(host,H,isGain?"Gain or loss per open position in dollars":"Price now compared with buying price and stop, per open position"),l=Math.max(58,...R.map(p=>p.sym.length*7.4+14)),small=W<420;
  const mx=Math.max(.01,...R.map(r=>Math.abs(r.upl||0))),lb=isGain?(small?62:104):0,lo=isGain?-mx:Math.min(-5,...R.map(r=>Math.min(r.pc,r.sp??0)))-1,hi=isGain?mx:Math.max(5,...R.map(r=>r.pc))+1,x0=l+lb,x1=W-(isGain?8:58)-lb,X=v=>x0+(v-lo)/(hi-lo)*(x1-x0);
  const text=(x,y,s,a,c)=>svg.append(sv("text",{x,y,"text-anchor":a||"start",class:c||""},s));
  if(!isGain)niceTicks(lo,hi,4).forEach(t=>{if(t)svg.append(sv("line",{class:"gridl",x1:X(t),x2:X(t),y1:top,y2:bot}));text(X(t),H-7,t?pct(t,0):"opened","middle");});
  svg.append(sv("line",{class:"base",x1:X(0),x2:X(0),y1:top,y2:bot}));const tip=tipOf(host);
  R.forEach((r,i)=>{
    const y=top+i*rh+rh/2,v=isGain?(r.upl||0):r.pc,c=css(v>=0?"--up":"--down"),w=Math.abs(X(v)-X(0)),s=v>=0?1:-1;text(4,y+4,r.sym,"start","t b");
    if(isGain){const k=Math.min(4,w),e=X(v),h=7;if(w>.3)svg.append(sv("path",{d:`M${X(0)},${y-h}H${e-s*k}Q${e},${y-h} ${e},${y-h+k}V${y+h-k}Q${e},${y+h} ${e-s*k},${y+h}H${X(0)}Z`,fill:c}));
      text(e+s*7,y+4,small?susd(v):`${susd(v)} (${pct(r.pc,1)})`,s>0?"start":"end","t");
    }else{
      if(r.sp!=null)svg.append(sv("line",{x1:X(r.sp),x2:X(0),y1:y,y2:y,stroke:css("--line"),"stroke-width":4}),sv("line",{x1:X(r.sp),x2:X(r.sp),y1:y-7,y2:y+7,stroke:css("--down"),"stroke-width":2}));
      svg.append(sv("rect",{x:Math.min(X(0),X(v)),y:y-2,width:w,height:4,fill:c}),sv("circle",{cx:X(v),cy:y,r:5,fill:c,stroke:css("--panel"),"stroke-width":2}));text(W-4,y+4,pct(v,1),"end","t");
    }
    const hit=sv("rect",{x:0,y:y-rh/2,width:W,height:rh,fill:"transparent"});svg.append(hit);
    hover(hit,ev=>{const [,hx]=atX(svg,ev,W);tip.show(`${r.sym}, ${r.side==="short"?"short ":""}${Math.abs(r.qty)}, ${BNAME[r.bot]}`,[["Bought at",money(r.entry)],["Now",money(r.price)],["Stop",r.stop?money(r.stop):"—"],["Gain",`${susd(r.upl)} (${pct(r.pc)})`,cls(r.upl||0)],
      r.sp!=null&&["If the stop is hit","about "+susd(r.sp/100*r.entry*Math.abs(r.qty),0)]],hx,y+14);},()=>tip.hide());
  });
}
/* market map: area = value, colour = change; items [{k, v, ch, title, rows, on, go}] */
function treemap(host,items){
  host.replaceChildren();const W=host.clientWidth,H=host.clientHeight,tot=sum(items,x=>x.v),mx=Math.max(1,...items.map(x=>Math.abs(x.ch))),L=items.filter(x=>x.v>0).sort((a,b)=>b.v-a.v).map(x=>({...x,a:x.v/tot*W*H})),tip=tipOf(host);
  const place=(row,x,y,w,h)=>{const s=sum(row,r=>r.a),across=w>=h,t=s/(across?h:w);let o=0;row.forEach(r=>{const q=r.a/t;Object.assign(r,across?{x,y:y+o,w:t,h:q}:{x:x+o,y,w:q,h:t});o+=q;});return across?[x+t,y,w-t,h]:[x,y+t,w,h-t];};
  const worst=(row,side)=>{const s=sum(row,r=>r.a),t=s/side;return Math.max(...row.map(r=>Math.max(t/(r.a/t),(r.a/t)/t)));};
  let box=[0,0,W,H],row=[];for(const r of L){const side=Math.min(box[2],box[3]);if(row.length&&worst([...row,r],side)>worst(row,side)){box=place(row,...box);row=[r];}else row.push(r);}if(row.length)place(row,...box);
  L.forEach(r=>{const sh=Math.round(14+Math.min(1,Math.abs(r.ch)/mx)**.7*58),f=Math.max(11,Math.min(22,Math.sqrt(r.w*r.h)/5.2)),fits=r.w>r.k.length*f*.62+6&&r.h>f+8;
    const b=el("button",{"aria-pressed":String(!!r.on),"aria-label":`${r.k} ${pct(r.ch)}`,onclick:r.go,style:`left:${r.x+1}px;top:${r.y+1}px;width:${Math.max(0,r.w-2)}px;height:${Math.max(0,r.h-2)}px;background:color-mix(in srgb,var(${r.ch>=0?"--up":"--down"}) ${sh}%,var(--panel2))`},
      fits&&el("b",{style:`font-size:${f}px`,text:r.k}),fits&&r.h>f+26&&r.w>50&&el("small",{class:"num",text:pct(r.ch,1)}));
    hover(b,ev=>{const h=host.getBoundingClientRect();tip.show(r.title,r.rows,ev.clientX-h.left,ev.clientY-h.top+12);},()=>tip.hide());host.append(b);});
  host.append(host.firstChild);                                   // the tooltip stays on top
}
/* how far a price is from the average that a rule waits for */
function gauge(title,now,avg,what,uses){
  const d=(now/avg-1)*100,span=Math.max(4,Math.abs(d)*1.3);
  return el("div",{class:"gauge num"},el("div",{class:"h"},el("b",{text:title}),el("b",{class:cls(d),text:`${pct(d,1)} ${d>=0?"above":"below"}`.replace(/^[+−]/,"")})),
    el("div",{class:"tr"},el("em"),el("i",{style:`left:${50+d/span*46}%;background:var(${d>=0?"--up":"--down"})`})),el("div",{class:"f"},el("span",{text:`Last close ${money(now)}`}),el("span",{text:`${what} ${money(avg)}`})),el("div",{class:"f"},el("span",{text:uses})));
}
