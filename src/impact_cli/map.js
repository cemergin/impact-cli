// The layout is deterministic and computed once by the CLI. Panning, focus
// and highlighting only change the viewport or styles.
const stride=308, cardWidth=248, topPad=20;
const levelBar=$('levels'), foldedLevels={before:new Set(),after:new Set()};
let columns, lines;
function columnLayout(count,folded){
  let left=0;
  return Array.from({length:count},(_,i)=>{
    const hidden=folded.has(i),span=hidden?64:stride,width=hidden?12:cardWidth;
    const center=left+span/2;
    left+=span;
    return {hidden,span,center,width,x:center-width/2,end:left};
  });
}
function buildLevels(count){
  levelBar.replaceChildren();
  levelBar.hidden=!count;
  for(let i=0;i<count;i++){
    const button=put(levelBar,'button','','level');
    put(button,'b',String(i+1).padStart(2,'0'));
    put(button,'span',i?'Calls':'Start');
    const icon=svgEl(button,'svg',{viewBox:'0 0 20 20','aria-hidden':true});
    svgEl(icon,'path',{d:'M1 10Q10 -3 19 10Q10 23 1 10Z'});
    svgEl(icon,'circle',{cx:10,cy:10,r:3});
    svgEl(icon,'path',{class:'slash',d:'M3 3L17 17'});
    put(button,'i','Hide');
    button.onclick=()=>toggleLevel(i);
    button.onfocus=()=>{
      if(levelBar.classList.contains('packed')||!button.matches(':focus-visible'))return;
      const pos=x+columns[i].center*zoom;
      if(pos<0||pos>canvas.clientWidth){
        x+=canvas.clientWidth/2-pos;
        transform();
      }
    };
  }
}
// Align headers to the panned canvas. At tiny zoom keep a usable scrollable row.
function updateLevels(){
  if(mode!=='map'||!columns?.length)return;
  const packed=stride*zoom<36||columns.some(c=>c.hidden&&c.span*zoom<18);
  levelBar.classList.toggle('packed',packed);
  for(const [i,c] of columns.entries()){
    const button=levelBar.children[i],width=packed?46:Math.min(cardWidth,c.span*zoom-2);
    button.style.left=(x+c.center*zoom)+'px';
    button.style.width=width+'px';
    button.classList.toggle('narrow',width<135);
    button.classList.toggle('tiny',width<41);
  }
}
function toggleLevel(i){
  const folded=foldedLevels[side];
  const fitted=zoom===fitScale()&&x===(canvas.clientWidth-w*zoom)/2&&y===(canvas.clientHeight-h*zoom)/2;
  const distance=c=>Math.abs(x+c.center*zoom-canvas.clientWidth/2);
  const anchor=i??columns.reduce((a,c,k)=>distance(c)<distance(columns[a])?k:a,0);
  const previous=columns[anchor].center;
  if(i===undefined)folded.clear();
  else if(folded.has(i))folded.delete(i);
  else if(folded.size<columns.length-1)folded.add(i);
  arrangeMap();
  if(fitted){fit();return}
  x+=(previous-columns[anchor].center)*zoom;
  transform();
}
$('restoreLevels').onclick=()=>toggleLevel();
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
  if(columns[card.col].hidden)toggleLevel(card.col);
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
  buildLevels(map.levels);
  h=Math.max(220,topPad+map.height+42);
  lines=svgEl(paper,'svg',{height:h,class:'lines'});
  const defs=svgEl(lines,'defs',{});
  const marker=svgEl(defs,'marker',{id:'arrow',markerWidth:7,markerHeight:7,refX:6,refY:3,orient:'auto'});
  svgEl(marker,'path',{d:'M0 0L6 3L0 6Z',fill:'#68819a'});
  const popularity=new Map();
  for(const e of graph.entries) for(const k of e.path) popularity.set(k,(popularity.get(k)||0)+1);
  for(const [id,col,cy,entryId] of map.cards){
    const entry=entryId===null?null:graph.entries[entryId];
    const key=entry?entry.path[0]:id, n=graph.nodes[key];
    const py=topPad+cy;
    const kind=entry?'entry':n.change;
    const card=put(paper,'article','','card '+kind);
    card.dataset.id=id;
    const select=put(card,'button','','pick');
    const label=entry?entry.name:n.label;
    const split=entry?-1:label.lastIndexOf('.');
    const tag=put(select,'div','','cardMeta');
    put(tag,'span',entry?entry.kind:kind,'kind');
    put(tag,'span',split<0?n.domain:label.slice(0,split),'owner');
    put(select,'strong',label.slice(split+1));
    put(select,'div',entry?n.label:(n.structure_module||(n.module===':'?'root':n.module))+'  /  '+n.domain+'  ·  L'+n.line,'cardFoot');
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
    const dot=svgEl(mini,'rect',{rx:12,fill:edgeColors[kind]});
    const score=(entry?0:(n.depth===0?100:1))+(popularity.get(id)||0);
    cards.set(id,{key,col,y:py,el:card,dot,score});
    forward.set(id,[]);reverse.set(id,[]);
  }
  for(const [a,b,bends] of map.links){
    forward.get(a).push(b);reverse.get(b).push(a);
    const changed=graph.nodes[a]?.depth===0&&graph.nodes[b]?.depth===0;
    const el=svgEl(lines,'path',{'marker-end':'url(#arrow)',class:'wire'+(changed?' changedWire':'')+(bends===null?' feedback':'')});
    wires.push({a,b,bends,el});
  }
  svgEl(mini,'rect',{id:'viewRect',fill:'#3976d81a',stroke:'#2469c4','stroke-width':2,'vector-effect':'non-scaling-stroke'});
  if(!map.cards.length)put(paper,'p','No mapped symbols in this revision.','notice');
  mini.hidden=!map.cards.length;
  arrangeMap();
  if(map.omitted||map.omitted_links)put(info,'p',map.omitted+' cards and '+map.omitted_links+' links omitted for size. Search all symbols below.','muted');
  readMap();
}
// Keep every original edge and its reserved bend slots, including recursive links.
// A folded method is a waypoint, never a fabricated direct call.
function wirePath(source,dest,bends,layout,height){
  let px=source.x+layout[source.col].width,py=source.y;
  let d='M'+px+' '+py;
  if(bends===null)return d+' h18 V'+(height-18)+' H'+(dest.x-16)+' V'+dest.y+' H'+(dest.x-2);
  function curve(nx,ny){
    const mx=(px+nx)/2;
    d+=' C'+mx+' '+py+' '+mx+' '+ny+' '+nx+' '+ny;
    px=nx;py=ny;
  }
  for(const [i,bend] of bends.entries()){
    const col=layout[source.col+i+1];
    curve(col.x,bend+topPad);
    d+=' h'+col.width;px+=col.width;
  }
  curve(dest.x-2,dest.y);
  return d;
}
function arrangeMap(){
  const folded=foldedLevels[side],count=maps[side].levels;
  columns=columnLayout(count,folded);
  w=columns.at(-1)?.end||360;
  lines.setAttribute('width',w);
  mini.setAttribute('viewBox','0 0 '+w+' '+h);
  mini.style.aspectRatio=w+'/'+h;
  $('restoreLevels').hidden=!folded.size;
  $('restoreLevels').textContent='Show all levels ('+folded.size+' hidden)';
  for(const [i,c] of columns.entries()){
    const button=levelBar.children[i];
    button.querySelector('i').textContent=c.hidden?'Show':'Hide';
    button.disabled=!c.hidden&&folded.size===count-1;
    button.title=button.disabled?'Keep one level visible':(c.hidden?'Show':'Hide')+' level '+(i+1);
    button.setAttribute('aria-label',(c.hidden?'Show':'Hide')+' level '+(i+1));
    button.setAttribute('aria-pressed',String(c.hidden));
  }
  let best=-1,visible=0;
  startCard=null;
  for(const [id,card] of cards){
    const {el,col,y,dot,score}=card,c=columns[col];
    card.x=c.x;
    const height=c.hidden?12:104,top=y-height/2;
    el.classList.toggle('folded',c.hidden);
    el.style.left=c.x+'px';el.style.top=top+'px';
    dot.setAttribute('x',c.x);dot.setAttribute('y',top);
    dot.setAttribute('width',c.width);dot.setAttribute('height',height);
    if(c.hidden)continue;
    visible++;
    if(score>best){best=score;startCard=id}
  }
  for(const {a,b,bends,el} of wires){
    el.setAttribute('d',wirePath(cards.get(a),cards.get(b),bends,columns,h));
  }
  if(!tracing)$('mapCount').textContent=plural(count-folded.size,'level')+' · '+plural(visible,'card');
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
