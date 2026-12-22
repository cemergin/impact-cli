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
  const meta=put(button,'small','');
  const note=report.file_notes?.[path]||(unmappedPaths.has(path)?'No mapped method':'');
  if(note)put(meta,'span',note,'fileNote');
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
let selectedEdge=null,coverageOn=false,moduleTab=null;
const moduleOrder=(a,b)=>b.files_changed-a.files_changed||b.risk_max-a.risk_max||keyOrder(a.id,b.id);
const edgeState=e=>e.tests!==undefined?'Test calls':e.is_violation?'Rule violation':e.is_new?'New link':e.is_removed?'Removed link':'Existing link';
const edgeOrder=(a,b)=>Number(!!b.is_violation)-Number(!!a.is_violation)||Number(!!(b.is_new||b.is_removed))-Number(!!(a.is_new||a.is_removed))||b.changed_calls-a.changed_calls||b.calls-a.calls||keyOrder(a.source,b.source)||keyOrder(a.target,b.target);

// Longest forward paths in DFS order. Back edges are drawn above the cards.
function moduleColumns(nodes,edges){
  const adj=new Map(nodes.map(n=>[n.id,[]])),rank=new Map(nodes.map(n=>[n.id,0]));
  for(const e of edges)if(e.source!==e.target&&adj.has(e.target))adj.get(e.source)?.push(e.target);
  const visited=new Set(),order=[];
  for(const node of nodes){
    const stack=[[node.id,false]];
    while(stack.length){
      const [id,done]=stack.pop();
      if(done){order.push(id);continue}
      if(visited.has(id))continue;
      visited.add(id);stack.push([id,true]);
      for(const next of adj.get(id))stack.push([next,false]);
    }
  }
  for(const id of order.reverse()){
    visited.delete(id);
    for(const next of adj.get(id))if(visited.has(next))rank.set(next,Math.max(rank.get(next),rank.get(id)+1));
  }
  const cols=[];
  for(const n of nodes)(cols[rank.get(n.id)]??=[]).push(n);
  return cols;
}
function selectModule(id,edge=null){
  moduleId=id;selectedEdge=edge;moduleTab=null;showModules();
}
function moduleCard(parent,n){
  const card=put(parent,'button','','moduleCard');
  card.dataset.module=n.id;
  card.title=n.id+' · '+n.status+' · '+n.files_changed+'/'+n.files_total+' files · '+n.symbols_changed+' symbols · Risk '+n.risk_max;
  card.setAttribute('aria-current',String(n.id===moduleId||selectedEdge?.target===n.id));
  card.onclick=()=>selectModule(n.id);
  const top=put(card,'span','','moduleCardTop');
  put(top,'span',n.status==='added'?'New':n.status,'moduleState '+n.status);
  if(n.manifest)put(top,'small',n.manifest);
  methodText(put(card,'strong',''),n.id);
  const metrics=put(card,'span','','moduleStats');
  put(metrics,'span',n.files_changed+'/'+n.files_total+(n.files_total===1?' file':' files'));
  if(n.symbols_changed)put(metrics,'span',plural(n.symbols_changed,'symbol'));
  if(n.risk_max>=40)put(metrics,'span','Risk '+n.risk_max,'warn');
  if(n.entries_count)put(metrics,'span',n.entries_count+(n.entries_count===1?' entry':' entries'));
  if(n.unmapped_changed)put(metrics,'span',n.unmapped_changed+' unmapped','warn');
  if(n.role==='code'&&n.symbols_changed>n.test_count&&!n.covered_by_tests)put(metrics,'span','No mapped tests','warn');
  return card;
}
let moduleDrawing=null;
const moduleObserver=new ResizeObserver(()=>requestAnimationFrame(drawModuleMap));
function drawModuleMap(){
  if(!moduleDrawing||$('modulePane').hidden)return;
  const {grid,svg,buttons,links}=moduleDrawing;
  if(!grid.clientWidth||grid.classList.contains('dense')||matchMedia('(max-width:640px)').matches)return;
  svg.replaceChildren();
  const box=grid.getBoundingClientRect(),positions=new Map();
  for(const [id,btn] of buttons)positions.set(id,btn.getBoundingClientRect());
  const occupied=[];
  let lane=0;
  for(const [edge,pill] of links){
    const a=positions.get(edge.source),b=positions.get(edge.target);
    if(!a||!b)continue;
    const direct=b.left>a.right&&b.left-a.right<120;
    let d,x,y,arrow;
    if(direct){
      const left=a.right-box.left,right=b.left-box.left,ay=a.top+a.height/2-box.top,by=b.top+b.height/2-box.top;
      x=(left+right)/2;y=(ay+by)/2;
      d='M'+left+' '+ay+' C'+x+' '+ay+' '+x+' '+by+' '+(right-4)+' '+by;
      arrow='M'+(right-8)+' '+(by-4)+' l6 4 -6 4';
    }else{
      const forward=b.left>a.left,sign=forward?1:-1;
      const ax=(forward?a.right:a.left)-box.left,bx=(forward?b.left:b.right)-box.left;
      const ay=a.top+a.height*.32-box.top,by=b.top+b.height*.32-box.top;
      const offset=sign*(9+lane%3*5);
      x=(ax+bx)/2;y=18+lane++*24;
      d='M'+ax+' '+ay+' h'+offset+' V'+y+' H'+(bx-offset)+' V'+by+' H'+(bx-4*sign);
      arrow='M'+(bx-7*sign)+' '+(by-3)+' l'+(5*sign)+' 3 '+(-5*sign)+' 3';
    }
    const stroke=edge===selectedEdge?'#5546d9':edge.tests!==undefined?'#8c82f0':edge.is_violation?'#c54752':edge.is_removed?'#d87a82':edge.is_new?'#31a57a':'#9ca7ba';
    svgEl(svg,'path',{d,stroke,fill:'none','stroke-width':edge===selectedEdge?3:1.8,'stroke-dasharray':edge.is_removed||edge.tests!==undefined?'5 4':'none'});
    svgEl(svg,'path',{d:arrow,stroke,fill:'none','stroke-width':2});
    while(occupied.some(([u,v])=>Math.abs(u-x)<49&&Math.abs(v-y)<23))y+=26;
    occupied.push([x,y]);
    pill.style.left=x+'px';pill.style.top=y+'px';
  }
}

