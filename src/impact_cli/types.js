// Links are scoped to a single snapshot. Only changed types have a full neighborhood.
const typeGraph=report.type_graph;
let typeSide='after',typeKey=null,includeTestTypes=false;
const expandedTypes=new Set();
const activeType=()=>typeGraph?.[typeSide].nodes[typeKey];
const typeName=k=>typeGraph[typeSide].nodes[k].name;
const typeStatus=k=>typeGraph.changes[k]||'context';
const typeLabel={added:'Added',edited:'Modified',removed:'Removed',context:'Unchanged'};
const typeObserver=new ResizeObserver(()=>requestAnimationFrame(drawConnections));

function fileTypes(parent,path){
  if(!typeGraph)return false;
  let found=false;
  for(const [key,status] of Object.entries(typeGraph.changes)){
    const node=typeGraph.after.nodes[key]||typeGraph.before.nodes[key];
    if(node.path!==path)continue;
    found=true;
    put(parent,'button',node.name+' · '+node.kind+' ↗','fileMethod').onclick=()=>openTypes(key,status==='removed'?'before':'after');
  }
  return found;
}
function initTypes(){
  const count=Object.keys(typeGraph?.changes||{}).length;
  if(!count)return;
  $('typeCount').textContent=count;
  $('typesTab').hidden=false;
  $('typesTab').onclick=()=>openTypes();
  if(!Object.keys(typeGraph.after.nodes).length)typeSide='before';
  for(const revision of ['before','after']){
    const button=put($('typeSides'),'button',revision==='after'?'After':'Before');
    button.dataset.side=revision;
    button.onclick=()=>openTypes(typeKey,revision);
  }
  $('typeSearch').oninput=()=>typeRail();
  typeObserver.observe($('typeDetail'));
}
function openTypes(key=typeKey,revision=typeSide){
  setWalk(true);
  $('workspace').hidden=true;$('typesPane').hidden=false;
  $('walkTab').classList.remove('on');$('walkTab').setAttribute('aria-pressed','false');
  $('typesTab').classList.add('on');$('typesTab').setAttribute('aria-pressed','true');
  typeSide=revision;typeKey=key;
  $('typeSearch').value='';expandedTypes.clear();
  for(const b of $('typeSides').children)b.setAttribute('aria-pressed',String(b.dataset.side===revision));
  const keys=typeRail();
  if(!typeKey){
    typeKey=keys[0]||null;
    typeRail();
  }
  showType();
}
function typeRail(){
  const graph=typeGraph[typeSide],list=$('typeList');
  const query=$('typeSearch').value.trim().toLowerCase();
  const keys=Object.keys(typeGraph.changes).filter(k=>graph.nodes[k]);
  keys.sort((a,b)=>Number(graph.nodes[a].test)-Number(graph.nodes[b].test)||
    Number(typeStatus(a)==='edited')-Number(typeStatus(b)==='edited')||keyOrder(typeName(a),typeName(b)));
  list.replaceChildren();
  let group='';
  for(const k of keys){
    const n=graph.nodes[k],section=n.test?'Tests':typeLabel[typeStatus(k)];
    if(!(k+' '+n.kind).toLowerCase().includes(query))continue;
    if(group!==section){put(list,'h3',section);group=section}
    const b=put(list,'button','','typeRow');
    b.setAttribute('aria-current',String(typeKey===k));
    put(b,'span',statusMark[typeStatus(k)],'mark '+typeStatus(k));
    const labels=put(b,'span','');
    put(labels,'strong',n.name);put(labels,'small',n.kind+' · '+filename(n.path));
    b.title=n.path;b.onclick=()=>openTypes(k);
  }
  if(!list.children.length)put(list,'p',query?'No matching types.':'No changed types on this side.','note');
  return keys;
}
// Group source lines once per revision. A shared neighbor keeps one edge per parent.
const typeIndexes=new WeakMap();
function typeLinks(incoming,focus=typeKey){
  const graph=typeGraph[typeSide];
  if(!typeIndexes.has(graph)){
    const index={incoming:new Map(),outgoing:new Map()};
    for(const [a,b,kind,line] of graph.edges){
      for(const [map,key,id] of [[index.incoming,b,a],[index.outgoing,a,b]]){
        if(!map.has(key))map.set(key,new Map());
        const neighbors=map.get(key);
        if(!neighbors.has(id))neighbors.set(id,{id,source:a,dest:b,kinds:new Set(),lines:new Set()});
        const edge=neighbors.get(id);
        edge.kinds.add(kind);edge.lines.add(line);
      }
    }
    typeIndexes.set(graph,index);
  }
  const index=typeIndexes.get(graph),map=incoming?index.incoming:index.outgoing;
  const showTests=includeTestTypes||activeType().test;
  return [...(map.get(focus)?.values()||[])].filter(e=>showTests||!graph.nodes[e.id].test).sort(typeOrder);
}
const typeOrder=(a,b)=>Number(!typeGraph.changes[a.id])-Number(!typeGraph.changes[b.id])||
  keyOrder(typeName(a.id),typeName(b.id))||keyOrder(a.id,b.id);
