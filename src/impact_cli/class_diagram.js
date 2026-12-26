const classBoard=(()=>{
  const pane=$('classPane'),stage=$('classStage'),surface=$('classCanvas'),ctx=surface.getContext('2d');
  const scope=$('classScope'),inspect=$('classInfo'),search=$('classSearch'),results=$('classResults');
  const kinds=new Set(Object.keys(classStyles));
  const changes=report.type_graph?.changes||{};
  const raw=$('classData');
  const codeOrder=[...new Set([...(report.reading_order||[]),...Object.keys(report.changes)])];
  $('classTab').hidden=!raw.textContent.includes('"nodes":[[')&&!codeOrder.length;
  $('classTab').onclick=()=>open();
  let data,graph,view,pos,rev=1,root=null,picked=null,panX=0,panY=0,z=1;
  let drag=null,frame=null,autoFit=true;
  const folderStack=[];
  let grouped=true;
  const current=()=>graph?.nodes.get(picked);
  const revision=()=>rev?'after':'before';
  const large=()=>view.nodes.length>350;
  const bounds=()=>[stage.clientWidth,stage.clientHeight];
  const compareName=(a,b)=>Number(!a.change)-Number(!b.change)||keyOrder(a.name,b.name)||a.id-b.id;
  function open(key,side){
    setWalk(false);
    for(const el of [$('mapTools'),document.querySelector('main'),document.querySelector('footer')])el.hidden=true;
    $('home').classList.remove('on');$('home').setAttribute('aria-pressed','false');
    setPlace('map');
    pane.hidden=false;$('classTab').classList.add('on');$('classTab').setAttribute('aria-pressed','true');
    if(!data){
      data=JSON.parse(raw.textContent);
      $('classTitle').textContent=$('classTitle').title=$('prTitle').textContent;
      raw.textContent='';
      const edits=[...Object.values(changes),...Object.values(report.changes)];
      if(!edits.length)scope.value='all';
      else if(!edits.some(c=>c!=='removed'))rev=0;
      if(!report.pr_number)scope.options[0].textContent='Changes';
      if(matchMedia('(max-width:850px)').matches)panel(false);
    }
    if(side)rev=Number(side==='after');
    if(!graph||side){snapshot();view=null}
    if(key){
      const n=[...graph.nodes.values()].find(n=>classKey(n)===key);
      if(n){focus(n.id);return}
    }
    if(!view)build();else resize();
  }
  function snapshot(){
    folderStack.length=0;
    graph=classSnapshot(data,rev,changes);
    addChangedCode(graph,report[revision()],codeOrder);
    for(const button of $('classSides').children)button.classList.toggle('on',+button.dataset.rev===rev);
    search.value='';results.hidden=true;
  }
  function build(){
    view=classScope(graph,scope.value,root,$('classTests').checked,kinds);
    const total=view.nodes.length;
    drag=null;
    if(grouped&&folderStack.length){
      const subset=folderStack.at(-1);
      view.nodes=view.nodes.filter(n=>subset.has(n.id));
      view.edges=view.edges.filter(e=>subset.has(e.a)&&subset.has(e.b));
    }
    const size=view.nodes.length,links=view.edges.length;
    const folders=grouped&&size>100;
    if(folders)view=classFolders(view.nodes,view.edges);
    $('classUp').hidden=!folderStack.length;
    $('classGroup').hidden=total<=100;
    $('classGroup').textContent=grouped?'Expand all':'Group folders';
    view.folders=folders;
    pos=classLayout(view.nodes,view.edges,scope.value==='focus'?root:null);
    if(!pos.has(picked))picked=null;
    const counts=new Map();
    view.peers=new Set();
    if(scope.value==='focus'&&pos.has(root)){
      const contracts=new Set(view.edges.filter(e=>e.a===root&&e.kind==='implements').map(e=>e.b));
      for(const e of view.edges)if(e.kind==='implements'&&contracts.has(e.b))view.peers.add(e);
    }
    for(const e of view.edges){
      const key=e.a+'/'+e.b;
      e.lane=counts.get(key)||0;
      counts.set(key,e.lane+1);
    }
    for(const e of view.edges)e.lane-=(counts.get(e.a+'/'+e.b)-1)/2;
    $('classCount').textContent=plural(size,'card')+' · '+plural(links,'link')+(folders?' · '+pos.size+' groups':'');
    $('classEmpty').hidden=pos.size>0;
    $('classEmpty').textContent=scope.value==='focus'?'Find a type above to explore its neighborhood.':'Nothing in this view. Try the other revision or include tests.';
    details();autoFit=true;resize();
  }
  function focus(id){
    if(!graph.nodes.has(id))return;
    // A direct jump must keep its card visible even in a large neighborhood.
    folderStack.length=0;grouped=false;root=picked=id;
    if(current().test)$('classTests').checked=true;
    scope.value='focus';search.value='';results.hidden=true;build();
    locateCard(id);
  }
  function select(id,locate=false){
    if(id!=null&&id<0){
      const folder=view.nodes.find(n=>n.id===id);
      if(folder){folderStack.push(new Set(folder.members.map(n=>n.id)));build()}
      return;
    }
    if(id!=null&&!pos.has(id)){focus(id);return}
    picked=id;details();
    if(id!=null&&locate)locateCard(id);
    paint();
  }
  function locateCard(id){
    const pt=pos.get(id),[w,h]=bounds();
    if(z<.65||pt.x*z+panX<0||(pt.x+classW)*z+panX>w||pt.y*z+panY<0||(pt.y+classH)*z+panY>h){
      z=Math.max(z,.94);panX=w/2-(pt.x+classW/2)*z;panY=h/2-(pt.y+classH/2)*z;
      autoFit=false;
    }
  }
  function panel(on){
    inspect.hidden=!on;$('classPanel').setAttribute('aria-expanded',String(on));
  }
  function diff(){
    const n=current();
    if(n&&patches.has(n.path))showPatch(n.path,n.change&&n.kind!=='file'?classKey(n):null,n.kind!=='file');
    else if(patches.size)showPatch(patches.keys().next().value);
  }
  function typeButton(parent,n,caption){
    const b=put(parent,'button','','diagramItem');
    put(b,'strong',n.name);
    put(b,'small',caption||n.kind+' · '+filename(n.path));
    b.title=n.path+' · L'+n.line;
    b.onclick=()=>select(n.id,true);
    return b;
  }
  function codeButtons(keys){
    for(const key of keys){
      const b=put(inspect,'button','','diagramItem'),d=report.change_details?.[key];
      put(b,'strong',method(key));
      put(b,'small',d&&!reviewNode(key).test?reviewReasons(d):changeName[changeOf(key)]);
      b.title='Open in Review · '+reviewNode(key).path+' · L'+reviewNode(key).line;
      b.onclick=()=>{setWalk(true);choose(key)};
    }
  }
  function details(){
    inspect.replaceChildren();inspect.scrollTop=0;
    const n=current();
    if(view.folders){
      put(inspect,'h2','Type groups');
      put(inspect,'p','Open a group to see its types. Arrows show references between groups. Use Expand all to place every type on the canvas.','note');
      for(const f of view.nodes){
        const b=typeButton(inspect,f,plural(f.members.length,'type')+' · '+f.changed+' changed');
        b.title='Open '+f.name;
      }
      return;
    }
    if(!n){
      const first=scope.value==='changes'?codeOrder.filter(k=>report[revision()].nodes[k]&&!reviewNode(k).test).slice(0,5):[];
      if(first.length){
        put(inspect,'h2','Start here');
        put(inspect,'p','Changes that need the most attention.','note');
        codeButtons(first);
      }
      put(inspect,first.length?'h3':'h2','On this map');
      put(inspect,'p','Select a card to see its changed code. Drag to rearrange or pan.','note');
      if(large())put(inspect,'p','Zoom in for individual arrows, or search for a type to focus its neighborhood.','largeHint');
      const items=[...view.nodes].sort(compareName);
      for(const item of items.slice(0,100))typeButton(inspect,item);
      if(items.length>100)put(inspect,'p','Showing 100 of '+items.length+'. Search above to find any type.','note');
      return;
    }
    const top=put(inspect,'div','','classHead');
    put(top,'span',n.kind+(n.change?' · '+typeLabel[n.change]:''));
    const close=put(top,'button','✕');close.setAttribute('aria-label','Clear class selection');close.onclick=()=>select(null);
    put(inspect,'h2',n.name);put(inspect,'small',n.path+' · L'+n.line,'sitePath');
    const actions=put(inspect,'div','','classActions');
    put(actions,'button','Focus','primary').onclick=()=>focus(n.id);
    if(report.type_graph[revision()].nodes[classKey(n)])put(actions,'button','Types ↗').onclick=()=>openTypes(classKey(n),revision());
    if(patches.has(n.path))put(actions,'button','Diff ↗').onclick=diff;
    if(n.methods){put(inspect,'h3','Changed code · '+n.methods.length);codeButtons(n.methods)}
    for(const incoming of [false,true]){
      const links=(incoming?n.incoming:n.outgoing).filter(e=>kinds.has(e.group)&&($('classTests').checked||!graph.nodes.get(incoming?e.a:e.b).test));
      put(inspect,'h3',(incoming?'Referenced by':'References')+' · '+links.length);
      const holder=put(inspect,'div','');
      let limit=0;
      function append(){
        const end=Math.min(limit+60,links.length);
        for(const e of links.slice(limit,end)){
          const target=graph.nodes.get(incoming?e.a:e.b),source=graph.nodes.get(e.a);
          const b=typeButton(holder,target,(e.field?e.field+' · ':'')+e.kind+' · '+e.lines.map(l=>'L'+l).join(', '));
          b.style.setProperty('--edge',classStyles[e.group].color);
          b.title=source.name+' → '+graph.nodes.get(e.b).name+'\n'+source.path+':'+e.lines.join(', ');
          if(!pos.has(target.id))b.querySelector('strong').append(' ↗');
        }
        limit=end;
        if(limit<links.length){
          const more=put(holder,'button','Show more','classMore');
          more.onclick=()=>{more.remove();append()};
        }
      }
      append();
    }
  }
  function fitMap(){
    if(!pos.size){paint();return}
    const [w,h]=bounds();
    let l=Infinity,r=-Infinity,t=Infinity,b=-Infinity;
    for(const pt of pos.values()){
      l=Math.min(l,pt.x);r=Math.max(r,pt.x+classW);t=Math.min(t,pt.y);b=Math.max(b,pt.y+classH);
    }
    z=Math.max(.005,Math.min(1.22,(w-62)/(r-l),(h-98)/(b-t)));
    panX=(w-(r+l)*z)/2;panY=(h-36-(b+t)*z)/2;
    autoFit=true;paint();
  }
  function resize(){
    if(pane.hidden||!view)return;
    const [w,h]=bounds(),dpr=window.devicePixelRatio||1;
    surface.width=Math.round(w*dpr);surface.height=Math.round(h*dpr);
    if(autoFit)fitMap();else paint();
  }
  function zoomTo(value,x=stage.clientWidth/2,y=stage.clientHeight/2){
    const next=Math.max(.005,Math.min(3,value));
    panX=x-(x-panX)*next/z;panY=y-(y-panY)*next/z;z=next;autoFit=false;paint();
  }
  function paint(){
    if(frame==null)frame=requestAnimationFrame(()=>{frame=null;draw()});
  }
  function draw(){
    if(pane.hidden||!view)return;
    const dpr=window.devicePixelRatio||1,[w,h]=bounds();
    ctx.resetTransform();ctx.clearRect(0,0,surface.width,surface.height);
    ctx.scale(dpr,dpr);ctx.translate(panX,panY);ctx.scale(z,z);
    $('classScale').textContent=(z<.1?(z*100).toFixed(1):Math.round(z*100))+'%';
    stage.style.backgroundPosition=panX+'px '+panY+'px';
    const linked=new Set([picked]),highlight=[];
    if(large()&&picked==null)drawOverview(ctx,view,pos,z,panX,panY,w,h);
    for(const e of view.edges){
      if(picked===e.a||picked===e.b||(picked===root&&view.peers.has(e))){linked.add(e.a);linked.add(e.b);highlight.push(e)}
      else if(!large()){ctx.globalAlpha=view.folders ? .37 : picked==null ? .76 : .13;drawWire(ctx,e,pos,false,z)}
    }
    ctx.globalAlpha=1;
    for(const e of highlight)drawWire(ctx,e,pos,true,z);
    for(const n of view.nodes){
      const pt=pos.get(n.id);
      if(pt.x*z+panX>w||pt.y*z+panY>h||(pt.x+classW)*z+panX<0||(pt.y+classH)*z+panY<0)continue;
      ctx.globalAlpha=picked==null||linked.has(n.id)?1:.45;
      drawClass(ctx,n,pt,picked===n.id,z,graph);
    }
    ctx.globalAlpha=1;
  }
  function hit(x,y){
    const a=(x-panX)/z,b=(y-panY)/z;
    for(const [id,p] of pos)if(a>=p.x&&a<=p.x+classW&&b>=p.y&&b<=p.y+classH)return id;
    return null;
  }
  surface.onpointerdown=e=>{
    if(e.button!==0)return;
    const id=hit(e.offsetX,e.offsetY);
    drag={id,x:e.offsetX,y:e.offsetY,start:id===null?{x:panX,y:panY}:{...pos.get(id)}};
    surface.setPointerCapture(e.pointerId);
  };
  surface.onpointermove=e=>{
    if(!drag){surface.style.cursor=hit(e.offsetX,e.offsetY)==null?'grab':'pointer';return}
    const dx=e.offsetX-drag.x,dy=e.offsetY-drag.y;
    if(!drag.moved&&Math.abs(dx)+Math.abs(dy)<4)return;
    autoFit=false;drag.moved=true;surface.style.cursor='grabbing';
    if(drag.id==null){panX=drag.start.x+dx;panY=drag.start.y+dy}
    else pos.set(drag.id,{x:drag.start.x+dx/z,y:drag.start.y+dy/z});
    paint();
  };
  surface.onpointerup=e=>{
    if(drag&&!drag.moved)select(drag.id);
    drag=null;surface.style.cursor='grab';
  };
  surface.onpointercancel=()=>{drag=null};
  surface.ondblclick=e=>{const id=hit(e.offsetX,e.offsetY);if(id!=null)focus(id)};
  surface.onwheel=e=>{
    e.preventDefault();
    if(e.ctrlKey||e.metaKey||e.deltaMode||Math.abs(e.deltaY)>=75)zoomTo(z*Math.exp(-Math.sign(e.deltaY)*.14),e.offsetX,e.offsetY);
    else{autoFit=false;panX-=e.deltaX;panY-=e.deltaY;paint()}
  };
  function find(){
    const q=search.value.trim().toLowerCase();
    results.replaceChildren();results.hidden=!q;
    if(!q)return;
    const matches=[...graph.nodes.values()].filter(n=>(n.name+' '+n.path).toLowerCase().includes(q));
    function priority(n){const name=n.name.toLowerCase();return name===q?0:name.startsWith(q)?1:name.includes(q)?2:3}
    matches.sort((a,b)=>priority(a)-priority(b)||compareName(a,b));
    for(const n of matches.slice(0,60)){
      const b=typeButton(results,n,n.kind+' · '+n.path);
      b.onclick=()=>{focus(n.id);surface.focus()};
    }
    if(!matches.length)put(results,'p','No types found in this revision.','note');
    if(matches.length>60)put(results,'p','Showing 60 of '+matches.length+' matches. Refine the search.','note');
  }
  search.oninput=find;
  results.onmousedown=e=>{if(e.target.closest('button'))e.preventDefault()};
  $('classFinder').onfocusout=e=>{if(!$('classFinder').contains(e.relatedTarget))results.hidden=true};
  search.onfocus=find;
  function keydown(e){
    if(e.key==='Escape'){if(!results.hidden)results.hidden=true;else if(current())select(null);else setWalk(true);return}
    if(e.target===search){
      if(e.key==='Enter')results.querySelector('button')?.click();
      if(e.key==='ArrowDown'){e.preventDefault();results.querySelector('button')?.focus()}
      return;
    }
    if(e.target.tagName==='SELECT'||e.metaKey||e.ctrlKey||e.altKey)return;
    if(e.key==='/'){e.preventDefault();search.focus();return}
    if(e.key==='+'||e.key==='=')zoomTo(z*1.25);
    if(e.key==='-')zoomTo(z*.8);
    if(e.target===surface&&e.key.startsWith('Arrow')){
      e.preventDefault();autoFit=false;
      panX+=e.key==='ArrowLeft'?60:e.key==='ArrowRight'?-60:0;
      panY+=e.key==='ArrowUp'?60:e.key==='ArrowDown'?-60:0;
      paint();
    }
  }
  for(const button of $('classSides').children)button.onclick=()=>{rev=+button.dataset.rev;snapshot();build()};
  for(const [id,style] of Object.entries(classStyles)){
    const b=put($('classLegend'),'button','');b.setAttribute('aria-pressed','true');
    const svg=svgEl(b,'svg',{width:26,height:13,'aria-hidden':true});
    svgEl(svg,'path',{d:'M0 6.5H18',stroke:style.color,'stroke-width':1.7,'stroke-dasharray':style.dash?.join(' ')||'none'});
    svgEl(svg,'path',{d:'M17 2L25 6.5L17 11Z',stroke:style.color,fill:style.triangle?'white':style.color});
    b.append(style.label);
    b.title=id==='dependency'?'Type uses, constructors and member accesses':id==='association'?'Explicit ORM relationship annotations':style.label;
    b.onclick=()=>{
      if(kinds.has(id))kinds.delete(id);else kinds.add(id);
      b.setAttribute('aria-pressed',String(kinds.has(id)));build();
    };
  }
  scope.onchange=()=>{
    folderStack.length=0;grouped=true;
    if(scope.value==='focus')root=picked??root??view.nodes[0]?.members?.[0]?.id??view.nodes[0]?.id;
    else picked=null;
    build();
  };
  $('classTests').onchange=()=>{folderStack.length=0;build()};
  $('classGroup').onclick=()=>{folderStack.length=0;grouped=!grouped;build()};
  $('classUp').onclick=()=>{folderStack.pop();build()};
  $('classPanel').onclick=()=>panel(inspect.hidden);
  $('classFit').onclick=fitMap;$('classReset').onclick=build;
  $('classPlus').onclick=()=>zoomTo(z*1.25);$('classMinus').onclick=()=>zoomTo(z*.8);
  $('classScale').onclick=()=>zoomTo(1);
  new ResizeObserver(resize).observe(stage);
  function hasStory(){
    const cards=new Set(Object.keys(changes));
    for(const key of groups.Code)cards.add(reviewNode(key).path+'#'+method(key).split('.').slice(0,-1).join('.'));
    return cards.size>1;
  }
  return {open,keydown,diff,hasStory};
})();


