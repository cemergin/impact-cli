// Generate source-bearing prompts only on demand, inside the offline board.
const promptTemplate=/*PROMPT_TEMPLATE*/;
function promptText(value){
  return String(value).replace(/[\r\n]+/g,' ').replaceAll('<','&lt;').replaceAll('\x60','ˋ').slice(0,350);
}
function promptList(name,items,limit=10){
  const more=items.length-limit;
  return '- **'+name+' ('+items.length+')** '+(items.slice(0,limit).map(promptText).join(', ')||'None detected')+(more>0?' … (+'+more+' more)':'');
}
function promptMarkdown(parts){
  return ['## Change','- **Revisions** '+promptText(report.base.slice(0,12))+' → '+promptText(report.head.slice(0,12)),...parts].join('\n');
}
function formatPrompt(body,intent){
  const text=[promptTemplate.intents[intent],promptTemplate.guidance,body].join('\n');
  return intent==='explain'?text+'\n\n'+promptTemplate.questions:text;
}
function promptDiff(path,key){
  const patch=patches.get(path);
  if(!patch?.hunks?.length)return 'Local diff unavailable. Inspect '+promptText(path)+' in the matching checkout.';
  const limit=key?120:160,rows=[];
  for(const [old,next,lines] of patch.hunks){
    let a=old,b=next,start=null,left,right;
    for(let i=0;i<=lines.length;i++){
      const line=lines[i],op=line?.[0];
      const node=(op==='-'?oldSide:newSide).nodes[key],number=op==='-'?a:b;
      const match=line&&(!key||(node&&number>=node.line&&number<=node.last));
      if(match&&start===null){start=i;left=a;right=b}
      if(!match&&start!==null){
        const block=lines.slice(start,i);
        if(block.some(row=>row[0]!==' ')){
          rows.push('@@ -'+left+','+(a-left)+' +'+right+','+(b-right)+' @@');
          for(const row of block.slice(0,limit+1))rows.push(row.replace(/[\r\n]+$/,''));
        }
        start=null;
      }
      if(rows.length>limit)break;
      if(op!=='+')a++;
      if(op!=='-')b++;
    }
    if(rows.length>limit)break;
  }
  if(!rows.length)return 'No direct line edits mapped to this symbol.';
  const raw=rows.slice(0,limit).join('\n'),body=raw.slice(0,32000);
  const longest=(body.match(/\x60+/g)||[]).reduce((n,s)=>Math.max(n,s.length),2);
  const fence='\x60'.repeat(longest+1);
  return '## Diff · '+promptText(path)+'\n'+fence+'diff\n'+body+'\n'+fence+(rows.length>limit||raw.length>32000?'\nDiff truncated. Inspect the full location above in the checkout.':'');
}
function symbolPrompt(key,revision=newSide.nodes[key]||newSide.call_targets?.[key]||structure?.module_graph?.after?.site_nodes?.[key]?'after':'before'){
  const g=report[revision],index=revision==='after'?proposed:original;
  const n=g.nodes[key]||g.call_targets?.[key]||structure?.module_graph?.[revision]?.site_nodes?.[key];
  if(!n)return promptMarkdown(['- **Symbol** '+promptText(key)+' · Details unavailable']);
  const delta=report.call_deltas?.[key],redirect=report.indirect_calls?.[key]||{};
  const {paths,tests}=pathsTo(index,key);
  const callers=[];
  for(const [caller,link] of index.incoming.get(key)||[]){
    if(g.nodes[caller]?.test&&!n.test)continue;
    const sites=[...link.sites].sort((a,b)=>a-b);
    callers.push(caller+' (L'+sites.join(', L')+')');
  }
  const calls=g.direct_calls?.[key]||g.edges.filter(e=>e[0]===key).map(e=>e.slice(1));
  return promptMarkdown([
    '- **Symbol** '+promptText(key)+' · '+(n.change_kind||n.change||'context')+(report.change_details?.[key]?' · '+reviewReasons(report.change_details[key]):''),
    '- **Location** '+promptText(n.path)+':'+n.line+'-'+n.last+' · '+promptText(n.structure_module||n.module)+' · '+revision,
    '## Call graph context',promptList('Called by',callers),
    promptList('Calls',calls.map(([b,line])=>b+' (L'+line+')')),
    promptList('Added calls',(delta?.added||[]).map(([b])=>b)),
    promptList('Removed calls',(delta?.removed||[]).map(([b])=>b+(redirect[b]?' (still reachable via '+redirect[b]+')':''))),
    promptList('Reachable entry points',paths.map(e=>e.name+' · '+e.steps.join(' → '))),
    promptList('Candidate tests',[...tests].sort(keyOrder)),
    promptList('Unresolved calls',(n.gaps||[]).map(([kind,line,name])=>'L'+line+' · '+kind+' · '+name)),
    promptDiff(n.path,key)
  ]);
}
function filePrompt(path){
  const p=patches.get(path),owner=structure?.files.after[path]||structure?.files.before[path]||'unmapped';
  const keys=Object.keys(report.changes).filter(k=>oldSide.nodes[k]?.path===path||newSide.nodes[k]?.path===path).sort(keyOrder);
  return promptMarkdown(['- **File** '+promptText(path)+' · '+promptText(owner)+(p?.added!==undefined?' · +'+p.added+'/−'+p.removed:''),report.file_notes?.[path]?'- **Outside methods** '+promptText(report.file_notes[path]):'',promptList('Changed symbols',keys,40),promptDiff(path)]);
}
function modulePrompt(n,edge){
  const g=structure.module_graph[moduleSide];
  if(edge)return promptMarkdown([
    '- **Boundary** '+promptText(edge.source+'->'+edge.target)+' · '+moduleSide+' · '+edge.calls+' calls',
    edge.tests!==undefined?'- '+edge.tests+' distinct test callers':'- New link '+(edge.is_new?'True':'False')+' · Rule violation '+(edge.is_violation?'True':'False')+' · Removed '+(edge.is_removed?'True':'False'),
    ...(edge.sites||[]).map(([a,b,line,via])=>'- '+promptText(a)+' → '+promptText(b)+' · L'+line+' · '+promptText(via)),
    'Explain this coupling. Does it belong here? Suggest how to decouple it if needed.'
  ]);
  return promptMarkdown([
    '- **Module** '+promptText(n.id)+' · '+moduleSide+' · '+n.status+' · '+n.files_changed+'/'+n.files_total+' files · '+n.symbols_changed+' symbols · Risk '+n.risk_max+'/100 · '+n.entries_count+' entries',
    promptList('Incoming',g.edges.filter(e=>e.target===n.id).map(e=>e.source+' ('+e.calls+')')),
    promptList('Outgoing',g.edges.filter(e=>e.source===n.id).map(e=>e.target+' ('+e.calls+')')),
    promptList('Test calls',g.test_edges.filter(e=>e.source===n.id||e.target===n.id).map(e=>e.source+' → '+e.target+' ('+e.calls+')'))
  ]);
}
async function copyPrompt(text){
  try{await navigator.clipboard.writeText(text);return true}catch{}
  const area=document.createElement('textarea');
  area.readOnly=true;area.value=text;area.style.cssText='position:fixed;top:0;left:-9999px';
  const focus=document.activeElement;
  (dialog.open?dialog:document.body).append(area);
  try{area.select();if(document.execCommand('copy'))return true}catch{}
  finally{area.remove();focus?.focus({preventScroll:true})}
  const manual=$('manualPrompt'),field=manual.querySelector('textarea');
  field.value=text;manual.showModal();field.focus();field.select();
  return false;
}
function promptButton(parent,generate,label='Copy AI prompt'){
  const group=put(parent,'div','','promptGroup');
  const button=put(group,'button',label,'promptButton');
  const intent=put(group,'select','','promptMode');
  intent.setAttribute('aria-label',label+' mode');
  for(const key of Object.keys(promptTemplate.intents)){
    put(intent,'option',key[0].toUpperCase()+key.slice(1)).value=key;
  }
  intent.value='explain';
  intent.onchange=()=>{button.textContent=label};
  button.setAttribute('aria-live','polite');
  button.title='Copy Markdown for a coding agent. Review local source before sharing.';
  let reset;
  button.onclick=async()=>{
    if(await copyPrompt(formatPrompt(generate(),intent.value))){
      clearTimeout(reset);button.textContent='Copied prompt ✓';
      reset=setTimeout(()=>button.textContent=label,1800);
    }
  };
  return button;
}
