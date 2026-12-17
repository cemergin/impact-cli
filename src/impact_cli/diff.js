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
function* patchRows([oldStart,newStart,lines],key) {
  const inside=(node,line)=>node && line!==null && line>=node.line && line<=node.last;
  let a=oldStart,b=newStart;
  for(const value of lines){
    const op=value[0],old=op==='+'?null:a++,next=op==='-'?null:b++;
    const match=op!==' ' && (!key||inside(report.before.nodes[key],old)||inside(report.after.nodes[key],next));
    yield {op,old,next,value,match};
  }
}

// Count changes across every hunk. Surrounding context does not use the budget.
// Keep only a bounded window so large files can stay collapsed cheaply.
function inlineChanges(patch,key){
  let added=0,removed=0;
  const rows=[];
  for(const hunk of patch.hunks){
    let prev=null,afterChange=false,started=false;
    for(const row of patchRows(hunk,key)){
      if(row.match){
        if(row.op==='+')added++;else removed++;
        if(added+removed>INLINE_LIMIT)continue;
        if(!started&&rows.length)rows.push(null);
        if(prev)rows.push(prev);
        rows.push(row);
        started=true;afterChange=true;prev=null;
      }else if(added+removed>INLINE_LIMIT)continue;
      else if(row.op===' '&&afterChange){
        rows.push(row);afterChange=false;
      }else{
        if(prev||row.op!==' ')started=false;
        prev=row.op===' '?row:null;
        afterChange=false;
      }
    }
  }
  return {added,removed,rows};
}

// Both parsers use UTF-8 byte offsets. Keep aliases and repeated calls distinct.
function sourceText(parent,path,old,next,value){
  const line=next??old,revision=next===null?report.before:report.after;
  const links=revision.diff_calls?.[path]?.[line]||[];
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
    b.title='Review '+revision.nodes[key].label+' · '+revision.nodes[key].path;
    b.onclick=()=>{
      if(dialog.open)dialog.close();
      setWalk(true);choose(key);$('focusPane').focus({preventScroll:true});
    };
  }
  source.append(decoder.decode(bytes.subarray(start)));
}

function previewDiff(parent,path,key){
  const patch=patches.get(path);
  if(!patch?.hunks?.length){
    put(parent,'p',patch?.notice||'No source diff for this file in the report.','emptyText');return;
  }
  const {added,removed,rows}=inlineChanges(patch,key);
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
  open.onclick=()=>showPatch(path,key);
  const more=count-INLINE_LIMIT;
  if(more>0)put(label,'small','Showing '+INLINE_LIMIT+' of '+count,'previewCount');
  const preview=put(section,'div','','inlineCode');
  title.setAttribute('aria-expanded','true');
  title.onclick=()=>{
    preview.hidden=!preview.hidden;
    title.setAttribute('aria-expanded',String(!preview.hidden));
  };
  for(const row of rows){
    if(!row){put(preview,'div','…','hunk');continue}
    const {op,old,next,value}=row;
    const line=put(preview,'div','',op==='+'?'inserted':op==='-'?'deleted':'');
    for(const v of [old??'',next??'',op])put(line,'span',v,'gutter');
    sourceText(line,path,old,next,value);
  }
  if(more>0){
    const reveal=put(preview,'button','Open full diff · '+more+' more changed '+(more===1?'line':'lines')+' ↗','showRemaining');
    reveal.onclick=open.onclick;
  }
}

function showPatch(path,key) {
  const patch = patches.get(path);
  for (const [name,button] of fileButtons) button.classList.toggle('on',name===path);
  $('filename').textContent = path;
  $('diffReview').replaceChildren();
  reviewCheckbox($('diffReview'),path,true);
  $('filePicker').value=path;
  const target = key && (report.after.nodes[key] || report.before.nodes[key]);
  const code = $('code');
  code.replaceChildren();
  code.scrollTop = code.scrollLeft = 0;
  hunkAnchors = [];
  let firstMatch = -1;
  const fragment = document.createDocumentFragment();
  for (const hunk of patch.hunks || []) {
    const [oldStart,newStart]=hunk;
    const anchor=put(fragment,'div','@@  −'+oldStart+'   +'+newStart+'  @@','hunk');
    hunkAnchors.push(anchor);
    for (const {op,old,next,value,match} of patchRows(hunk,key)) {
      const row=put(fragment,'div','',op==='+'?'codeRow inserted':op==='-'?'codeRow deleted':'codeRow');
      if (key && match) {
        row.classList.add('inSymbol');
        if (firstMatch===-1) firstMatch=hunkAnchors.length-1;
      }
      put(row,'span',old??'','gutter');
      put(row,'span',next??'','gutter');
      put(row,'span',op,'sign');
      sourceText(row,path,old,next,value);
      if (!value.endsWith('\n')) put(fragment,'div','No newline at end of file','noNewline');
    }
  }
  if (!hunkAnchors.length) put(fragment,'p',patch.notice || 'No textual difference.','notice');
  code.append(fragment);
  $('diffTarget').textContent=target ? target.label+' · '+(target.change_kind||target.change)+(firstMatch===-1?' · No direct line edits here. Showing the file.':' · Matching lines marked'):'';
  $('hunkCount').textContent='0 / 0';
  $('prevHunk').disabled=$('nextHunk').disabled=hunkAnchors.length<2;
  if (!dialog.open) dialog.showModal();
  jumpHunk(Math.max(0,firstMatch));
  const first=code.querySelector('.inSymbol');
  if(first)code.scrollTop+=Math.max(0,first.getBoundingClientRect().top-code.getBoundingClientRect().top-86);
  fileButtons.get(path).scrollIntoView({block:'nearest'});
}

function initDiff() {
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
    const node=$('walk').hidden?graph.nodes[selected]:reviewNode(focusKey);
    if (!$('walk').hidden && focusFile && patches.has(focusFile)) showPatch(focusFile);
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