const cardinality={'one-to-one':'1:1','many-to-one':'N:1','one-to-many':'1:N','many-to-many':'N:M'};
function drawWire(c,e,pos,active,z){
  const a=pos.get(e.a),b=pos.get(e.b),style=classStyles[e.group];
  const dx=b.x-a.x,offset=36*Math.tanh(e.lane*.53);
  const reverse=dx<0?-1:1,vertical=Math.abs(dx)<classW+20;
  let x0=a.x+(reverse>0?classW:0),x1=b.x+(reverse>0?0:classW);
  let y0=a.y+classH/2+offset,y1=b.y+classH/2+offset;
  let swing=reverse*Math.max(30,Math.abs(x1-x0)*.48),swing2=-swing;
  if(vertical){
    x0=a.x+classW;x1=b.x+classW;
    if(e.a===e.b){y0-=19;y1+=19}
    swing=swing2=45+Math.abs(offset);
  }
  c.save();c.lineWidth=active?2.55:1.7;c.strokeStyle=style.color;
  c.setLineDash(style.dash||[]);
  c.beginPath();c.moveTo(x0,y0);c.bezierCurveTo(x0+swing,y0,x1+swing2,y1,x1,y1);c.stroke();
  c.setLineDash([]);
  const sign=vertical?-1:reverse;
  c.beginPath();c.moveTo(x1-sign*2,y1);c.lineTo(x1-sign*12,y1-5);c.lineTo(x1-sign*12,y1+5);c.closePath();
  c.fillStyle=style.triangle?'#fafcfe':style.color;c.fill();c.stroke();
  if((active||e.group==='association')&&z>.43){
    const label=cardinality[e.kind]?e.field+' '+cardinality[e.kind]:e.field||e.kind;
    c.font='600 11px Arial';const w=Math.min(142,c.measureText(label).width+12);
    const t=vertical ? .5 : .58,u=1-t;
    const y=y0+(3*t*t-2*t*t*t)*(y1-y0);
    const x=x0+(3*t*t-2*t*t*t)*(x1-x0)+3*t*u*(u*swing+t*swing2);
    c.fillStyle='#fff';c.beginPath();c.roundRect(x-w/2,y-10,w,20,5);c.fill();
    c.fillStyle=style.color;c.textAlign='center';c.fillText(label,x,y+4,w-8);
  }
  c.restore();
}
function diagramText(c,value,max){
  if(c.measureText(value).width<=max)return value;
  let end=value.length;
  while(end>1&&c.measureText(value.slice(0,end)+'…').width>max)end--;
  return value.slice(0,end)+'…';
}
function drawClass(c,n,p,selected,z,graph){
  const tint=({added:'#15805f',edited:'#c0771a',removed:'#bc434b'})[n.change];
  const tone=({entity:'#bd551c',interface:'#7042ae',enum:'#936620','data class':'#087769',object:'#087769'})[n.kind]||'#315887';
  if(z<.16){
    c.fillStyle=selected?'#162638':tint||tone;
    c.fillRect(p.x,p.y,classW,classH);return;
  }
  c.save();c.translate(p.x,p.y);
  c.beginPath();c.roundRect(0,0,classW,classH,9);
  c.fillStyle=selected?'#182b40':'#fff';
  c.shadowColor='#14273c12';c.shadowOffsetY=3;c.shadowBlur=5;c.fill();c.shadowColor='transparent';
  c.strokeStyle=selected?'#152638':'#b8c8d7';c.lineWidth=1.2;c.stroke();
  c.fillStyle=selected?'#bdcfe4':tone;c.font='600 12px Arial';
  const split=n.kind==='file'?-1:n.name.lastIndexOf('.'),owner=n.name.slice(0,split);
  c.fillText(diagramText(c,n.kind+(split>=0?'  /  '+owner:''),tint?129:206),13,20);
  if(tint){
    c.fillStyle=selected?'#ffac85':tint;
    c.font='600 11px Arial';c.textAlign='right';c.fillText(typeLabel[n.change],classW-13,20);c.textAlign='left';
  }
  c.font='bold 15px Arial';c.fillStyle=selected?'#fff':'#162d44';
  const name=n.name.slice(split+1);
  if(c.measureText(name).width>classW-25){
    const parts=name.split(n.kind==='file'?/(?=[.\-_A-Z])/:/(?=[A-Z_])/);
    let first=parts.shift();
    while(parts.length&&c.measureText(first+parts[0]).width<classW-25)first+=parts.shift();
    if(!parts.length){parts.push(first.slice(22));first=first.slice(0,22)}
    c.fillText(first,13,42,classW-25);
    c.fillText(diagramText(c,parts.join(''),classW-25),13,59);
  }else c.fillText(name,13,49);
  c.fillStyle=selected?'#3b536d':'#e1e8ef';c.fillRect(0,68,classW,1);
  c.fillStyle=selected?'#cadaeb':'#51677b';c.font='12px Menlo, monospace';
  const fields=n.outgoing.filter(e=>e.field),sample=fields[0];
  const meta=n.members?plural(n.members.length,'type')+' · '+n.changed+' changed':n.methods?plural(n.methods.length,'changed method'):sample?sample.field+' : '+graph.nodes.get(sample.b).name+(fields.length>1?'  +'+(fields.length-1):''):filename(n.path)+' · '+n.line;
  c.fillText(diagramText(c,meta,classW-24),13,89);
  c.restore();
}

// At repository scale, draw local connectivity without turning distant
// package links into an opaque layer. Selecting a card always traces every edge.
function drawOverview(c,view,pos,z,x,y,w,h){
  const inside=p=>p.x*z+x<=w&&(p.x+classW)*z+x>=0&&p.y*z+y<=h&&(p.y+classH)*z+y>=0;
  c.save();c.globalAlpha=.35;
  for(const e of view.edges){
    const a=pos.get(e.a),b=pos.get(e.b);
    if(!inside(a)||!inside(b))continue;
    if(z>=.16){drawWire(c,e,pos,false,z);continue}
    if(Math.abs(a.x-b.x)+Math.abs(a.y-b.y)>2300)continue;
    c.strokeStyle=classStyles[e.group].color;c.lineWidth=.8/z;
    c.beginPath();c.moveTo(a.x+classW/2,a.y+classH/2);c.lineTo(b.x+classW/2,b.y+classH/2);c.stroke();
  }
  c.restore();
}
