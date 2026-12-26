// One comparison at a time. Never join calls from different revisions into a path.
const oldSide=report.before, newSide=report.after;
const keyOrder=(a,b)=>a<b?-1:a>b?1:0;
const plural=(n,unit)=>n+' '+unit+(n===1?'':'s');
const filename=path=>path.split('/').pop();
const reviewNode=k=>newSide.nodes[k]||oldSide.nodes[k]||newSide.call_targets?.[k]||oldSide.call_targets?.[k]||report.structure?.module_graph?.after?.site_nodes?.[k]||report.structure?.module_graph?.before?.site_nodes?.[k];
const changeName={body:'Body edited',signature:'Signature edited','signature+body':'Signature & body',route:'Route edited',added:'Added',removed:'Removed',relinked:'Calls changed',moved:'Moved',renamed:'Renamed',edited:'Edited',context:'Unchanged'};
const statusMark={added:'+',edited:'~',removed:'−',relinked:'↝',context:'·'};
const method=k=>reviewNode(k)?.label||k.slice(k.lastIndexOf('#')+1);
const changeOf=k=>report.changes[k]||'context';
function moduleLabel(n){
  const mod=n.structure_module||([':','.'].includes(n.module)?'':n.module);
  return [mod,n.domain!==mod&&!mod?.endsWith('/'+n.domain)?n.domain:null].filter(Boolean).join(' / ');
}
function reachingModules(k){
  const index=newSide.nodes[k]?proposed:original;
  return [...new Set([...pathsTo(index,k).reaching.keys()].map(id=>index.s.nodes[id]?.structure_module).filter(Boolean))].sort(keyOrder);
}
function methodParts(k) {
  const n=reviewNode(k), text=method(k), index=text.lastIndexOf('.');
  return [index<0?filename(n?.path||k.split('#')[0]):text.slice(0,index),text.slice(index+1)];
}
function methodText(el,name){
  // Prefer breaks between words without altering copied symbol names.
  for(const part of name.split(/(?<=[a-z0-9])(?=[A-Z])|(?<=[_/])/)){
    if(el.childNodes.length)el.append(document.createElement('wbr'));
    el.append(part);
  }
}
function reviewIndex(s) {
  const incoming=new Map(),outgoing=new Map();
  function add(a,b,line,via){
    if(!outgoing.has(a))outgoing.set(a,new Map());
    if(!incoming.has(b))incoming.set(b,new Map());
    const links=outgoing.get(a);
    if(!links.has(b)){
      const call={sites:new Set(),via:new Set()};
      links.set(b,call);incoming.get(b).set(a,call);
    }
    links.get(b).sites.add(line);links.get(b).via.add(via);
  }
  for(const [a,b,line,via] of s.edges)add(a,b,line,via);
  for(const [a,targets] of Object.entries(s.direct_calls||{})){
    for(const [b,line,via] of targets)add(a,b,line,via);
  }
  return {incoming,outgoing,s};
}
const original=reviewIndex(oldSide), proposed=reviewIndex(newSide);
function compareLinks(key,dir){
  const a=original[dir].get(key)||new Map(),b=proposed[dir].get(key)||new Map();
  const result=[];
  for(const id of new Set([...b.keys(),...a.keys()])){
    const call=b.get(id)||a.get(id);
    const [caller,target]=dir==='incoming'?[id,key]:[key,id];
    if(dir==='incoming' && reviewNode(caller)?.test && !reviewNode(key)?.test)continue;
    // Context can enter or leave the reverse slice without an actual edge edit.
    const delta=report.call_deltas?.[caller];
    let kind='kept';
    if(!a.has(id)&&(changeOf(caller)==='added'||delta?.added.some(([t])=>t===target)))kind='gained';
    if(!b.has(id)&&(changeOf(caller)==='removed'||delta?.removed.some(([t])=>t===target)))kind='lost';
    result.push({id,kind,lines:[...call.sites].sort((x,y)=>x-y),via:[...call.via]});
  }
  return result.sort((x,y)=>Number(x.kind==='kept')-Number(y.kind==='kept')||Number(x.kind==='lost')-Number(y.kind==='lost')||x.lines[0]-y.lines[0]||keyOrder(x.id,y.id));
}
function pathsTo(index,key) {
  const next=new Map([[key,null]]);
  // Certain links first, so a possible link is used only where nothing else reaches.
  for(const certain of [true,false]){
    const todo=[...next.keys()];
    for(const dest of todo){
      for(const [caller,{via}] of index.incoming.get(dest)||[]){
        if(next.has(caller)||index.s.nodes[caller]?.test)continue;
        if(certain&&via.size===1&&via.has('possible'))continue;
        todo.push(caller);next.set(caller,dest);
      }
    }
  }
  const paths=index.s.entries.filter(e=>next.has(e.path[0])).map(e=>{
    const steps=[];
    for(let id=e.path[0];id;id=next.get(id))steps.push(id);
    const possible=steps.some((id,i)=>{
      const via=index.outgoing.get(id)?.get(steps[i+1])?.via;
      return via?.size===1&&via.has('possible');
    });
    return {...e,steps,index,possible};
  });
  const tests=new Set();
  for(const k of next.keys())for(const t of index.s.test_callers[k]||[])tests.add(t);
  return {paths,tests,reaching:next};
}
function reviewPaths(key){
  const prior=pathsTo(original,key),current=pathsTo(proposed,key);
  const identity=e=>JSON.stringify([e.kind,e.name,e.path[0]]);
  const before=new Map(prior.paths.map(e=>[identity(e),e]));
  const paths=current.paths.map(e=>{
    const other=before.get(identity(e));before.delete(identity(e));
    return {...e,prior:other,status:!other?'New path':JSON.stringify(other.steps)!==JSON.stringify(e.steps)?'Path changed':''};
  });
  for(const e of before.values())paths.push({...e,status:'Lost path'});
  paths.sort((a,b)=>Number(!a.status)-Number(!b.status)||a.steps.length-b.steps.length||keyOrder(a.name,b.name));
  return {paths,tests:newSide.nodes[key]?current.tests:prior.tests};
}
const priorities=new Map((report.reading_order||[]).map((k,i)=>[k,i]));
function reviewSort(a,b){
  return (priorities.get(a)??priorities.size)-(priorities.get(b)??priorities.size)||keyOrder(a,b);
}
const groups={Code:[],Tests:[],Files:report.changed_files.slice().sort(keyOrder)};
for(const k of Object.keys(report.changes).sort(reviewSort))groups[reviewNode(k).test?'Tests':'Code'].push(k);
let category=groups.Code.length?'Code':groups.Tests.length?'Tests':'Files';
let focusKey=groups[category][0]||null,focusFile=category==='Files'?focusKey:null;
if(focusFile)focusKey=null;
let detailTab='Entry points',expanded=new Set(),historyStack=[];
// The address bar names the current change, so a reload or a copied link returns to it.
function decodePlace(hash){
  const [kind,...rest]=hash.slice(1).split('=');
  try{return {kind,name:decodeURIComponent(rest.join('='))}}catch{return {kind:'',name:''}}
}
function setPlace(kind,name){
  try{history.replaceState(null,'','#'+kind+(name?'='+encodeURIComponent(name):''))}catch{}
}
function openPlace({kind,name}){
  if(kind==='change'&&report.changes[name]){setWalk(true);choose(name)}
  else if(kind==='file'&&report.changed_files.includes(name)){setWalk(true);setCategory('Files');selectFile(name)}
  else if((kind==='map'||kind==='class-map')&&!$('classTab').hidden)classBoard.open();
  else return false;
  return true;
}
function reviewQueue(){
  const keys=[...groups.Code,...groups.Tests],mapped=new Set(keys.map(k=>reviewNode(k).path));
  return [...keys.map(key=>({key,path:reviewNode(key).path})),...groups.Files.filter(path=>!mapped.has(path)).map(path=>({path}))];
}
function step(by,skip=()=>false){
  const queue=reviewQueue(),at=queue.findIndex(q=>focusKey?q.key===focusKey:q.path===focusFile);
  for(let i=1;i<=queue.length;i++){
    const next=queue[((at<0&&by<0?0:at)+by*i+queue.length*2)%queue.length];
    if(skip(next.path))continue;
    if(next.key)choose(next.key);else{setCategory('Files');selectFile(next.path)}
    return;
  }
}
function reviewedNext(){
  const path=focusKey?reviewNode(focusKey).path:focusFile;
  if(!path)return;
  markReviewed(path,true);
  step(1,isReviewed);
}
function reviewShortcut(e){
  if(e.altKey||e.ctrlKey||e.metaKey||e.shiftKey||e.target.closest('input,select,textarea,[contenteditable]'))return;
  const act={r:reviewedNext,j:()=>step(1),k:()=>step(-1)}[e.key];
  if(act){e.preventDefault();act()}
}
function nextButton(row,path){
  if(!reviewFiles.has(path))return;
  const b=put(row,'button','Reviewed, next','reviewNext');put(b,'kbd','r');
  b.title='Mark '+filename(path)+' reviewed and open the next file’s change. j and k move without marking.';
  b.onclick=reviewedNext;
}
function fillIntro(){
  const pr=report.project&&report.pr_number;
  $('prTitle').textContent=report.pr_title||(pr?'Pull request #'+report.pr_number:report.head==='working tree'?'Working tree changes':'Changes between revisions');
  document.title=$('prTitle').textContent+' · Impact';
  put($('project'),'span',report.project||'Local review');
  if(pr){
    const a=put($('project'),'a','#'+report.pr_number+' ↗');
    a.href='https://github.com/'+report.project+'/pull/'+report.pr_number;
    a.target='_blank';a.rel='noopener noreferrer';
  }
  const metrics=$('metrics'),totals=[...patches.values()];
  const files=put(metrics,'span',plural(groups.Files.length,'file'));
  if(totals.length){
    put(files,'b','+'+totals.reduce((n,p)=>n+(p.added||0),0),'ins');
    put(files,'b','−'+totals.reduce((n,p)=>n+(p.removed||0),0),'del');
    files.title='Line counts for source files with a diff preview';
  }
  put(metrics,'span',plural(groups.Code.length,'production change'));
  if(groups.Tests.length)put(metrics,'span',plural(groups.Tests.length,'test change'));
  const bindings=new Map();
  for(const e of [...oldSide.entries,...newSide.entries])bindings.set(JSON.stringify([e.name,e.kind,e.path[0]]),e);
  const origins=[['http','route'],['screen','screen'],['job','job'],['worker','queue']].map(([kind,label])=>{
    const n=[...bindings.values()].filter(e=>e.kind===kind).length;
    return n?plural(n,label):'';
  }).filter(Boolean);
  if(origins.length)put(metrics,'span',origins.join(' · ')+' affected');
  if(report.unmapped.length){
    const mapped=new Set(Object.keys(report.type_graph?.changes||{}).map(k=>(report.type_graph.after.nodes[k]||report.type_graph.before.nodes[k]).path));
    const missing=report.unmapped.filter(p=>!mapped.has(p)&&report.file_notes?.[p]!=='Comments or formatting only');
    if(!missing.length)return;
    const button=put(metrics,'button',plural(missing.length,'file')+' to inspect','caution');
    button.onclick=()=>{setWalk(true);selectFile(missing[0]);setCategory('Files');collapseRail()};
    button.title='No method changes mapped. Review these files directly.';
  }
}
function setCategory(name) {
  category=name;$('findChange').value='';
  for(const el of $('railTabs').children)el.setAttribute('aria-pressed',String(el.dataset.name===category));
  filterChanges();
}
function filterChanges(){
  const rail=$('changeList'),q=$('findChange').value.toLowerCase().trim();
  rail.replaceChildren();
  $('fileModes').hidden=category!=='Files';
  if(category==='Files'&&treeMode){renderFiles(rail,groups.Files.filter(path=>path.toLowerCase().includes(q)),q);return}
  const files=new Map();
  for(const key of groups[category]){
    if(!key.toLowerCase().includes(q))continue;
    const path=category==='Files'?key:reviewNode(key).path;
    if(!files.has(path))files.set(path,[]);
    files.get(path).push(key);
  }
  if(!files.size)put(rail,'p',q?'No matching changes.':'No changes in this group.','emptyText');
  for(const [path,keys] of files){
    if(category==='Files'){
      fileButton(rail,path,true);continue;
    }
    const group=put(rail,'details','','fileGroup');
    group.open=true;
    const label=put(group,'summary','');label.title=path;
    put(label,'span',filename(path));put(label,'small',String(keys.length));
    reviewCheckbox(label,path);
    for(const key of keys){
      const b=put(group,'button','','changeRow'),kind=changeOf(key);
      b.dataset.key=key;b.title=method(key)+' · '+path+' L'+reviewNode(key).line;
      const mark=put(b,'span',statusMark[kind],'mark '+kind);
      mark.setAttribute('aria-label',changeName[kind]);
      methodText(put(b,'span',''),methodParts(key)[1]);
      b.setAttribute('aria-current',String(key===focusKey));
      b.onclick=()=>choose(key);
    }
  }
}
function remember(){
  historyStack.push({focusKey,focusFile,category,detailTab});
  if(historyStack.length>80)historyStack.shift();
}
function goBack(){
  const prev=historyStack.pop();
  if(!prev)return;
  ({focusKey,focusFile,detailTab}=prev);
  expanded.clear();setCategory(prev.category);renderStory();
}
function choose(key){
  if(!reviewNode(key))return;
  if(key!==focusKey)remember();
  focusKey=key;focusFile=null;expanded.clear();collapseRail();
  const name=reviewNode(key).test?'Tests':'Code';
  if(category!==name||!key.toLowerCase().includes($('findChange').value.toLowerCase().trim()))setCategory(name);
  for(const b of $('changeList').querySelectorAll('[data-key]')){
    b.setAttribute('aria-current',String(b.dataset.key===key));
    if(b.dataset.key===key){b.parentElement.open=true;b.scrollIntoView({block:'nearest'})}
  }
  detailTab='Entry points';
  renderStory();
}
function selectFile(path){
  if(focusFile!==path)remember();
  focusKey=null;focusFile=path;expanded.clear();filterChanges();collapseRail();renderStory();
}
const typeParents=new WeakMap();
function drawConnections(){
  if(!$('modulePane').hidden)return;
  const root=$('typesPane').hidden?$('story'):$('typeDetail');
  const diagram=root.querySelector('.flow'),svg=diagram?.querySelector('svg');
  if(!svg||!diagram||$('walk').hidden)return;
  svg.replaceChildren();
  if(getComputedStyle(diagram).display!=='grid')return;
  const box=diagram.getBoundingClientRect(),center=diagram.querySelector('.currentCard');
  const selected=diagram.querySelector('.twoLevels .linkCard:is(:hover,:focus-visible)');
  const via=typeParents.get(selected)||[];
  for(const el of diagram.querySelectorAll('.linkCard')){
    for(const parent of typeParents.get(el)||[center])drawLink(el,parent);
  }
  function drawLink(el,parent){
    const mid=parent.getBoundingClientRect(),left=el.dataset.dir==='incoming',b=el.getBoundingClientRect();
    const x1=(left?b.right:mid.right)-box.left,x2=(left?mid.left:b.left)-box.left;
    const y1=(left?b:mid).top-box.top+(left?b:mid).height/2;
    const y2=(left?mid:b).top-box.top+(left?mid:b).height/2;
    const m=(x1+x2)/2;
    const traced=selected===el||selected===parent||via.includes(el);
    const stroke=traced?'#e96127':({gained:'#229568',lost:'#d87a82',kept:'#8294a8',unknown:'#b18955'})[el.dataset.kind];
    svgEl(svg,'path',{d:'M'+x1+' '+y1+' C'+m+' '+y1+' '+m+' '+y2+' '+(x2-5)+' '+y2,fill:'none',stroke,'stroke-width':traced?2.5:1.6,'stroke-dasharray':['lost','unknown'].includes(el.dataset.kind)?'4 4':'none'});
    svgEl(svg,'path',{d:'M'+(x2-7)+' '+(y2-3.5)+' l6 3.5 -6 3.5Z',fill:stroke});
  }
}
function addColumn(flow,links,dir){
  const col=put(flow,'div','','flowCol '+dir);
  const incoming=dir==='incoming';
  const title=put(col,'div',incoming?'Called by':'Calls','colTitle');
  put(title,'span',String(links.length));
  const shown=expanded.has(dir)?links:links.slice(0,5);
  for(const {id,kind,lines,via} of shown){
    const maybe=via.length===1&&via[0]==='possible';
    const btn=put(col,'button','','linkCard '+kind);
    btn.dataset.kind=maybe?'unknown':kind;btn.dataset.dir=dir;
    const [owner,name]=methodParts(id);
    const marker=put(btn,'span',kind==='gained'?'+':kind==='lost'?'−':'','linkMark');
    marker.setAttribute('aria-label',kind==='gained'?'Added call':kind==='lost'?'Removed call':'Existing call');
    const copy=put(btn,'span','','linkCopy');
    put(copy,'small',(maybe?'Possible · ':'')+owner);
    methodText(put(copy,'strong',''),name);
    put(btn,'span','›','chev');
    btn.title=(incoming?reviewNode(id)?.path:reviewNode(focusKey).path)+' · '+lines.map(l=>'L'+l).join(', ')+' · '+via.join(', ');
    btn.onclick=()=>choose(id);
  }
  if(!incoming&&!links.length&&reviewNode(focusKey).gaps?.length){
    unresolvedColumn(col,reviewNode(focusKey).gaps);return;
  }
  if(!links.length)put(col,'p',incoming?'No callers in view':'No calls in view','emptyText');
  if(links.length>5){
    const b=put(col,'button',expanded.has(dir)?'Show fewer':'+ '+(links.length-5)+' more','moreLinks');
    b.onclick=()=>{if(expanded.has(dir))expanded.delete(dir);else expanded.add(dir);renderStory()};
  }
}
function focusCard(flow,key,n){
  const center=put(flow,'div','','focusCol'),card=put(center,'div','','currentCard');
  card.id='currentCard';
  const status=report.change_details?.[key]?.change_kind||changeOf(key);
  const [owner,name]=methodParts(key);
  put(card,'small',changeName[status]||status,'changeBadge');
  put(card,'div',owner,'currentOwner');
  const action=put(card,'button','','methodName');
  methodText(action,name);
  const revision=newSide.references?.[key]?'after':'before';
  if(report[revision].references?.[key]){
    action.title='Show references to '+name;
    bindReferences(action,key,revision);
  }else action.disabled=true;
  const foot=put(card,'div','','currentFoot');
  put(foot,'span','L'+n.line+'–'+n.last);
  if(patches.has(n.path))put(foot,'button',report.changes[key]?'View diff ↗':'File diff ↗').onclick=()=>showPatch(n.path,key);
  card.title=n.path;
}
function storyTop(title){
  const row=put($('story'),'div','','storyTop');
  if(historyStack.length)put(row,'button','← Back','textAction').onclick=goBack;
  put(row,'h2',title);
  return row;
}
function renderStory(){
  const story=$('story'),pane=$('focusPane');
  if(!$('walk').hidden&&!$('workspace').hidden){
    if(focusKey)setPlace('change',focusKey);else if(focusFile)setPlace('file',focusFile);
  }
  story.replaceChildren();$('evidence').replaceChildren();pane.scrollTop=0;
  if(matchMedia('(max-width:640px)').matches)$('walk').scrollTop=0;
  $('railToggle').textContent='Browse changes · '+(focusKey?filename(reviewNode(focusKey).path):focusFile?filename(focusFile):'Files');
  if(!focusKey){
    if(!focusFile){
      storyTop('No changes to review');
      put(story,'p','The selected revisions have no changed files or mapped symbols.','emptyText');
      return;
    }
    const row=storyTop(filename(focusFile));
    put(row,'span','','spacer');reviewCheckbox(row,focusFile,true);nextButton(row,focusFile);promptButton(row,()=>filePrompt(focusFile));

    put(story,'p',focusFile,'filePath');
    const hasTypes=fileTypes(story,focusFile);
    const keys=Object.keys(report.changes).filter(k=>reviewNode(k).path===focusFile).sort(reviewSort);
    const note=report.file_notes?.[focusFile];
    if(note)put(story,'p',note,'whyLine');
    else if(!keys.length&&!hasTypes)put(story,'p','No method change was mapped here. Inspect the file for edits to fields, configuration or setup code.','emptyText');
    for(const k of keys)put(story,'button',method(k),'fileMethod').onclick=()=>choose(k);
    reviewLinks(focusFile,keys,null);
    previewDiff($('evidence'),focusFile,null);return;
  }
  const n=reviewNode(focusKey),ins=compareLinks(focusKey,'incoming'),outs=compareLinks(focusKey,'outgoing');
  const row=storyTop(filename(n.path));
  row.querySelector('h2').title=n.path;
  const refs=(newSide.references?.[focusKey]||oldSide.references?.[focusKey]);
  if(refs)bindReferences(put(row,'button',plural(refs.length,'reference'),'refAction'),focusKey,newSide.references?.[focusKey]?'after':'before');
  const links=[...ins,...outs];
  for(const [kind,label] of [['gained','added'],['lost','removed']]){
    const count=links.filter(l=>l.kind===kind).length;
    if(count)put(row,'span',(kind==='gained'?'+ ':'− ')+count+' '+label,'callCount '+kind);
  }
  put(row,'span','','spacer');
  reviewCheckbox(row,n.path,true);if(report.changes[focusKey])nextButton(row,n.path);promptButton(row,()=>symbolPrompt(focusKey));
  const detail=report.change_details?.[focusKey];
  if(detail&&!n.test)put(story,'p',(changeName[detail.change_kind]||detail.change_kind)+' · '+reviewReasons(detail),'whyLine');
  const via=Object.entries(report.indirect_calls?.[focusKey]||{});
  for(const [target,middle] of via.slice(0,3)){
    const note=put(story,'div','','redirectNote');
    put(note,'span','↳','rerouteIcon');
    const copy=put(note,'span','');
    put(copy,'button',methodParts(target)[1]).onclick=()=>choose(target);
    copy.append(' is still reachable through ');
    put(copy,'button',methodParts(middle)[1]).onclick=()=>choose(middle);
    copy.append('.');
  }
  const flow=put(story,'div','','flow');flow.id='flow';
  svgEl(flow,'svg',{id:'connections',width:'100%',height:'100%','aria-hidden':true});
  addColumn(flow,ins,'incoming');focusCard(flow,focusKey,n);addColumn(flow,outs,'outgoing');
  const caption=put(story,'div','','flowCaption');
  const reach=reviewPaths(focusKey);
  pathSelector(caption,reach.paths,n);
  if(!report.changes[focusKey])put(caption,'span','Context · only connections in this review are shown');
  else if(n.unresolved)put(caption,'button',plural(n.unresolved,'unresolved call')+' ↗','textAction').onclick=()=>openMap(focusKey);
  requestAnimationFrame(drawConnections);
  logicView($('evidence'),focusKey);
  if(report.changes[focusKey]&&patches.has(n.path))previewDiff($('evidence'),n.path,focusKey);
  evidenceTabs(n,reach);
  reviewLinks(n.path,[focusKey],n);
}


