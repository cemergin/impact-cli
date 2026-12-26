// Source excerpts stay inside this HTML. The report contains locations only.
const sitePreviews=/*SITE_PREVIEWS*/;
// Keep a declaration accessible when the hunk starts inside a long method.
function previewDeclaration(preview,path,key,rows){
  const after=report.after.references?.[key]!==undefined;
  const revision=after?'after':'before',field=after?'next':'old';
  const defs=report[revision].definitions?.[path]||{};
  const line=Number(Object.keys(defs).find(l=>defs[l].some(d=>d[3]===key)));
  const first=rows.find(r=>r[field]!=null)?.[field];
  if(!line||!first||first<=line)return;
  const snippet=sitePreviews[revision]?.[path]?.[line];
  if(!snippet)return;
  const value=' '+snippet[1][line-snippet[0]];
  const row=codeLine(preview,path,{op:' ',old:after?null:line,next:after?line:null,value},true);
  row.classList.add('declarationContext');
  row.title='Declaration in '+revision+' revision';
  if(line+1<first)row.querySelector('.source').append('  …');
}
// A popover belongs to the invoking surface, including the modal diff viewer.
const refPopover=$('refPopover');
let refAnchor=null;
function bindReferences(button,key,revision){
  button.setAttribute('aria-haspopup','dialog');
  button.setAttribute('aria-controls','refPopover');
  button.setAttribute('aria-expanded','false');
  button.onclick=()=>{
    if(refAnchor===button){closeReferences();return}
    closeReferences();
    refAnchor=button;button.setAttribute('aria-expanded','true');
    (dialog.open?dialog:document.body).append(refPopover);
    showReferences(key,revision);
  };
}
function closeReferences(restore=false){
  if(!refAnchor)return;
  const anchor=refAnchor;refAnchor=null;
  anchor.setAttribute('aria-expanded','false');
  refPopover.hidden=true;
  if(restore)anchor.focus({preventScroll:true});
}
function placeReferences(){
  if(!refAnchor)return;
  const r=refAnchor.getBoundingClientRect(),box=refPopover;
  const below=innerHeight-r.bottom-16,above=r.top-16;
  box.style.maxHeight=Math.min(370,Math.max(below,above))+'px';
  box.style.left=Math.max(8,Math.min(r.left,innerWidth-box.offsetWidth-8))+'px';
  box.style.top=(box.offsetHeight>below&&above>below?r.top-box.offsetHeight-7:r.bottom+7)+'px';
}
function showReferences(key,revision){
  const panel=refPopover;
  panel.replaceChildren();
  const sites=[...(report[revision].references?.[key]||[])];
  sites.sort((a,b)=>Number(!!report.changes[b.caller])-Number(!!report.changes[a.caller])||Number(a.test)-Number(b.test));
  const bar=put(panel,'div','','refBar');
  put(bar,'strong','References');
  const sides=put(bar,'div','','segment');
  for(const side of ['before','after']){
    const refs=report[side].references?.[key];
    if(!refs)continue;
    const button=put(sides,'button',(side==='after'?'After':'Before')+'  '+refs.length);
    button.setAttribute('aria-pressed',String(revision===side));
    button.onclick=()=>showReferences(key,side);
  }
  const close=put(bar,'button','✕','refClose');
  close.setAttribute('aria-label','Close references');
  close.onclick=()=>closeReferences(true);
  const search=sites.length>5?put(panel,'input',''):null;
  const list=put(panel,'div','','refList');
  function filter(){
    list.replaceChildren();
    const query=search?.value.toLowerCase().trim()||'';
    for(const site of sites){
      if(!(site.label+' '+site.path+' '+site.line).toLowerCase().includes(query))continue;
      const row=put(list,'button','','refRow');
      const text=put(row,'span','');
      const owner=site.label.lastIndexOf('.');
      put(text,'strong',site.label.slice(owner+1));
      put(text,'small',filename(site.path)+' · L'+site.line+(site.test?' · Test':''));
      const changed=report.changes[site.caller];
      put(row,'span',changed?(changeName[changed]||changed):'Source',changed?'refChange':'refSource');
      put(row,'span','›','chev');
      row.title=site.label+' · '+site.path+' · L'+site.line;
      row.onclick=()=>openCaller(key,revision,site);
    }
    if(!list.children.length)put(list,'p',sites.length?'No matching callers.':'No direct callers resolved in this revision.','note');
    placeReferences();
  }
  if(search){
    search.type='search';search.placeholder='Filter callers…';search.setAttribute('aria-label','Filter callers');
    search.oninput=filter;
  }
  panel.hidden=false;filter();
  (search||list.querySelector('button')||close).focus({preventScroll:true});
}
function openCaller(key,revision,site){
  closeReferences();
  const patch=patches.get(site.path);
  if(patch?.hunks?.length){
    const field=revision==='after'?'next':'old';
    const visible=patch.hunks.some(h=>{
      for(const row of patchRows(h))if(row[field]===site.line)return true;
      return false;
    });
    if(visible||report.changes[site.caller]){
      showPatch(site.path,site.caller);
      if(visible)revealLine(revision,site.line);
      return;
    }
  }
  // An unchanged caller may be outside every hunk or beyond the graph depth.
  if(dialog.open)dialog.close();
  setWalk(true);
  if(reviewNode(site.caller))choose(site.caller);
  const pane=$('evidence');
  pane.querySelector('.callerSource')?.remove();
  const section=put(pane,'section','','callerSource');
  pane.prepend(section);
  const bar=put(section,'div','','siteActions');
  put(bar,'strong',site.label+' · L'+site.line);
  if(reviewNode(key))put(bar,'button','Back to '+methodParts(key)[1],'textAction').onclick=()=>{
    if(historyStack.at(-1)?.focusKey===key)goBack();else choose(key);
  };
  const sha=revision==='after'?report.head:report.base;
  if(report.project&&/^[a-f0-9]{40,64}$/.test(sha)){
    const a=put(bar,'a','View on GitHub ↗');
    a.href='https://github.com/'+report.project+'/blob/'+sha+'/'+site.path.split('/').map(encodeURIComponent).join('/')+'#L'+site.line;
    a.target='_blank';a.rel='noopener noreferrer';
  }
  put(section,'div',site.path+' · '+revision,'sitePath');
  const snippet=sitePreviews[revision]?.[site.path]?.[site.line];
  if(snippet){
    const [first,lines]=snippet;
    const code=put(section,'div','','siteCode');
    lines.forEach((value,i)=>{
      const row=put(code,'div','',first+i===site.line?'targetLine':'');
      put(row,'span',String(first+i),'gutter');
      put(row,'code',value);
    });
  }else put(section,'p','Source outside the preview budget. Use the file and line above.','note');
  section.tabIndex=-1;section.focus({preventScroll:true});
  section.scrollIntoView({block:'nearest'});
}
function revealLine(revision,number){
  const line=$('code').querySelector('[data-'+revision+'="'+number+'"]');
  if(!line)return;
  line.classList.add('targetLine');
  line.scrollIntoView({block:'center'});
  const index=hunkAnchors.findLastIndex(h=>h.compareDocumentPosition(line)&Node.DOCUMENT_POSITION_FOLLOWING);
  if(index>=0){hunkIndex=index;$('hunkCount').textContent=(index+1)+' / '+hunkAnchors.length}
}

