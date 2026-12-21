// Source excerpts stay inside this HTML. The report contains locations only.
const sitePreviews=/*SITE_PREVIEWS*/;
const refsDialog=$('refDialog');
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
function showReferences(key,revision){
  const content=$('refContent');
  content.replaceChildren();
  const sites=report[revision].references?.[key]||[];
  $('refTitle').textContent='References to '+methodParts(key)[1];
  const bar=put(content,'div','','refBar');
  const sides=put(bar,'div','','segment');
  for(const side of ['before','after']){
    const refs=report[side].references?.[key];
    if(!refs)continue;
    const button=put(sides,'button',(side==='after'?'After':'Before')+'  '+refs.length);
    button.setAttribute('aria-pressed',String(revision===side));
    button.onclick=()=>showReferences(key,side);
  }
  const search=put(bar,'input','');
  search.type='search';search.placeholder='Filter callers…';search.setAttribute('aria-label','Filter callers');
  const list=put(content,'div','','refList');
  function filter(){
    list.replaceChildren();
    const query=search.value.toLowerCase().trim();
    for(const site of sites){
      if(!(site.label+' '+site.path).toLowerCase().includes(query))continue;
      const row=put(list,'button','','refRow');
      put(row,'strong',site.label);
      put(row,'small',filename(site.path)+' · L'+site.line+(site.test?' · Test':'')+'  →');
      row.title=site.path;
      row.onclick=()=>showSite(key,revision,site);
    }
    if(!list.children.length)put(list,'p',sites.length?'No matching callers.':'No direct callers resolved in this revision. Dynamic or external calls may be missing.','note');
  }
  search.oninput=filter;filter();
  if(!refsDialog.open)refsDialog.showModal();
  if(sites.length>7)search.focus();
}
function showSite(key,revision,site){
  const content=$('refContent');
  content.replaceChildren();
  const back=put(content,'button','← All references','siteBack');
  back.onclick=()=>showReferences(key,revision);back.focus();
  put(content,'h3',site.label);
  put(content,'div',site.path+' · L'+site.line+' · '+revision,'sitePath');
  const snippet=sitePreviews[revision]?.[site.path]?.[site.line];
  if(snippet){
    const [first,lines]=snippet;
    const code=put(content,'div','','siteCode');
    lines.forEach((value,i)=>{
      const row=put(code,'div','',first+i===site.line?'targetLine':'');
      put(row,'span',String(first+i),'gutter');
      put(row,'code',value);
    });
  }else put(content,'p','Source outside the preview budget. Use the file and line above.','note');
  const actions=put(content,'div','','siteActions');
  if(reviewNode(site.caller)){
    put(actions,'button','Review caller →','primary').onclick=()=>{
      refsDialog.close();if(dialog.open)dialog.close();setWalk(true);choose(site.caller);
    };
  }
  if(patches.get(site.path)?.hunks?.some(h=>[...patchRows(h)].some(row=>row[revision==='after'?'next':'old']===site.line))){
    put(actions,'button','Open in diff').onclick=()=>{
      refsDialog.close();showPatch(site.path,site.caller);
      revealLine(revision,site.line);
    };
  }
  const sha=revision==='after'?report.head:report.base;
  if(report.project&&/^[a-f0-9]{40,64}$/.test(sha)){
    const a=put(actions,'a','View on GitHub ↗');
    a.href='https://github.com/'+report.project+'/blob/'+sha+'/'+site.path.split('/').map(encodeURIComponent).join('/')+'#L'+site.line;
    a.target='_blank';a.rel='noopener noreferrer';
  }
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
  select.setAttribute('aria-label','Select entry path');
  paths.forEach((entry,i)=>put(select,'option',entry.name+(entry.status?' · '+entry.status:'')).value=String(i));
  const trail=put($('story'),'div','','traceStrip');trail.hidden=true;
  function draw(open){
    toggle.setAttribute('aria-expanded',String(open));
    trail.hidden=!open;trail.replaceChildren();
    if(!open)return;
    const entry=paths[Number(select.value)];
    renderPath(trail,entry);
  }
  select.onchange=()=>draw(true);
  toggle.onclick=()=>draw(trail.hidden);
  draw(false);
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
  $('closeRefs').onclick=()=>refsDialog.close();
  refsDialog.onclick=e=>{if(e.target===refsDialog)refsDialog.close()};
  initTypes();
}