function renderPath(panel,entry){
  const container=put(panel,'div','','pathSteps');
  if(entry.prior&&entry.status)put(container,'small','Current path');
  entry.steps.forEach((id,i)=>{
    const node=entry.index.s.nodes[id]||entry.index.s.call_targets?.[id];
    const next=entry.steps[i+1];
    const line=next?[...entry.index.outgoing.get(id).get(next).sites][0]:node?.line;
    const b=put(container,'button','','step');
    put(b,'span',String(i+1));
    put(b,'strong',node?.label||method(id));
    put(b,'small',filename(node.path)+' · L'+line);
    b.onclick=()=>choose(id);
    if(next)hopChecks(container,id,next);
  });
  if(entry.steps.some((id,i)=>logicData.hops?.[id]?.[entry.steps[i+1]]))put(container,'p','Checks are read inside each function on this path. A removed check is gone from that place. Other code may still check the same thing.','hopNote');
  if(entry.prior&&entry.status){
    const old=put(panel,'details','','oldPath');
    put(old,'summary','See previous path');renderPath(old,entry.prior);
  }
}
function showEntries(panel,paths){
  if(!paths.length){
    put(panel,'p','No route, screen, job or queue was linked to this method within the search depth. Check callers and unresolved calls in the map.','emptyText');
  }
  for(const e of paths){
    const details=put(panel,'details','','entryRow');
    const label=put(details,'summary','');
    const [tag,...rest]=e.name.split(' ');
    put(label,'span',e.kind==='job'?'JOB':e.kind==='worker'?'QUEUE':tag,'verb '+e.kind);
    put(label,'span',rest.join(' ')||e.name,'entryName');
    if(e.possible){const p=put(label,'small','Possible','entryStatus');p.title='Goes through an interface or an overridable method. Which implementation runs is decided at runtime.'}
    if(e.status)put(label,'small',e.status,'entryStatus');
    put(label,'small',plural(e.steps.length,'step'));
    put(label,'span','›','chev');
    details.ontoggle=()=>{if(details.open&&details.children.length===1)renderPath(details,e)};
  }
}
function evidenceTabs(node,reach){
  const tabs=put($('evidence'),'div','','evidenceTabs'),panel=put($('evidence'),'div','','detailPanel');
  const tests=[...reach.tests].sort(keyOrder);
  const available=[['Entry points',reach.paths.length],['Tests',tests.length],['Review notes',null]];
  if(!reach.paths.length&&detailTab==='Entry points')detailTab=tests.length?'Tests':'Review notes';
  function switchTab(label){
    detailTab=label;panel.replaceChildren();
    for(const tab of tabs.children)tab.setAttribute('aria-pressed',String(tab.dataset.tab===label));
    if(label==='Entry points')showEntries(panel,reach.paths);
    if(label==='Tests'){
      put(panel,'p',tests.length?'Candidate test callers can reach this method directly or through other callers.':'No candidate tests were linked to this method.','emptyText');
      const files=new Map();
      for(const id of tests){
        const test=newSide.test_nodes?.[id]||oldSide.test_nodes?.[id];
        const path=test?.path||id.split('#')[0];
        if(!files.has(path))files.set(path,[]);
        files.get(path).push(test?.label||id);
      }
      for(const [path,names] of files){
        const group=put(panel,'details','','testGroup');
        put(group,'summary',filename(path)+' · '+names.length);
        if(patches.has(path))put(group,'button','File diff ↗','textAction').onclick=()=>showPatch(path);
        for(const name of names)put(group,'div',name);
      }
      if(report.test_commands?.length){put(panel,'h3','Suggested checks for this review');commands(panel)}
    }
    if(label==='Review notes'){
      const d=report.change_details?.[focusKey];
      if(d)put(panel,'p','Review order score '+d.risk+'/100 · '+reachingModules(focusKey).join(', '),'note');
      if(d?.moved_from)put(panel,'p','Previously '+d.moved_from,'note');
      const warnings=(report.boundary_violations||[]).length+(report.new_cycles||[]).length;
      if(warnings)put(panel,'button',plural(warnings,'architecture warning')+' · Open map','textAction').onclick=()=>openMap();
      const issues=newSide.parse_issues.filter(path=>report.changed_files.includes(path));
      put(panel,'p',plural(issues.length,'changed file')+' with parse issues · '+newSide.frontier+' callers beyond the search depth. These are static paths. Conditions and runtime dispatch can change what actually runs.','note');
      if(report.unmapped.length)put(panel,'p','Inspect files without a mapped method change in Files.','note');
      if(node.gaps?.length){
        const gaps=put(panel,'details','','testGroup');
        put(gaps,'summary',plural(node.gaps.length,'unresolved call'));
        for(const [reason,line,name] of node.gaps)put(gaps,'div','L'+line+' · '+name+' · '+reason.replaceAll('_',' '));
      }
      const runs=report.receipts||[];
      put(panel,'h3','Verification for this review');
      if(!runs.length)put(panel,'p','No local test receipts.','note');
      for(const run of runs)put(panel,'p',(run.stale?'Stale':run.status)+' · '+run.command,'note');
    }
  }
  for(const [name,count] of available){
    const b=put(tabs,'button',name);b.dataset.tab=name;
    if(count!==null)put(b,'span',String(count));
    b.onclick=()=>switchTab(name);
  }
  switchTab(detailTab);
}
function setWalk(on){
  $('classPane').hidden=true;$('classTab').classList.remove('on');$('classTab').setAttribute('aria-pressed','false');
  $('typesPane').hidden=true;$('typesTab').classList.remove('on');$('typesTab').setAttribute('aria-pressed','false');
  $('modulePane').hidden=true;$('workspace').hidden=false;
  $('modulesTab').classList.remove('on');$('modulesTab').setAttribute('aria-pressed','false');
  $('walk').hidden=!on;
  for(const el of [$('mapTools'),document.querySelector('main'),document.querySelector('footer')])el.hidden=on;
  $('walkTab').classList.toggle('on',on);$('home').classList.toggle('on',!on);
  $('walkTab').setAttribute('aria-pressed',String(on));$('home').setAttribute('aria-pressed',String(!on));
  if(on){
    if(focusKey)setPlace('change',focusKey);else if(focusFile)setPlace('file',focusFile);
    requestAnimationFrame(drawConnections);
  }
}
function openMap(key){
  setWalk(false);
  mode='map';
  const revision=key&&oldSide.nodes[key]&&!newSide.nodes[key]?'before':Object.keys(newSide.nodes).length?'after':'before';
  show(revision);
  $('resetFilters').click();
  if(key&&graph.nodes[key])jumpTo(key);
}
function toggleRail(open){
  $('railToggle').setAttribute('aria-expanded',String(open));
  $('rail').classList.toggle('browsing',open);
}
function collapseRail(){toggleRail(false)}
function initWalkthrough(){
  $('railToggle').onclick=()=>toggleRail(!$('rail').classList.contains('browsing'));
  fillIntro();
  if(report.quality)qualityPanel(report.quality);
  promptButton($('metrics'),()=>promptTemplate.overview,report.pr_number?'Copy PR prompt':'Copy overview prompt');
  for(const [name,keys] of Object.entries(groups)){
    const b=put($('railTabs'),'button',name);b.dataset.name=name;
    put(b,'span',String(keys.length));b.onclick=()=>setCategory(name);
  }
  $('findChange').oninput=filterChanges;
  $('walkTab').onclick=()=>setWalk(true);
  $('reviewSelected').onclick=()=>{
    const key=selected;
    setWalk(true);if(key)choose(key);
  };
  setCategory(category);setWalk(true);renderStory();
  new ResizeObserver(drawConnections).observe($('story'));
}