const visibleTypes=(links,column)=>expandedTypes.has(column)?links:links.slice(0,4);
function typeLevels(incoming){
  const dir=incoming?'incoming':'outgoing';
  const direct=typeLinks(incoming),seen=new Set([typeKey,...direct.map(e=>e.id)]);
  const outer=new Map();
  // Only draw paths whose intermediate card is visible. Prefer one path per
  // branch before filling remaining space, then align cards by parent order.
  visibleTypes(direct,dir).forEach((parent,order)=>{
    let rank=0;
    for(const edge of typeLinks(incoming,parent.id)){
      if(seen.has(edge.id))continue;
      if(!outer.has(edge.id))outer.set(edge.id,{id:edge.id,via:new Map(),kinds:new Set(),order,rank});
      const item=outer.get(edge.id);
      item.via.set(parent.id,edge);
      for(const kind of edge.kinds)item.kinds.add(kind);
      rank++;
    }
  });
  const indirect=[...outer.values()].sort((a,b)=>a.rank-b.rank||a.order-b.order||typeOrder(a,b));
  return {dir,direct,indirect};
}
function typeColumn(flow,dir,links,parents){
  const incoming=dir==='incoming',outer=!!parents;
  const column=dir+(outer?'-second':'');
  const col=put(flow,'div','','flowCol '+dir+(outer?' secondLevel':''));
  const title=incoming?(outer?'Indirect users':'Referenced by'):(outer?'Indirect references':'References');
  const heading=put(col,'div',title,'colTitle');
  put(heading,'span',links.length);
  const cards=new Map(),more=expandedTypes.has(column);
  const shown=visibleTypes(links,column).slice();
  if(outer)shown.sort((a,b)=>a.order-b.order||typeOrder(a,b));
  for(const link of shown){
    const id=link.id,n=typeGraph[typeSide].nodes[id],status=typeStatus(id);
    const b=put(col,'button','','linkCard');
    cards.set(id,b);
    b.dataset.dir=dir;b.dataset.kind='kept';
    const label=put(b,'span','','linkCopy');
    put(label,'small',[...link.kinds].join(' · ')+' · '+n.kind);
    methodText(put(label,'strong',''),n.name);
    if(status!=='context')put(b,'span',statusMark[status],'mark '+status);
    const edges=outer?[...link.via.values()]:[link];
    b.title=[n.path,...edges.map(edge=>typeName(edge.source)+' → '+typeName(edge.dest)+' · '+siteLines(edge))].join('\n');
    if(outer){
      const via=[...link.via.keys()];
      typeParents.set(b,via.map(k=>parents.get(k)));
      put(label,'small','via '+via.map(typeName).join(', '),'viaType');
    }
    b.onmouseenter=b.onmouseleave=b.onfocus=b.onblur=()=>requestAnimationFrame(drawConnections);
    b.onclick=()=>openTypes(id);
  }
  if(!links.length)put(col,'p','No mapped links','emptyText');
  if(links.length>4)put(col,'button',more?'Show fewer':'+ '+(links.length-4)+' more','moreLinks').onclick=()=>{
    if(more)expandedTypes.delete(column);else expandedTypes.add(column);
    showType();
  };
  return {col,cards};
}
const siteLines=edge=>[...edge.lines].sort((a,b)=>a-b).map(l=>'L'+l).join(', ');
function typeBranch(flow,{dir,direct,indirect}){
  const {col,cards}=typeColumn(flow,dir,direct);
  if(!indirect.length)return;
  const outer=typeColumn(flow,dir,indirect,cards);
  if(dir==='incoming')col.before(outer.col);
}
function typeSite(parent,edge){
  const path=typeGraph[typeSide].nodes[edge.source].path;
  const item=put(parent,'div','','siteItem');
  put(item,'strong',typeName(edge.source)+' → '+typeName(edge.dest));
  put(item,'span',[...edge.kinds].join(' · '));
  put(item,'small',filename(path)+' · '+siteLines(edge)).title=path;
}
function showType(){
  const pane=$('typeDetail'),n=activeType();
  pane.replaceChildren();pane.scrollTop=0;
  if(!n){
    const opposite=typeSide==='after'?'before':'after';
    const other=typeGraph[opposite].nodes[typeKey];
    put(pane,'p',other?other.name+' is outside this revision’s map. Choose a type or switch back.':'Choose the other revision to see changed types.','note');
    return;
  }
  const row=put(pane,'div','','storyTop');
  put(row,'h2','Type relationships');
  if(!$('classTab').hidden&&!typeKey.startsWith('usage:'))put(row,'button','Change map ↗','textAction').onclick=()=>classBoard.open(typeKey,typeSide);
  put(row,'span','','spacer');
  const label=put(row,'label','','coverageToggle');
  const check=put(label,'input','');check.type='checkbox';check.checked=includeTestTypes;
  label.append('Include tests');check.onchange=()=>{includeTestTypes=check.checked;showType()};
  reviewCheckbox(row,n.path,true);
  const ins=typeLevels(true),outs=typeLevels(false);
  const extra=Number(!!ins.indirect.length)+Number(!!outs.indirect.length);
  const viewport=put(pane,'div','','typeViewport');
  const flow=put(viewport,'div','','flow typeFlow');
  if(extra){
    flow.classList.add('twoLevels');
    flow.style.setProperty('--left',ins.indirect.length?2:1);
    flow.style.setProperty('--right',outs.indirect.length?2:1);
    flow.style.setProperty('--min-width',extra===2?'900px':'735px');
  }
  svgEl(flow,'svg',{width:'100%',height:'100%','aria-hidden':true});
  typeBranch(flow,ins);
  const center=put(flow,'div','','focusCol'),card=put(center,'div','','currentCard');
  put(card,'small',typeLabel[typeStatus(typeKey)],'changeBadge');
  put(card,'div',n.kind,'currentOwner');
  put(card,'strong',n.name);
  const foot=put(card,'div','','currentFoot');
  put(foot,'span',filename(n.path)+' · L'+n.line);
  typeBranch(flow,outs);
  requestAnimationFrame(()=>{
    viewport.scrollLeft=center.offsetLeft+(center.offsetWidth-viewport.clientWidth)/2;
    drawConnections();
  });
  put(pane,'p',typeGraph.changes[typeKey]?'Arrows point to the referenced type. Select a card to center it.':'Context only. This map includes paths within two steps of a changed type.','note');
  const related=Object.keys(report.changes).filter(k=>{
    const method=report[typeSide].nodes[k];
    return method?.path===n.path&&method.line>=n.line&&method.line<=n.last;
  });
  if(related.length){
    const methods=put(pane,'div','','typeMethods');
    put(methods,'span','Changed methods');
    for(const key of related)put(methods,'button',methodParts(key)[1]+' ↗','textAction').onclick=()=>{setWalk(true);choose(key)};
  }
  if(typeGraph.changes[typeKey]&&patches.has(n.path))previewDiff(pane,n.path,typeKey,true);
  const sites=put(pane,'div','','typeSites');
  put(sites,'h3','Source locations');
  for(const branch of [ins,outs]){
    for(const edge of branch.direct)typeSite(sites,edge);
  }
  if(extra){
    const details=put(sites,'details','','indirectSites');
    put(details,'summary','Second-level source locations');
    const revision=typeSide;
    details.ontoggle=()=>{
      if(!details.open||details.children.length>1||revision!==typeSide)return;
      for(const branch of [ins,outs]){
        for(const link of branch.indirect)for(const edge of link.via.values())typeSite(details,edge);
      }
    };
  }
}