function pathSelector(caption,paths,n){
  if(!paths.length){put(caption,'span',moduleLabel(n)+' / '+filename(n.path)).title=n.path;return}
  const group=put(caption,'div','','pathSelect');
  const toggle=put(group,'button',plural(paths.length,'entry path'),'traceToggle');
  const select=put(group,'select','');
  const count=put(group,'span','','hopCount');
  select.setAttribute('aria-label','Select entry path');
  paths.forEach((entry,i)=>put(select,'option',entry.name+(entry.status?' · '+entry.status:'')).value=String(i));
  const trail=put($('story'),'div','','traceStrip');trail.hidden=true;
  function draw(open){
    toggle.setAttribute('aria-expanded',String(open));
    trail.hidden=!open;trail.replaceChildren();
    const entry=paths[Number(select.value)],changed=hopChanges(entry.steps);
    count.textContent=changed?plural(changed,'check')+' changed on this path':'';
    if(!open)return;
    renderPath(trail,entry);
  }
  select.onchange=()=>draw(true);
  toggle.onclick=()=>draw(trail.hidden);
  const first=paths.findIndex(p=>hopChanges(p.steps)>0);
  if(first>0)select.value=String(first);
  draw(first>=0);
}
function unresolvedColumn(col,gaps){
  const revision=report.after.nodes[focusKey]?'after':'before';
  const node=reviewNode(focusKey);
  const graph=typeGraph?.[revision];
  const constructors=graph?.edges.filter(([a,,kind])=>kind==='constructs'&&graph.nodes[a].path===node.path)||[];
  col.firstChild.textContent='Other references · '+gaps.length;
  for(const [reason,line,name] of gaps.slice(0,3)){
    const matches=constructors.filter(([,b,,at])=>at===line&&graph.nodes[b].name===name);
    if(matches.length===1){
      const id=matches[0][1];
      const b=put(col,'button','','linkCard');
      b.dataset.dir='outgoing';b.dataset.kind='kept';
      const copy=put(b,'span','','linkCopy');
      put(copy,'small','L'+line+' · '+graph.nodes[id].kind+' · Types ↗');
      put(copy,'strong',name);
      b.onclick=()=>openTypes(id,revision);
      continue;
    }
    const row=put(col,'button','','linkCard unknown');
    row.dataset.dir='outgoing';row.dataset.kind='unknown';
    put(row,'span','?','linkMark');
    const copy=put(row,'span','','linkCopy');
    put(copy,'small','L'+line+' · '+reason.replaceAll('_',' '));
    put(copy,'strong',name);
    row.title='No resolved target. Inspect review notes.';
    row.onclick=()=>{
      const tab=$('evidence').querySelector('[data-tab="Review notes"]');
      tab?.click();
      const gaps=$('evidence').querySelector('.detailPanel details');
      if(gaps)gaps.open=true;
      tab?.scrollIntoView({block:'start'});
    };
  }
}
function initNavigation(){
  document.addEventListener('pointerdown',e=>{
    if(refAnchor&&!refPopover.contains(e.target)&&!refAnchor.contains(e.target))closeReferences();
  },true);
  document.addEventListener('focusin',e=>{
    if(refAnchor&&!refPopover.contains(e.target)&&!refAnchor.contains(e.target))closeReferences();
  });
  document.addEventListener('scroll',e=>{
    if(refAnchor&&!refPopover.contains(e.target))closeReferences();
  },true);
  window.addEventListener('resize',()=>closeReferences());
  dialog.addEventListener('close',()=>closeReferences());
  refPopover.onkeydown=e=>{
    if(e.key==='Escape'){
      e.preventDefault();e.stopPropagation();closeReferences(true);return;
    }
    const rows=[...refPopover.querySelectorAll('.refRow')];
    if(!rows.length)return;
    if(e.key==='Enter'&&e.target.tagName==='INPUT'){e.preventDefault();rows[0].click();return}
    if(!['ArrowDown','ArrowUp'].includes(e.key))return;
    e.preventDefault();
    const index=rows.indexOf(document.activeElement);
    rows[e.key==='ArrowDown'?(index+1)%rows.length:index<=0?rows.length-1:index-1].focus();
  };
  initTypes();
}