function architecture(parent,g,nodes){
  const head=put(parent,'div','','storyTop');
  put(head,'h2','Module dependencies');
  const count=put(head,'small','');
  put(head,'span','','spacer');
  if(g.test_edges.length){
    const label=put(head,'label','','coverageToggle'),box=put(label,'input','');
    box.type='checkbox';box.checked=coverageOn;label.append('Show test coverage');
    box.onchange=()=>{coverageOn=box.checked;selectedEdge=null;showModules()};
  }
  const visible=nodes.filter(n=>n.role==='code'||coverageOn&&n.role==='tests');
  const ids=new Set(visible.map(n=>n.id));
  const edges=(coverageOn?g.edges.concat(g.test_edges):g.edges).filter(e=>ids.has(e.source)&&ids.has(e.target));
  count.textContent=plural(edges.length,'link');
  const linked=new Set(edges.flatMap(e=>[e.source,e.target]));
  const compact=visible.length>4&&edges.length>0;
  const standalone=compact?visible.filter(n=>!linked.has(n.id)):[];
  const cols=moduleColumns(compact?visible.filter(n=>linked.has(n.id)):visible,edges);
  const scroller=put(parent,'div','','architecture');
  const grid=put(scroller,'div','','moduleGraph'+(edges.length?'':' isolated'));
  if(compact)grid.classList.add('compactModules');
  const svg=svgEl(grid,'svg',{class:'moduleLines',width:'100%',height:'100%','aria-hidden':true});
  const buttons=new Map(),links=[];
  for(const col of cols){
    const container=edges.length?put(grid,'div','','moduleColumn'):grid;
    for(const n of col)buttons.set(n.id,moduleCard(container,n));
  }
  const layer=edges.length?put(grid,'div','','edgeLayer'):null;
  const ranks=new Map();
  cols.forEach((col,i)=>col.forEach(n=>ranks.set(n.id,i)));
  const indirect=edges.filter(e=>ranks.get(e.target)!==ranks.get(e.source)+1).length;
  grid.style.setProperty('--tracks',Math.max(0,indirect-1)*24+'px');
  for(const edge of edges){
    const type=edge.tests!==undefined?'coverage':edge.is_violation?'violation':edge.is_new?'new':edge.is_removed?'removed':'existing';
    const pill=put(layer,'button','','edgePill '+type);
    const name=edge.source+' → '+edge.target;
    put(pill,'span',name+' · ','edgeName');
    pill.append((edge.is_violation?'! ':edge.is_new?'+':edge.is_removed?'−':'')+edge.calls);
    pill.title=name+' · '+plural(edge.calls,'call')+' · '+edgeState(edge);
    pill.setAttribute('aria-label',pill.title);
    pill.setAttribute('aria-pressed',String(selectedEdge===edge));
    pill.onclick=()=>selectModule(edge.source,edge);
    links.push([edge,pill]);
  }
  if(edges.length){
    grid.classList.toggle('dense',edges.length>18||visible.length>24||indirect>8);
    if(standalone.length){
      const tray=put(scroller,'div','','isolates');
      put(tray,'small','No cross-module calls');
      for(const n of standalone){
        const b=put(tray,'button',n.id,'textAction');
        b.setAttribute('aria-current',String(n.id===moduleId));
        b.onclick=()=>selectModule(n.id);
      }
    }
    moduleDrawing={grid,svg,buttons,links};moduleObserver.observe(grid);
    requestAnimationFrame(drawModuleMap);
    put(parent,'p','Select a call count to inspect the link. Green shows new links, red shows rule violations.'+(coverageOn?' Dashed purple lines show static test calls.':''),'mapHint');
  }
}

