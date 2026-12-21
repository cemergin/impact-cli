// Code stays in the offline board. Treat paths and source as text throughout.
const patches = new Map(Object.entries(changes));
const dialog = $('diff');
const fileButtons = new Map();
let hunkIndex = 0, hunkAnchors = [];

function diffCounts(el, patch) {
  if (patch.notice) return;
  put(el,'span','+'+patch.added,'plusCount');
  put(el,'span','−'+patch.removed,'minusCount');
}

function jumpHunk(number) {
  if (!hunkAnchors.length) return;
  hunkIndex = (number + hunkAnchors.length) % hunkAnchors.length;
  $('hunkCount').textContent = (hunkIndex+1)+' / '+hunkAnchors.length;
  const anchor = hunkAnchors[hunkIndex];
  $('code').scrollTop += anchor.getBoundingClientRect().top - $('code').getBoundingClientRect().top;
}

const INLINE_LIMIT=30;
function* patchRows([oldStart,newStart,lines],key,types=false) {
  const graph=types?report.type_graph:report;
  const inside=(node,line)=>node && line!==null && line>=node.line && line<=node.last;
  let a=oldStart,b=newStart;
  for(const value of lines){
    const op=value[0],old=op==='+'?null:a++,next=op==='-'?null:b++;
    const match=op!==' ' && (!key||inside(graph.before.nodes[key],old)||inside(graph.after.nodes[key],next));
    yield {op,old,next,value,match};
  }
}

// Count changes across every hunk. Surrounding context does not use the budget.
// Keep one line at each edge. Defer the rest until a second edit bounds the gap.
function inlineChanges(patch,key,types){
  let added=0,removed=0,afterChange=false,pending=[];
  const rows=[];
  for(const [i,hunk] of patch.hunks.entries()){
    if(i && rows.length && added+removed<INLINE_LIMIT){
      pending.push({gap:patch.gaps?.[i-1]});
      afterChange=false;
    }
    for(const row of patchRows(hunk,key,types)){
      if(row.match){
        if(row.op==='+')added++;else removed++;
        if(added+removed>INLINE_LIMIT)continue;
        const before=pending.at(-1)?.op===' '?pending.pop():null;
        if(rows.length && pending.length)rows.push({hidden:pending});
        if(before)rows.push(before);
        rows.push(row);
        pending=[];afterChange=true;
      }else if(added+removed<=INLINE_LIMIT){
        if(row.op===' ' && afterChange)rows.push(row);
        else if(!rows.length)pending=[row];
        else if(added+removed<INLINE_LIMIT)pending.push(row);
        afterChange=false;
      }
    }
  }
  return {added,removed,rows};
}

// Both parsers use UTF-8 byte offsets. Keep aliases and repeated calls distinct.
function sourceText(parent,path,old,next,value){
  const line=next??old,revision=next===null?report.before:report.after;
  const definitions=revision.definitions?.[path]?.[line]||[];
  const links=definitions.concat(revision.diff_calls?.[path]?.[line]||[]);
  const colors=patches.get(path)?.colors?.[next===null?'before':'after']?.[line]||[];
  const spans=links.concat(colors.filter(([a,b])=>!links.some(([x,y])=>x<b&&y>a))).sort((a,b)=>a[0]-b[0]);
  const text=value.slice(1).replace(/\r?\n$/,'');
  const source=put(parent,'span','','source');
  if(!spans?.length){source.textContent=text;return}
  const bytes=new TextEncoder().encode(text),decoder=new TextDecoder();
  let start=0;
  for(const [from,to,name,key] of spans){
    if(from<start||from>=bytes.length)continue;
    const token=decoder.decode(bytes.subarray(from,to));
    if(key&&token!==name)continue;
    source.append(decoder.decode(bytes.subarray(start,from)));
    start=to;
    if(!key){put(source,'span',token,'tok-'+name);continue}
    const b=put(source,'button',name,'methodJump');
    if(definitions.some(d=>d[0]===from&&d[3]===key)){
      const count=revision.references[key].length;
      b.classList.add('definition');
      b.title='Show '+plural(count,'call site')+' for '+name;
      b.setAttribute('aria-label',b.title);
      bindReferences(b,key,next===null?'before':'after');
      continue;
    }
    b.title='Review '+revision.nodes[key].label+' · '+revision.nodes[key].path;
    b.onclick=()=>{
      if(dialog.open)dialog.close();
      setWalk(true);choose(key);$('focusPane').focus({preventScroll:true});
    };
  }
  source.append(decoder.decode(bytes.subarray(start)));
}

