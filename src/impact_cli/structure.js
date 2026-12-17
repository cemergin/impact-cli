// Folder navigation always includes every changed path, even when the report
// prunes untouched subtrees or a file has no symbol in the call graph.
const structure=report.structure,unmappedPaths=new Set(report.unmapped);
const closedFolders=new Set();
let treeMode=true,moduleSide='after',moduleId=null;
function fileButton(parent,path,flat=false){
  const row=put(parent,'div','','reviewRow');
  const button=put(row,'button','','fileRow');
  reviewCheckbox(row,path);
  button.title=path;button.setAttribute('aria-current',String(focusFile===path));
  put(button,'strong',filename(path));
  const meta=put(button,'small',unmappedPaths.has(path)?'No mapped method':'');
  if(patches.has(path))diffCounts(meta,patches.get(path));
  const paths=structure?.files;
  if(paths&&Object.hasOwn(paths.before,path)&&!Object.hasOwn(paths.after,path))put(meta,'span','Removed','del');
  if(paths&&Object.hasOwn(paths.after,path)&&!Object.hasOwn(paths.before,path))put(meta,'span','Added','ins');
  if(flat)put(button,'small',path.split('/').slice(0,-1).join('/'));
  button.onclick=()=>{
    if(!$('modulePane').hidden){setWalk(true);setCategory('Files')}
    selectFile(path);
  };
}
function renderFiles(parent,paths,query){
  if(!paths.length){put(parent,'p','No matching files.','emptyText');return}
  const folder=()=>({dirs:new Map(),files:[],count:0});
  const root=folder();
  for(const path of paths){
    let node=root;
    for(const part of path.split('/').slice(0,-1)){
      if(!node.dirs.has(part))node.dirs.set(part,folder());
      node=node.dirs.get(part);node.count++;
    }
    node.files.push(path);
  }
  function draw(el,node,prefix){
    for(let [name,child] of node.dirs){
      while(!child.files.length&&child.dirs.size===1){
        const [part,next]=child.dirs.entries().next().value;
        name+='/'+part;child=next;
      }
      const path=prefix+name+'/';
      const branch=put(el,'details','','treeBranch');
      branch.open=!!query||!closedFolders.has(path);
      const label=put(branch,'summary','');
      label.title=path;
      put(label,'span',name);put(label,'small',String(child.count));
      branch.ontoggle=()=>{
        if(!branch.isConnected||query)return;
        if(branch.open)closedFolders.delete(path);else closedFolders.add(path);
      };
      draw(put(branch,'div','','treeChildren'),child,path);
    }
    for(const path of node.files)fileButton(el,path);
  }
  draw(parent,root,'');
}
function openModules(){
  setWalk(true);
  $('workspace').hidden=true;$('modulePane').hidden=false;
  $('walkTab').classList.remove('on');$('walkTab').setAttribute('aria-pressed','false');
  $('modulesTab').classList.add('on');$('modulesTab').setAttribute('aria-pressed','true');
  showModules();
}
function showModules(){
  const graph=structure.module_graph[moduleSide];
  const nodes=graph.nodes.slice().sort((a,b)=>b.files_changed-a.files_changed||b.symbols_changed-a.symbols_changed||keyOrder(a.id,b.id));
  const active=nodes.find(n=>n.id===moduleId)||nodes[0];
  moduleId=active?.id;
  const list=$('moduleList'),pane=$('moduleDetail');
  list.replaceChildren();pane.replaceChildren();pane.scrollTop=0;
  for(const b of $('moduleSides').children)b.setAttribute('aria-pressed',String(b.dataset.side===moduleSide));
  const q=$('moduleSearch').value.toLowerCase().trim();
  const select=id=>{moduleId=id;$('moduleSearch').value='';showModules()};
  let section='';
  for(const n of nodes){
    if(!n.id.toLowerCase().includes(q))continue;
    const title=n.files_changed?'Changed':'Other modules';
    if(section!==title){section=title;put(list,'h3',title)}
    const b=put(list,'button','','moduleRow');
    b.setAttribute('aria-current',String(n===active));
    put(b,'strong',n.id);
    put(b,'small',n.files_changed?plural(n.files_changed,'file')+' · '+n.status:n.kind);
    b.onclick=()=>select(n.id);
  }
  if(!list.children.length)put(list,'p','No matching modules.','emptyText');
  if(!active||!report.changed_files.length){
    put(pane,'p','No module changes in this revision.','emptyText');return;
  }
  const head=put(pane,'div','','storyTop');
  put(head,'h2','Module dependencies');
  put(head,'span','','spacer');
  const present=Object.values(report[moduleSide].nodes).some(n=>n.structure_module===active.id&&!n.test);
  if(present)put(head,'button','Open in call map ↗','textAction').onclick=()=>openModuleMap(active.id);
  const flow=put(pane,'div','','flow');
  svgEl(flow,'svg',{class:'moduleLines',width:'100%',height:'100%','aria-hidden':true});
  function neighbors(incoming){
    const dir=incoming?'incoming':'outgoing',key=incoming?'source':'target';
    const links=graph.edges.filter(e=>e[incoming?'target':'source']===active.id)
      .sort((a,b)=>Number(b.is_violation)-Number(a.is_violation)||Number(b.is_new||b.is_removed)-Number(a.is_new||a.is_removed)||Number(b.in_slice)-Number(a.in_slice)||b.calls-a.calls);
    const col=put(flow,'div','','flowCol');
    const title=put(col,'div',incoming?'Called by':'Calls','colTitle');
    put(title,'span',String(links.length));
    if(!links.length)put(col,'p','No resolved calls','emptyText');
    function add(e){
      const kind=e.is_removed||e.is_violation?'lost':e.is_new?'gained':'kept';
      const btn=put(col,'button','','linkCard '+kind);
      btn.dataset.dir=dir;btn.dataset.kind=kind;
      const copy=put(btn,'span','','linkCopy');
      put(copy,'small',plural(e.calls,'call')+(e.is_violation?' · Rule violation':e.is_new?' · New link':e.is_removed?' · Removed link':e.in_slice?' · In view':' · Repository'));
      put(copy,'strong',e[key]);put(btn,'span','›','chev');
      btn.onclick=()=>select(e[key]);
    }
    links.slice(0,5).forEach(add);
    if(links.length>5){
      const more=put(col,'button','Show '+(links.length-5)+' more','moreLinks');
      more.onclick=()=>{more.remove();links.slice(5).forEach(add);drawConnections()};
    }
  }
  neighbors(true);
  const card=put(put(flow,'div','','focusCol'),'div','','currentCard');
  put(card,'small',active.status,'changeBadge');
  put(card,'div',active.manifest||active.kind,'currentOwner');
  put(card,'strong',active.id);
  put(card,'div',plural(active.files_changed,'changed file')+' · '+plural(active.symbols_changed,'symbol'),'currentFoot');
  neighbors(false);
  put(pane,'p','Arrows count resolved production calls across this revision. Select a module to follow its dependencies.','note');
  const paths=Object.keys(structure.files[moduleSide]).filter(p=>structure.files[moduleSide][p]===active.id).sort(keyOrder);
  if(paths.length){
    put(pane,'h3','Changed files · '+paths.length);
    renderFiles(put(pane,'div','','moduleFiles'),paths,'');
  }
  requestAnimationFrame(drawConnections);
}
function openModuleMap(name){
  setWalk(false);mode='map';show(moduleSide);$('resetFilters').click();
  const select=filters.get('Module');
  select.value=name;select.onchange();
  const matches=[...cards.values()].filter(c=>graph.nodes[c.key].structure_module===name);
  if(!matches.length)return;
  const cols=new Set(matches.map(c=>c.col));
  for(const i of cols)foldedLevels[side].delete(i);
  arrangeMap();
  const xs=matches.map(c=>c.x),ys=matches.map(c=>c.y);
  const left=Math.min(...xs),right=Math.max(...xs)+cardWidth,top=Math.min(...ys)-52,bottom=Math.max(...ys)+52;
  zoom=Math.min(1.12,canvas.clientWidth/(right-left+60),canvas.clientHeight/(bottom-top+60));
  moveTo((left+right)/2,(top+bottom)/2);
}
function initStructure(){
  for(const name of ['Tree','Flat']){
    const b=put($('fileModes'),'button',name);
    b.setAttribute('aria-pressed',String(name==='Tree'));
    b.onclick=()=>{
      treeMode=name==='Tree';
      for(const el of $('fileModes').children)el.setAttribute('aria-pressed',String(el===b));
      filterChanges();
    };
  }
  if(!structure)return;
  $('modulesTab').hidden=false;$('modulesTab').onclick=openModules;
  const c=structure.containment;
  const text=({'contained':'Contained','multi-folder':'Multi-folder','cross-module':'Cross-module','no-production-code':'No production changes'})[c.scope];
  const scope=put($('metrics'),'button',text+(c.touched_modules.length?' · '+plural(c.touched_modules.length,'module'):'')+' ↗','scopeTag');
  scope.onclick=openModules;
  for(const revision of ['before','after']){
    const b=put($('moduleSides'),'button',revision==='after'?'After':'Before');
    b.dataset.side=revision;b.onclick=()=>{moduleSide=revision;showModules()};
  }
  $('moduleSearch').oninput=showModules;
  new ResizeObserver(drawConnections).observe($('moduleDetail'));
}
