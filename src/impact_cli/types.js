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
function typeLinks(incoming){
  const neighbors=new Map(),graph=typeGraph[typeSide];
  for(const [a,b,kind,line] of graph.edges){
    if((incoming?b:a)!==typeKey)continue;
    const other=incoming?a:b;
    if(!includeTestTypes&&!activeType().test&&graph.nodes[other].test)continue;
    if(!neighbors.has(other))neighbors.set(other,{id:other,kinds:new Set(),lines:new Set()});
    const edge=neighbors.get(other);
    edge.kinds.add(kind);edge.lines.add(line);
  }
  return [...neighbors.values()].sort((a,b)=>Number(!typeGraph.changes[a.id])-Number(!typeGraph.changes[b.id])||keyOrder(typeName(a.id),typeName(b.id))||keyOrder(a.id,b.id));
}
function typeColumn(flow,links,incoming){
  const dir=incoming?'incoming':'outgoing';
  const col=put(flow,'div','','flowCol '+dir);
  put(col,'div',(incoming?'Referenced by':'References')+' · '+links.length,'colTitle');
  const more=expandedTypes.has(dir);
  for(const link of more?links:links.slice(0,4)){
    const id=link.id,n=typeGraph[typeSide].nodes[id],status=typeStatus(id);
    const b=put(col,'button','','linkCard');
    b.dataset.dir=dir;b.dataset.kind='kept';
    const label=put(b,'span','','linkCopy');
    put(label,'small',[...link.kinds].join(' · ')+' · '+n.kind);
    put(label,'strong',n.name);
    if(status!=='context')put(b,'span',statusMark[status],'mark '+status);
    put(b,'span','›','chev');
    b.title=n.path+' · '+[...link.lines].sort((a,b)=>a-b).map(l=>'L'+l).join(', ');
    b.onclick=()=>openTypes(id);
  }
  if(!links.length)put(col,'p','No mapped links','emptyText');
  if(links.length>4)put(col,'button',more?'Show fewer':'+ '+(links.length-4)+' more','moreLinks').onclick=()=>{
    if(more)expandedTypes.delete(dir);else expandedTypes.add(dir);
    showType();
  };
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
  put(row,'span','','spacer');
  const label=put(row,'label','','coverageToggle');
  const check=put(label,'input','');check.type='checkbox';check.checked=includeTestTypes;
  label.append('Include tests');check.onchange=()=>{includeTestTypes=check.checked;showType()};
  reviewCheckbox(row,n.path,true);
  const flow=put(pane,'div','','flow typeFlow');
  svgEl(flow,'svg',{width:'100%',height:'100%','aria-hidden':true});
  const ins=typeLinks(true),outs=typeLinks(false);
  typeColumn(flow,ins,true);
  const center=put(flow,'div','','focusCol'),card=put(center,'div','','currentCard');
  put(card,'small',typeLabel[typeStatus(typeKey)],'changeBadge');
  put(card,'div',n.kind,'currentOwner');
  put(card,'strong',n.name);
  const foot=put(card,'div','','currentFoot');
  put(foot,'span',filename(n.path)+' · L'+n.line);
  typeColumn(flow,outs,false);
  requestAnimationFrame(drawConnections);
  put(pane,'p',typeGraph.changes[typeKey]?'Arrows run from a reference to its type. Select a neighbor to follow the connection.':'Context only. This view includes links to changed types.','note');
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
  for(const [links,incoming] of [[ins,true],[outs,false]]){
    for(const {id,kinds,lines} of links){
      const source=incoming?id:typeKey,dest=incoming?typeKey:id;
      const path=typeGraph[typeSide].nodes[source].path;
      const item=put(sites,'div','','siteItem');
      put(item,'strong',typeName(source)+' → '+typeName(dest));
      put(item,'span',[...kinds].join(' · '));
      put(item,'small',filename(path)+' · '+[...lines].sort((a,b)=>a-b).map(l=>'L'+l).join(', ')).title=path;
    }
  }
}