function codeLine(parent,path,{op,old,next,value},inline){
  const line=put(parent,'div','',inline?'inlineLine':'codeRow');
  if(old!==null)line.dataset.before=old;
  if(next!==null)line.dataset.after=next;
  if(op!==' ')line.classList.add(op==='+'?'inserted':'deleted');
  put(line,'span',old??'','gutter');
  put(line,'span',next??'','gutter');
  put(line,'span',op,inline?'gutter':'sign');
  sourceText(line,path,old,next,value);
  if(!inline && !value.endsWith('\n'))put(parent,'div','No newline at end of file','noNewline');
  return line;
}

// A preview can fold both rows already in the patch and whole inter-hunk spans.
function contextGap(parent,path,items,inline){
  const count=items.reduce((n,item)=>n+(item.op?1:item.gap?.[2].length||0),0);
  const notice='More context unavailable · 8 MB preview limit';
  if(!count){put(parent,'div',notice,'hunk');return}
  const label=count+(count===1?' line':' lines');
  const toggle=put(parent,'button','⋯ Show '+label,'gapToggle');
  const content=put(parent,'section','','gapContent');
  content.hidden=true;
  toggle.setAttribute('aria-expanded','false');
  toggle.onclick=()=>{
    if(!content.childNodes.length){
      const fragment=document.createDocumentFragment();
      for(const item of items){
        if(item.op)codeLine(fragment,path,item,inline);
        else if(item.gap){
          for(const row of patchRows(item.gap))codeLine(fragment,path,row,inline);
        }else put(fragment,'div',notice,'hunk');
      }
      content.append(fragment);
    }
    content.hidden=!content.hidden;
    toggle.textContent=(content.hidden?'⋯ Show ':'⌃ Collapse ')+label;
    toggle.setAttribute('aria-expanded',String(!content.hidden));
  };
}

function previewDiff(parent,path,key,types=false){
  const patch=patches.get(path);
  if(!patch?.hunks?.length){
    put(parent,'p',patch?.notice||'No source diff for this file in the report.','emptyText');return;
  }
  const {added,removed,rows}=inlineChanges(patch,key,types);
  const count=added+removed;
  if(!count){
    put(parent,'p','No direct line edits in this method. Check its calls or open the file diff.','emptyText');return;
  }
  const section=put(parent,'section','','diffPreview');
  const head=put(section,'div','','previewHead');
  const label=put(head,'div','','previewLabel');
  const title=put(label,'button','Changes');
  diffCounts(label,{added,removed});
  const open=put(head,'button','Open full diff ↗','openFullDiff');
  open.onclick=()=>showPatch(path,key,types);
  const more=count-INLINE_LIMIT;
  if(more>0)put(label,'small','Showing '+INLINE_LIMIT+' of '+count,'previewCount');
  const preview=put(section,'div','','inlineCode');
  title.setAttribute('aria-expanded','true');
  title.onclick=()=>{
    preview.hidden=!preview.hidden;
    title.setAttribute('aria-expanded',String(!preview.hidden));
  };
  if(key&&!types)previewDeclaration(preview,path,key,rows);
  for(const row of rows){
    if(row.hidden)contextGap(preview,path,row.hidden,true);
    else codeLine(preview,path,row,true);
  }
  if(more>0){
    const reveal=put(preview,'button','Open full diff · '+more+' more changed '+(more===1?'line':'lines')+' ↗','showRemaining');
    reveal.onclick=open.onclick;
  }
}

