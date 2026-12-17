// The layout is deterministic and computed once by the CLI. Panning, focus
// and highlighting only change the viewport or styles.
const stride=308, cardWidth=248, topPad=62;
let cards, wires, reverse, forward, startCard;
const mini=$('mini'), SVG='http://www.w3.org/2000/svg';
function svgEl(parent,tag,attrs) {
  const el=document.createElementNS(SVG,tag);
  for (const [name,value] of Object.entries(attrs)) el.setAttribute(name,value);
  parent.append(el);
  return el;
}
function moveTo(px,py) {
  x=canvas.clientWidth/2-px*zoom;
  y=canvas.clientHeight/2-py*zoom;
  transform();
}
function locate(id) {
  const card=cards.get(id);
  if (!card) return;
  zoom=Math.max(zoom,.76);
  moveTo(card.x+cardWidth/2,card.y);
}
function readMap() {
  if (mode!=='map' || !startCard) { fit(); return; }
  const fitZoom=Math.min((canvas.clientWidth-36)/w,(canvas.clientHeight-32)/h);
  if(fitZoom>=.72){fit();return}
  zoom=Math.min(.92,Math.max(.74,canvas.clientWidth/1480));
  locate(startCard);
}
let tracing=false, traceStart=null;
function resetTrace(){
  tracing=false;traceStart=null;
  $('trace').classList.remove('on');
  $('trace').textContent='Trace path';
}
function distances(root,adj){
  const queue=[root],distance=new Map([[root,0]]);
  for(const a of queue){
    for(const b of adj.get(a)||[]){
      if(distance.has(b))continue;
      distance.set(b,distance.get(a)+1);
      queue.push(b)
    }
  }
  return distance;
}
function pick(id){
  if(!tracing){explore(cards.get(id).key);return}
  if(!traceStart){
    traceStart=id;
    $('mapCount').textContent='Select the destination';
    cards.get(id).el.classList.add('chosen');
    return
  }
  const from=distances(traceStart,forward),to=distances(id,reverse),length=from.get(id);
  for(const [k,c] of cards){
    c.el.classList.toggle('dim',length!==undefined && from.get(k)+to.get(k)!==length);
    c.el.classList.toggle('chosen',k===id||k===traceStart);
  }
  for(const {a,b,el} of wires){
    const on=from.get(a)+1+to.get(b)===length;
    el.classList.toggle('dim',length!==undefined&&!on);el.classList.toggle('lit',on);
  }
  const caption=k=>cards.get(k).el.querySelector('strong').textContent;
  info.replaceChildren();
  put(info,'h2',length===undefined?'No directed path':length+' links');
  put(info,'p',caption(traceStart)+' → '+caption(id));
  put(info,'p',length===undefined?'No path between these cards in the displayed graph. Try reversing the selection.':'All shortest paths are highlighted. Use Read to zoom in.','muted');
  put(info,'button','Clear trace').onclick=()=>$('trace').click();
  $('mapCount').textContent=length===undefined?'No directed path':length+' links · Shortest paths';
  traceStart=null;
  info.parentElement.scrollTop=0;
}
$('trace').onclick=()=>{
  const enable=!tracing;
  if(mode!=='map'){mode='map';show(side)}
  const prev=[x,y,zoom];
  if(!enable){show(side);[x,y,zoom]=prev;transform();return}
  selected=null;trace(null);tracing=true;
  $('trace').classList.add('on');$('trace').textContent='Exit trace';
  $('mapCount').textContent='Select a starting card';
  info.replaceChildren();put(info,'h2','Trace calls');put(info,'p','Select a starting card, then a destination. Follow arrows from caller to callee.','muted')
};
function trace(id) {
  if(tracing)return;
  if(!cards || mode!=='map')return;
  const active = new Set();
  if(id) {
    for(const adj of [forward,reverse]){
      const stack=[id],seen=new Set(stack);
      while(stack.length){
        const item=stack.pop();
        active.add(item);
        for (const other of adj.get(item)||[]) if(!seen.has(other)){seen.add(other);stack.push(other)}
      }
    }
  }
  for(const [k,c] of cards) {
    c.el.classList.toggle('dim',!!id&&!active.has(k));
    c.el.classList.toggle('chosen',c.key===selected);
  }
  for(const {a,b,el} of wires) {
    el.classList.toggle('dim',!!id&&(!active.has(a)||!active.has(b)));
    el.classList.toggle('lit',!!id&&active.has(a)&&active.has(b));
  }
}
function drawMap() {
  const map=maps[side];
  cards=new Map(); wires=[]; forward=new Map(); reverse=new Map();
  paper.replaceChildren();mini.replaceChildren();
  w=Math.max(360,map.levels*stride);
  h=Math.max(220,topPad+map.height+42);
  const lines=svgEl(paper,'svg',{width:w,height:h,class:'lines'});
  const defs=svgEl(lines,'defs',{});
  const marker=svgEl(defs,'marker',{id:'arrow',markerWidth:7,markerHeight:7,refX:6,refY:3,orient:'auto'});
  svgEl(marker,'path',{d:'M0 0L6 3L0 6Z',fill:'#68819a'});
  mini.setAttribute('viewBox','0 0 '+w+' '+h);
  mini.style.aspectRatio=w+'/'+h;
  for(let col=0;col<map.levels;col++){
    const heading=put(paper,'div',String(col+1).padStart(2,'0')+'   /   '+(col===0?'START':'CALLS'),'level');
    heading.style.left=(30+stride*col)+'px';
  }
  const popularity=new Map();
  for(const e of graph.entries) for(const k of e.path) popularity.set(k,(popularity.get(k)||0)+1);
  let best=-1;
  startCard=null;
  for(const [id,col,cy,entryId] of map.cards){
    const entry=entryId===null?null:graph.entries[entryId];
    const key=entry?entry.path[0]:id, n=graph.nodes[key];
    const px=30+col*stride,py=topPad+cy;
    const kind=entry?'entry':n.change;
    const card=put(paper,'article','','card '+kind);
    card.dataset.id=id;
    card.style.left=px+'px';card.style.top=(py-52)+'px';
    const select=put(card,'button','','pick');
    const label=entry?entry.name:n.label;
    const split=entry?-1:label.lastIndexOf('.');
    const tag=put(select,'div','','cardMeta');
    put(tag,'span',entry?entry.kind:kind,'kind');
    put(tag,'span',split<0?n.domain:label.slice(0,split),'owner');
    put(select,'strong',label.slice(split+1));
    put(select,'div',entry?n.label:(n.module===':'?'root':n.module)+'  /  '+n.domain+'  ·  L'+n.line,'cardFoot');
    select.title=label+'\n'+n.path+':'+n.line;
    select.onclick=()=>pick(id);
    if(!entry && n.change!=='context' && patches.has(n.path)){
      const diff=put(card,'button','± Diff','cardDiff');
      diff.setAttribute('aria-label','View diff for '+label);
      diff.onclick=()=>showPatch(n.path,key);
    }
    card.onmouseenter=()=>trace(id);
    card.onmouseleave=()=>trace(selected);
    select.onfocus=()=>trace(id);
    select.onblur=()=>trace(selected);
    cards.set(id,{key,x:px,y:py,el:card});
    forward.set(id,[]);reverse.set(id,[]);
    svgEl(mini,'rect',{x:px,y:py-52,width:cardWidth,height:104,rx:12,fill:edgeColors[kind]});
    const score=(entry?0:(n.depth===0?100:1))+(popularity.get(id)||0);
    if(score>best){best=score;startCard=id}
  }
  for(const [a,b,bends] of map.links){
    const source=cards.get(a), dest=cards.get(b);
    forward.get(a).push(b); reverse.get(b).push(a);
    let px=source.x+cardWidth,py=source.y;
    let d='M'+px+' '+py;
    function curve(nx,ny){
      const mx=(px+nx)/2;
      d+=' C'+mx+' '+py+' '+mx+' '+ny+' '+nx+' '+ny;
      px=nx;py=ny;
    }
    if(bends===null){
      const lane=h-18;
      d+=' h18 V'+lane+' H'+(dest.x-16)+' V'+dest.y+' H'+(dest.x-2);
    }else{
      for(const bend of bends){
        curve(px+stride-cardWidth,bend+topPad);
        d+=' h'+cardWidth;px+=cardWidth;
      }
      curve(dest.x-2,dest.y);
    }
    const changed=graph.nodes[a]?.depth===0&&graph.nodes[b]?.depth===0;
    const el=svgEl(lines,'path',{d,'marker-end':'url(#arrow)',class:'wire'+(changed?' changedWire':'')+(bends===null?' feedback':'')});
    wires.push({a,b,el});
  }
  svgEl(mini,'rect',{id:'viewRect',fill:'#3976d81a',stroke:'#2469c4','stroke-width':2,'vector-effect':'non-scaling-stroke'});
  if(!map.cards.length)put(paper,'p','No mapped symbols in this revision.','notice');
  mini.hidden=!map.cards.length;
  $('mapCount').textContent=map.levels+' levels · '+map.cards.length+' cards';
  if(map.omitted||map.omitted_links)put(info,'p',map.omitted+' cards and '+map.omitted_links+' links omitted for size. Search all symbols below.','muted');
  readMap();
}
function updateMini(){
  const view=$('viewRect');
  if(!view||mode!=='map')return;
  const left=Math.max(0,-x/zoom),top=Math.max(0,-y/zoom);
  view.setAttribute('x',left);view.setAttribute('y',top);
  view.setAttribute('width',Math.max(0,Math.min(w,(canvas.clientWidth-x)/zoom)-left));
  view.setAttribute('height',Math.max(0,Math.min(h,(canvas.clientHeight-y)/zoom)-top));
}
function miniMove(e){
  const point=new DOMPoint(e.clientX,e.clientY).matrixTransform(mini.getScreenCTM().inverse());
  moveTo(point.x,point.y);
}
mini.onpointerdown=e=>{e.stopPropagation();mini.setPointerCapture(e.pointerId);miniMove(e)};
mini.onpointermove=e=>{if(mini.hasPointerCapture(e.pointerId))miniMove(e)};