function showModules(){
  moduleObserver.disconnect();moduleDrawing=null;
  const g=structure.module_graph[moduleSide],nodes=g.nodes.slice().sort(moduleOrder);
  const active=nodes.find(n=>n.id===moduleId)||nodes.find(n=>n.role==='code')||nodes[0];
  moduleId=active?.id;
  const list=$('moduleList'),pane=$('moduleDetail');
  const scroll=pane.querySelector('.architecture')?.scrollLeft||0;
  list.replaceChildren();pane.replaceChildren();pane.scrollTop=0;
  for(const b of $('moduleSides').children)b.setAttribute('aria-pressed',String(b.dataset.side===moduleSide));
  const q=$('moduleSearch').value.toLowerCase().trim();
  for(const [role,label] of [['code','Code modules'],['tests','Tests'],['support','Docs & config']]){
    const group=nodes.filter(n=>n.role===role&&n.id.toLowerCase().includes(q));
    if(!group.length)continue;
    put(list,'h3',label+' · '+group.length);
    for(const n of group){
      const b=put(list,'button','','moduleRow');
      b.setAttribute('aria-current',String(n===active));
      put(b,'strong',n.id);
      put(b,'small',n.status==='added'?'+ New':n.status==='removed'?'Removed':n.risk_max>=40?'R'+n.risk_max:plural(n.files_changed,'file'));
      b.onclick=()=>selectModule(n.id);
    }
  }
  if(!list.children.length)put(list,'p','No matching modules.','emptyText');
  if(!active){put(pane,'p','No modules in this revision.','emptyText');return}
  if(active.role==='code'||selectedEdge||(coverageOn&&active.role==='tests')){
    architecture(pane,g,nodes);
    const view=pane.querySelector('.architecture');
    view.scrollLeft=scroll;
    const current=view.querySelector('.moduleCard[aria-current=true]');
    if(current&&view.scrollWidth>view.clientWidth){
      const left=current.getBoundingClientRect().left-view.getBoundingClientRect().left;
      if(left<0||left+current.offsetWidth>view.clientWidth)view.scrollLeft+=left-(view.clientWidth-current.offsetWidth)/2;
    }
  }
  const inspector=put(pane,'section','','moduleInspector');
  if(selectedEdge){
    const head=put(inspector,'div','','storyTop');
    put(head,'h2',(selectedEdge.tests!==undefined?'Test calls':'Boundary calls')+' · '+selectedEdge.source+' → '+selectedEdge.target);
    put(head,'span','','spacer');
    promptButton(head,()=>modulePrompt(active,selectedEdge));
    put(head,'button','Clear edge','textAction').onclick=()=>selectModule(active.id);
    boundarySites(inspector,selectedEdge);
    if(inspector.getBoundingClientRect().top>innerHeight-145)inspector.scrollIntoView({block:'start'});
    return;
  }
  inspectModule(inspector,active,g);
}
function moduleJump(parent,key){
  const n=reviewNode(key);
  if(!n){put(parent,'span',key);return}
  const b=put(parent,'button',filename(n.path)+' · '+n.label,'siteLink');
  b.title=key;
  b.onclick=()=>{setWalk(true);choose(key)};
}
function boundarySites(parent,edge){
  const desc=plural(edge.calls,'call')+' · '+edgeState(edge);
  if(edge.tests!==undefined){
    put(parent,'p',desc+' · '+plural(edge.tests,'distinct test caller')+'. Static calls do not measure executed lines.','note');
    put(parent,'button','Explore '+edge.target+' ↗','textAction').onclick=()=>selectModule(edge.target);
    commands(parent);return;
  }
  if(parent.tagName!=='DETAILS'||edge.calls>edge.sites.length)put(parent,'p',desc+' · '+edge.changed_calls+' involving changed symbols'+(edge.calls>edge.sites.length?' · Showing '+edge.sites.length+' prioritized sites':''),'note');
  for(const [a,b,line,kind] of edge.sites){
    const row=put(parent,'div','','boundarySite');
    moduleJump(row,a);put(row,'span','→');moduleJump(row,b);
    put(row,'small','L'+line+' · '+kind);
  }
}
function folderSummary(parent,paths,all){
  const tree=structure[moduleSide],dirs=new Set();
  for(const path of paths){
    const parts=path.split('/');parts.pop();
    while(parts.length){dirs.add(parts.join('/'));parts.pop()}
  }
  function draw(el,node,prefix){
    for(const child of node.children){
      if(!all&&!dirs.has(child.path))continue;
      const box=put(el,'details','','folderSummary');
      box.open=true;
      const title=put(box,'summary',child.path.slice(prefix.length)+'/');
      put(title,'small',child.files_changed+'/'+child.files_total+' changed · '+(child.files_total-child.files_changed)+' untouched');
      draw(box,child,child.path+'/');
    }
  }
  const panel=put(parent,'details','','folderTotals');
  panel.open=all;
  put(panel,'summary','Folder breakdown · repository totals');
  draw(panel,tree,'');
  if(panel.children.length===1)put(panel,'p',tree.files_changed+'/'+tree.files_total+' files changed in this revision.','note');
}
function inspectModule(parent,n,g){
  const head=put(parent,'div','','storyTop');
  put(head,'h2',n.id);
  put(head,'span',n.role==='support'?'Support folder':n.role==='tests'?'Tests':n.status,'moduleState '+n.status);
  put(head,'span','','spacer');
  promptButton(head,()=>modulePrompt(n));
  const sideGraph=report[moduleSide];
  const keys=Object.keys(sideGraph.nodes).filter(k=>sideGraph.nodes[k].structure_module===n.id);
  if(keys.some(k=>!sideGraph.nodes[k].test))put(head,'button','Open in call map ↗','textAction').onclick=()=>openModuleMap(n.id);
  const paths=Object.keys(structure.files[moduleSide]).filter(p=>structure.files[moduleSide][p]===n.id).sort(keyOrder);
  const files=()=>{if(paths.length)renderFiles(put(parent,'div','','moduleFiles'),paths,'');else put(parent,'p','No files changed in this module.','note')};
  if(n.role==='support'){
    put(parent,'p',plural(paths.length,'changed file')+' · Non-code content stays in your checkout.','note');files();return;
  }
  if(n.role==='tests'){
    if(!coverageOn&&g.test_edges.length)put(parent,'button','Show test coverage','textAction').onclick=()=>{coverageOn=true;showModules()};
    put(parent,'h3','Production modules called by tests');
    for(const edge of g.test_edges.filter(e=>e.source===n.id)){
      put(parent,'button',edge.target+' · '+plural(edge.calls,'call')+' ↗','textAction').onclick=()=>selectModule(edge.target);
    }
    if(!g.test_edges.some(e=>e.source===n.id))put(parent,'p','No direct production calls resolved.','note');
    files();
    if(report.test_commands?.length){put(parent,'h3','Suggested test commands');commands(parent)}
    return;
  }
  put(parent,'p',[n.manifest,n.files_changed+'/'+n.files_total+' files changed','Risk '+n.risk_max+'/100',n.entries_count+' entry points',plural(n.covered_by_tests,'candidate test')].filter(Boolean).join(' · '),'note');
  const links=g.edges.filter(e=>e.source===n.id||e.target===n.id).sort(edgeOrder);
  const edits=keys.filter(k=>Object.hasOwn(report.changes,k)).sort(reviewSort);
  const entries=sideGraph.entries.filter(e=>sideGraph.nodes[e.path[0]].structure_module===n.id);
  const tabs=put(parent,'div','','evidenceTabs'),body=put(parent,'div','','moduleBody');
  function showTab(name){
    moduleTab=name;body.replaceChildren();
    for(const b of tabs.children)b.setAttribute('aria-pressed',String(name===b.dataset.name));
    if(name==='Files'){
      folderSummary(body,paths,!g.edges.length);
      if(paths.length)renderFiles(put(body,'div','','moduleFiles'),paths,'');
      else put(body,'p','No files changed in this module.','note');
    }else if(name==='Key changes'){
      for(const e of entries){
        const b=put(body,'button',e.name+' ↗','entryLink');
        b.onclick=()=>{setWalk(true);choose(e.path[0])};
      }
      for(const key of edits){
        const row=put(body,'div','','keyChange');
        moduleJump(row,key);
        put(row,'small',(changeName[sideGraph.nodes[key].change_kind]||changeOf(key))+' · Risk '+(sideGraph.nodes[key].risk||0));
      }
    }else for(const e of links){
      const panel=put(body,'details','','boundaryGroup');
      panel.open=e.is_new||e.is_violation||e.is_removed;
      const title=put(panel,'summary',e.source+' → '+e.target);
      put(title,'small',plural(e.calls,'call')+' · '+edgeState(e));
      boundarySites(panel,e);
    }
  }
  for(const [name,count] of [['Boundary calls',links.length],['Key changes',edits.length+entries.length],['Files',paths.length]]){
    const b=put(tabs,'button',name);b.dataset.name=name;put(b,'span',String(count));
    b.disabled=!count&&name!=='Files';b.onclick=()=>showTab(name);
  }
  showTab(moduleTab||(links.length?'Boundary calls':'Files'));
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
    b.dataset.side=revision;b.onclick=()=>{moduleSide=revision;selectModule(moduleId)};
  }
  $('moduleSearch').oninput=showModules;

}

function openReviewModule(id,revision){
  moduleSide=revision;moduleId=id;selectedEdge=null;moduleTab=null;
  $('moduleSearch').value='';
  openModules();
  $('moduleList').querySelector('[aria-current=true]')?.scrollIntoView({block:'nearest'});
}
