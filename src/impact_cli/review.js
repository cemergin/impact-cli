// All review data comes from the offline report. No HTML from the checkout.
function jumpTo(key) {
  if(mode==='map' && cards.has(key)) locate(key);
  explore(key);
}
function reviewReasons(d) {
  return (d.reasons||[]).join(' · ')||'no risk signals';
}
function reviewSummary() {
  const keys=(report.reading_order||[]).filter(k=>graph.nodes[k]);
  if(keys.length) {
    put(info,'h3','Where to start');
    for(const key of keys.slice(0,5)) {
      const n=graph.nodes[key],d=report.change_details[key];
      const button=put(info,'button',n.label,'reviewLink');
      put(button,'small',(d.new_since?'New · ':'')+d.change_kind+' · '+reviewReasons(d));
      button.onclick=()=>jumpTo(key);
    }
  }
  if(report.since) put(info,'p',report.since.symbols.length+' newly changed symbols · '+report.since.entries.length+' newly impacted bindings since '+report.since.revision.slice(0,10),'muted');
  for(const [field,title] of [['boundary_violations','Boundary violations'],['new_cycles','New cycles'],['new_module_edges','New dependencies']]){
    const rows=report[field]||[];
    if(!rows.length)continue;
    const panel=put(info,'details','');
    put(panel,'summary',title+' · '+rows.length);
    for(const row of rows){
      const sites=row.sites||row.map(k=>[k]);
      if(row.sites)put(panel,'b',row.source+' → '+row.target);
      for(const [a,b,line] of sites.slice(0,12)){
        const text=a+(line?' · L'+line+' → '+b:'');
        if(graph.nodes[a])put(panel,'button',text,'reviewLink').onclick=()=>jumpTo(a);
        else put(panel,'p',text,'muted');
      }
      if(sites.length>12)put(panel,'p','+ '+(sites.length-12)+' more in impact.json','muted');
    }
  }
  for(const r of (report.history?.missing_cochanges||[]).slice(0,4))put(info,'p','Review '+r.peer+' · changed alongside '+r.path+' in '+Math.round(r.ratio*100)+'% of recent edits.','muted');
  if(report.history?.hotspots?.length){
    const pane=put(info,'details','');
    put(pane,'summary','Frequent changes · '+report.history.hotspots.length);
    for(const row of report.history.hotspots)put(pane,'p',row.path+' · '+row.commits+' commits','muted');
  }
  const receipts=report.receipts||[];
  if(receipts.length){
    const pane=put(info,'details','');
    put(pane,'summary','Verification · '+receipts.length+' runs');
    for(const row of receipts)put(pane,'p',(row.stale?'Stale':row.status)+' · '+row.command,'muted');
  }
}
function commands(parent,path) {
  const cmds=(report.test_commands||[]).filter(c=>!path || c.includes(path) || c.includes(path.split('/').pop().split('.')[0]));
  if(!cmds.length)return;
  const panel=put(parent,'details','');put(panel,'summary','Test commands · '+cmds.length);
  for(const cmd of cmds) {
    const code=put(panel,'code',cmd);
    const copy=put(panel,'button','Copy command');
    copy.onclick=async()=>{
      try{await navigator.clipboard.writeText(cmd);copy.textContent='Copied'}
      catch{const range=document.createRange();range.selectNodeContents(code);const selection=window.getSelection();selection.removeAllRanges();selection.addRange(range);copy.textContent='Selected · copy manually'}
    };
  }
}
function inspectTest(k){
  const n=graph.test_nodes?.[k]||graph.nodes[k];
  if(!n)return;
  info.replaceChildren();
  put(info,'div','Candidate test','tag');put(info,'h2',n.label);
  put(info,'p',n.path+' · L'+n.line+'–'+n.last,'muted');
  if(patches.has(n.path))put(info,'button','File diff').onclick=()=>showPatch(n.path);
  const ref=side==='before'?report.base:report.head;
  if(report.project && /^[a-f0-9]{40,64}$/.test(ref)){
    const a=put(info,'a','Open source ↗');
    a.href='https://github.com/'+report.project+'/blob/'+ref+'/'+n.path.split('/').map(encodeURIComponent).join('/')+'#L'+n.line+'-L'+n.last;
    a.target='_blank';a.rel='noopener noreferrer';
  }
  commands(info,n.path);
  put(info,'h3','Direct calls in view');
  for(const [key,tests] of Object.entries(graph.test_callers))if(tests.includes(k))put(info,'button',graph.nodes[key].label,'reviewLink').onclick=()=>jumpTo(key);
  put(info,'button','Back').onclick=()=>selected?explore(selected):show(side);
  info.parentElement.scrollTop=0;
}
const archGroups=new Map();
for(const [field,title] of [['new_cycles','New cycle'],['boundary_violations','Rule violation'],['new_module_edges','New dependency']]){
  const rows=report[field]||[];
  if(rows.length)archGroups.set(title,new Set(rows.flatMap(r=>r.sites?r.sites.flatMap(s=>s.slice(0,2)):r)));
}
const filters=new Map();
function addFilter(label,choices){
  if(!choices.length)return;
  const select=put($('filters'),'select','');
  select.setAttribute('aria-label',label);
  put(select,'option',label).value='';
  for(const choice of [...new Set(choices)].sort())put(select,'option',choice).value=choice;
  select.onchange=()=>{select.classList.toggle('active',!!select.value);list()};
  filters.set(label,select);
}
const both=[report.before,report.after],allNodes=both.flatMap(s=>Object.values(s.nodes));
addFilter('Module',allNodes.map(n=>n.structure_module||n.module));
addFilter('Entry',both.flatMap(s=>s.entries.map(e=>e.kind)));
addFilter('Change',allNodes.map(n=>n.change_kind||n.change));
addFilter('Risk',['60+','30+','Under 30']);
const ambiguous=new Set(both.flatMap(s=>Object.entries(s.nodes).filter(([,n])=>n.resolution?.ambiguous).map(([k])=>k)));
if(ambiguous.size)archGroups.set('Ambiguous',ambiguous);
addFilter('Architecture',[...archGroups.keys()]);
$('resetFilters').onclick=()=>{for(const select of filters.values()){select.value='';select.classList.remove('active')}$('search').value='';list()};
function matchesFilter(key,node) {
  const get=label=>filters.get(label)?.value;
  if(get('Module') && (node.structure_module||node.module)!==get('Module'))return false;
  if(get('Change') && (node.change_kind||node.change)!==get('Change'))return false;
  if(get('Entry') && !graph.entries.some(e=>e.kind===get('Entry') && e.path.includes(key)))return false;
  if(get('Architecture') && !archGroups.get(get('Architecture')).has(key))return false;
  const risk=get('Risk');
  return !risk || (node.risk!=null && (risk==='Under 30'?node.risk<30:node.risk>=parseInt(risk,10)));
}
function showFilter(matches){
  const keys=new Set(matches.map(([k])=>k));
  $('matchCount').textContent=keys.size+' matches';
  if(mode==='compact'){
    for(const group of paper.querySelectorAll('g[data-id]'))group.classList.toggle('filtered',!keys.has(group.dataset.id));
    return;
  }
  if(mode!=='map'||!cards)return;
  for(const c of cards.values())c.el.classList.toggle('filtered',!keys.has(c.key));
  for(const wire of wires)wire.el.classList.toggle('filtered',!keys.has(cards.get(wire.a).key)||!keys.has(cards.get(wire.b).key));
}