function showPatch(path,key,types=false) {
  const patch = patches.get(path);
  for (const [name,button] of fileButtons) button.classList.toggle('on',name===path);
  $('filename').textContent = path;
  $('diffReview').replaceChildren();
  reviewCheckbox($('diffReview'),path,true);
  promptButton($('diffReview'),()=>filePrompt(path));
  $('filePicker').value=path;
  const sourceGraph=types?report.type_graph:report;
  const target = key && (sourceGraph.after.nodes[key] || sourceGraph.before.nodes[key]);
  const code = $('code');
  code.replaceChildren();
  code.scrollTop = code.scrollLeft = 0;
  hunkAnchors = [];
  let firstMatch = -1;
  const fragment = document.createDocumentFragment();
  for (const [i,hunk] of (patch.hunks || []).entries()) {
    if(i)contextGap(fragment,path,[{gap:patch.gaps?.[i-1]}],false);
    const [oldStart,newStart]=hunk;
    const anchor=put(fragment,'div','@@  −'+oldStart+'   +'+newStart+'  @@','hunk');
    hunkAnchors.push(anchor);
    for (const change of patchRows(hunk,key,types)) {
      const row=codeLine(fragment,path,change,false);
      if (key && change.match) {
        row.classList.add('inSymbol');
        if (firstMatch===-1) firstMatch=hunkAnchors.length-1;
      }
    }
  }
  if (!hunkAnchors.length) put(fragment,'p',patch.notice || 'No textual difference.','notice');
  code.append(fragment);
  $('diffTarget').textContent=target ? (target.label||target.name)+' · '+(target.change_kind||target.change||target.kind)+(firstMatch===-1?' · No direct line edits here. Showing the file.':' · Matching lines marked'):'';
  $('hunkCount').textContent='0 / 0';
  $('prevHunk').disabled=$('nextHunk').disabled=hunkAnchors.length<2;
  if (!dialog.open) dialog.showModal();
  jumpHunk(Math.max(0,firstMatch));
  const first=code.querySelector('.inSymbol');
  if(first)code.scrollTop+=Math.max(0,first.getBoundingClientRect().top-code.getBoundingClientRect().top-86);
  fileButtons.get(path).scrollIntoView({block:'nearest'});
}

function diffKey(e){
  if(e.altKey||e.ctrlKey||e.metaKey||e.shiftKey||e.target.closest('input,select,textarea,[contenteditable]'))return;
  const k=e.key;
  if(k==='j'||k==='n')jumpHunk(hunkIndex+1);
  else if(k==='k'||k==='p')jumpHunk(hunkIndex-1);
  else if(k==='['||k===']'){
    const paths=[...fileButtons.keys()],i=paths.indexOf($('filePicker').value);
    showPatch(paths[(i+(k==='['?-1:1)+paths.length)%paths.length]);
  }else if(k==='w')$('wrap').click();
  else if(k==='r')$('diffReview').querySelector('input')?.click();
  else return;
  e.preventDefault();
}
function initDiff() {
  dialog.onclick=e=>{if(e.target===dialog)dialog.close()};
  $('diffCount').textContent=patches.size;
  $('openDiff').disabled=!patches.size;
  $('openDiff').title=patches.size?'Browse local source changes':'No changed source files to preview';
  for (const [path,patch] of patches) {
    const row=put($('fileList'),'div','','reviewRow');
    const button=put(row,'button','','fileItem');
    reviewCheckbox(row,path);
    fileButtons.set(path,button);
    const pieces=path.split('/');
    put(button,'strong',pieces.pop());
    diffCounts(button,patch);
    put(button,'small',pieces.join('/'));
    button.onclick=()=>showPatch(path);
    put($('filePicker'),'option',path.split('/').pop()).value=path;
  }
  $('filePicker').onchange=e=>showPatch(e.target.value);
  $('openDiff').onclick=()=>{
    if(!$('classPane').hidden)return classBoard.diff();
    const node=$('walk').hidden?graph.nodes[selected]:reviewNode(focusKey);
    if (!$('typesPane').hidden && patches.has(activeType()?.path)) showPatch(activeType().path);
    else if (!$('walk').hidden && focusFile && patches.has(focusFile)) showPatch(focusFile);
    else if (node && patches.has(node.path)) showPatch(node.path,$('walk').hidden?selected:focusKey);
    else showPatch(patches.keys().next().value);
  };
  $('wrap').onclick=()=>{
    $('wrap').classList.toggle('on',$('code').classList.toggle('wrap'));
  };
  $('closeDiff').onclick=()=>dialog.close();
  $('prevHunk').onclick=()=>jumpHunk(hunkIndex-1);
  $('nextHunk').onclick=()=>jumpHunk(hunkIndex+1);
}