// Resolve shortcuts from the current selection, never from a tab's last visit.
function reviewTypes(path,node,revision){
  if(!typeGraph?.[revision])return [];
  const {nodes,edges=[]}=typeGraph[revision];
  const targets=new Map();
  function add(key,side){
    const type=typeGraph[side].nodes[key];
    if(type&&!key.startsWith('usage:'))targets.set(key,{key,side,label:type.name,path:type.path});
  }
  if(!node){
    for(const [key,status] of Object.entries(typeGraph.changes)){
      const side=status==='removed'?'before':'after';
      if(typeGraph[side].nodes[key]?.path===path)add(key,side);
    }
  }else{
    // The smallest enclosing declaration wins, including nested classes.
    const owners=Object.keys(nodes).filter(k=>{
      const n=nodes[k];
      return !k.startsWith('usage:')&&n.path===path&&n.line<=node.line&&n.last>=node.last;
    });
    const span=k=>nodes[k].last-nodes[k].line;
    owners.sort((a,b)=>span(a)-span(b));
    for(const key of owners)if(span(key)===span(owners[0]))add(key,revision);
    if(!targets.size)for(const [from,to,,line] of edges){
      if(nodes[from]?.path===path&&line>=node.line&&line<=node.last)add(to,revision);
    }
  }
  return [...targets.values()].sort((a,b)=>keyOrder(a.label,b.label)||keyOrder(a.path,b.path));
}