function qualityPanel(q){
  const box=put($('intro'),'details','','qualityDrift');
  const killed=q.mutations.filter(m=>m.outcome==='killed').length;
  const survived=q.mutations.filter(m=>m.outcome==='survived').length;
  const label=put(box,'summary','Quality drift · '+(q.added+q.deleted)+' lines of churn');
  if(killed+survived)put(label,'span',' · '+killed+'/'+(killed+survived)+' mutants killed');
  const panel=put(box,'div','','qualityBody');
  put(panel,'p','Lower is better for erosion, verbosity and CRAP1. Erosion tracks the share of complex code. CRAP1 rises with complexity and untested branches.','qualityLegend');
  const percent=x=>x==null?'—':(100*x).toFixed(2)+'%';
  put(panel,'p','Production source · +'+q.added+' / −'+q.deleted+' · net '+(q.added-q.deleted)+' · '+plural(q.python_files,'changed Python file'));
  for(const metric of ['erosion','verbosity']){
    const a=q.before[metric],b=q.after[metric];
    put(panel,'p',(metric==='erosion'?'Erosion':'Verbosity')+' · '+percent(a)+' → '+percent(b)+(a!=null&&b!=null?' ('+((b-a)*100).toFixed(2)+' pp)':''));
  }
  if(q.ranking.length)put(panel,'h3','Changed functions · CRAP1');
  for(const r of q.ranking){
    const id=r.path+'#'+r.function;
    const title=r.path+':'+r.line+' · '+r.function+' · '+(r.crap===null?'CC only '+r.cc:(r.before===null?'':r.before.toFixed(2)+' → ')+r.crap.toFixed(2));
    if(reviewNode(id))put(panel,'button',title,'textAction').onclick=()=>{box.open=false;setWalk(true);choose(id)};
    else put(panel,'p',title);
  }
  put(panel,'h3','Mutation sample');
  if(!q.mutations.length)put(panel,'p','No trials recorded.');
  for(const m of q.mutations)put(panel,'p',m.outcome+' · '+m.path+':'+m.line+' · '+m.function+(m.test?' · '+m.test:''));
}
