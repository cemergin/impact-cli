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

function showPatch(path,key) {
  const patch = patches.get(path);
  for (const [name,button] of fileButtons) button.classList.toggle('on',name===path);
  $('filename').textContent = path;
  $('filePicker').value=path;
  const target = key && (report.after.nodes[key] || report.before.nodes[key]);
  const code = $('code');
  code.replaceChildren();
  code.scrollTop = code.scrollLeft = 0;
  hunkAnchors = [];
  let firstMatch = -1;
  const fragment = document.createDocumentFragment();
  const inside = (node,line) => node && line!==null && line>=node.line && line<=node.last;
  for (const [oldStart,newStart,lines] of patch.hunks || []) {
    let oldLine=oldStart, newLine=newStart;
    const anchor=put(fragment,'div','@@  −'+oldStart+'   +'+newStart+'  @@','hunk');
    hunkAnchors.push(anchor);
    for (const value of lines) {
      const op=value[0], old=op==='+'?null:oldLine++, next=op==='-'?null:newLine++;
      const row=put(fragment,'div','',op==='+'?'codeRow inserted':op==='-'?'codeRow deleted':'codeRow');
      if (key && op!==' ' && (inside(report.before.nodes[key],old) || inside(report.after.nodes[key],next))) {
        row.classList.add('inSymbol');
        if (firstMatch===-1) firstMatch=hunkAnchors.length-1;
      }
      put(row,'span',old??'','gutter');
      put(row,'span',next??'','gutter');
      put(row,'span',op,'sign');
      put(row,'span',value.slice(1).replace(/\r?\n$/,''),'source');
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
    const button=put($('fileList'),'button','','fileItem');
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
    const node=graph.nodes[selected];
    if (node && patches.has(node.path)) showPatch(node.path,selected);
    else showPatch(patches.keys().next().value);
  };
  $('wrap').onclick=()=>{
    $('wrap').classList.toggle('on',$('code').classList.toggle('wrap'));
  };
  $('closeDiff').onclick=()=>dialog.close();
  $('prevHunk').onclick=()=>jumpHunk(hunkIndex-1);
  $('nextHunk').onclick=()=>jumpHunk(hunkIndex+1);
}