function relatedLink(bar,tab,label,choices,open){
  if(!choices.length)return;
  const item=put(bar,'div','','relatedLink');
  const icon=$(tab).querySelector('svg').cloneNode(true);
  icon.setAttribute('aria-hidden','true');item.append(icon);
  if(choices.length===1){
    const target=choices[0];
    const button=put(item,'button',label);
    button.title=label+' · '+target.label;
    button.onclick=()=>open(target);
    return;
  }
  const menu=put(item,'select','');
  menu.setAttribute('aria-label',label+' for this file or method');
  put(menu,'option',label+' ('+choices.length+')').disabled=true;
  for(const choice of choices){
    put(menu,'option',choice.label+(choice.path?' · '+choice.path:'')+(choice.side==='before'?' · Before':''));
  }
  menu.selectedIndex=0;
  menu.onchange=()=>{
    const target=choices[menu.selectedIndex-1];
    menu.selectedIndex=0;
    if(target)open(target);
  };
}
function reviewLinks(path,keys,node){
  const bar=put($('story'),'nav','','relatedViews');
  bar.setAttribute('aria-label','Related views');
  const after=node
    ? [newSide.nodes,newSide.call_targets,structure?.module_graph?.after?.site_nodes].some(index=>index?.[focusKey]===node)
    : structure?.files?.after?.[path]!=null;
  const side=after?'after':'before';
  const calls=keys.filter(k=>newSide.nodes[k]||oldSide.nodes[k]).map(key=>({key,label:method(key),side:newSide.nodes[key]?'after':'before'}));
  relatedLink(bar,'home','Call map',calls,t=>openMap(t.key));
  const types=reviewTypes(path,node,side);
  relatedLink(bar,'typesTab','Types',types,t=>openTypes(t.key,t.side));
  if(!$('classTab').hidden)relatedLink(bar,'classTab','Change map',types,t=>classBoard.open(t.key,t.side));
  const mod=node?.structure_module??structure?.files?.[side]?.[path];
  if(structure?.module_graph?.[side]?.nodes.some(n=>n.id===mod)){
    relatedLink(bar,'modulesTab','Modules',[{label:mod}],()=>openReviewModule(mod,side));
  }
  if(patches.has(path))relatedLink(bar,'openDiff','Code diff',[{label:filename(path)}],()=>showPatch(path,focusKey));
  if(node){
    const links=put(bar,'div','','jumpTabs');
    for(const tab of $('evidence').querySelectorAll('[data-tab]')){
      const jump=put(links,'button',tab.dataset.tab);
      jump.onclick=()=>{tab.click();tab.focus({preventScroll:true});tab.scrollIntoView({block:'start',inline:'nearest'})};
    }
  }
  if(!bar.children.length)bar.remove();
  else $('story').querySelector('.storyTop').after(bar);
}
