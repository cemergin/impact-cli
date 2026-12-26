// Before and after stay on screen together, side by side or overlaid.
const logicData=JSON.parse($('logicData').textContent||'{}');
let logicMode=matchMedia('(max-width:840px)').matches?'over':'side';

// Keep each change, its neighbours and the checks around it. Fold the rest.
function foldLogic(rows){
  const keep=new Set(),depth=i=>(rows[i][1]||rows[i][2]).depth;
  rows.forEach(([state],i)=>{
    if(state==='same')return;
    for(const at of [i-1,i,i+1]){
      if(!rows[at])continue;
      keep.add(at);
      for(let j=at-1,d=depth(at);j>=0&&d>0;j--)if(depth(j)<d){keep.add(j);d=depth(j)}
    }
  });
  const out=[];
  rows.forEach((row,i)=>{
    if(keep.has(i))out.push(row);
    else if(out.at(-1)?.hidden)out.at(-1).hidden.push(row);
    else out.push({hidden:[row]});
  });
  return out.map(item=>item.hidden?.length===1?item.hidden[0]:item);
}

// Where two versions of a step start and stop differing, widened to whole words.
function changedPart(a,b){
  const word=c=>c!==undefined&&/\w/.test(c);
  let start=0,end=0;
  while(start<a.length&&start<b.length&&a[start]===b[start])start++;
  while(start&&word(a[start-1])&&(word(a[start])||word(b[start])))start--;
  while(end<a.length-start&&end<b.length-start&&a.at(-1-end)===b.at(-1-end))end++;
  while(end&&word(a.at(-end))&&(word(a.at(-1-end))||word(b.at(-1-end))))end--;
  return [start,a.length-end,b.length-end];
}

function logicStep(parent,step,state,side,other){
  if(!step){put(parent,'div','','logicGap').setAttribute('aria-hidden','true');return}
  const el=put(parent,'div','','logicStep '+step.kind+' '+state+' '+side);
  el.style.setProperty('--depth',Math.min(step.depth,8));
  put(el,'i','','logicMark').setAttribute('aria-hidden','true');
  const line=put(el,state==='same'||side==='after'?'span':'del',step.text,'logicText');
  if(other){
    const [from,to]=changedPart(step.text,other.text);
    line.textContent=step.text.slice(0,from);
    if(to>from)put(line,'mark',step.text.slice(from,to));
    line.append(step.text.slice(to));
  }
  if(step.kind==='unread')put(el,'small','not read');
  if(state!=='same')put(el,'small',state,'logicState');
  put(el,'small','L'+step.line,'logicLine');
}

function logicRow(parent,[state,before,after]){
  const row=put(parent,'div','','logicRow'),edited=state==='edited';
  if(logicMode==='side'){
    logicStep(row,before,state,'before',edited&&after);logicStep(row,after,state,'after',edited&&before);
  }else if(state==='same')logicStep(row,after,state,'after');
  else{
    if(before)logicStep(row,before,state,'before',edited&&after);
    if(after)logicStep(row,after,state,'after',edited&&before);
  }
}

function logicRows(parent,rows){
  for(const item of rows){
    if(!item.hidden){logicRow(parent,item);continue}
    const b=put(parent,'button','⋯ Show '+plural(item.hidden.length,'unchanged step'),'gapToggle');
    b.onclick=()=>{
      const box=document.createElement('div');
      for(const row of item.hidden)logicRow(box,row);
      b.replaceWith(...box.children);
    };
  }
}

function logicTitles(body){
  if(logicMode!=='side')return;
  const titles=put(body,'div','','logicRow logicTitles');
  put(titles,'span','Before');put(titles,'span','After');
}

const hopChanges=(steps)=>steps.slice(1).reduce((n,b,i)=>{
  const hop=logicData.hops?.[steps[i]]?.[b];
  return n+(hop?.rows||[]).filter(([state,x,y])=>state!=='same'&&(x||y).kind==='check').length;
},0);

// A hop is absent when Impact does not read the caller's language.
function hopChecks(parent,a,b){
  const hop=logicData.hops?.[a]?.[b];
  if(!hop)return;
  const box=put(parent,'div','','hopChecks');
  if(hop.unread){put(box,'p','Could not find this call in the source, so its checks are unknown.','hopNote');return}
  if(hop.only)put(box,'p',hop.only==='after'?'This call is new.':'This call was removed.','hopNote');
  if(!hop.rows.length){put(box,'p','No check found before this call in '+methodParts(a)[1]+'.','hopNote');return}
  const paired=!hop.only&&hop.rows.some(r=>r[0]!=='same');
  const body=put(box,'div','');
  box.redraw=()=>{
    body.replaceChildren();
    body.className='logicBody '+(paired?logicMode:'one');
    if(paired)logicTitles(body);
    for(const row of hop.rows){
      if(paired)logicRow(body,row);
      else logicStep(put(body,'div','','logicRow'),row[2],'same','after');
    }
  };
  box.redraw();
}

function logicView(parent,key){
  const found=logicData.functions?.[key];
  if(!found)return;
  if(found.unread){put(parent,'p','Impact could not read the logic of this function. Use the diff.','emptyText');return}
  const rows=found.rows,changed=rows.filter(r=>r[0]!=='same').length;
  if(!rows.length)return;
  if(!changed){put(parent,'p','Checks, calls and exits are the same. See the diff for other edits.','emptyText');return}
  const oneSided=rows.every(r=>!r[1])||rows.every(r=>!r[2]);
  const section=put(parent,'section','','logicView');
  const head=put(section,'div','','previewHead');
  put(head,'strong','Logic');
  put(head,'small',oneSided?plural(rows.length,'step'):changed+' of '+plural(rows.length,'step')+' changed');
  put(head,'span','','spacer');
  const body=put(section,'div','','logicBody');
  function draw(){
    body.replaceChildren();
    body.className='logicBody '+(oneSided?'one':logicMode);
    if(oneSided){
      for(const [,a,b] of rows)logicStep(put(body,'div','','logicRow'),a||b,'same','after');
      return;
    }
    logicTitles(body);
    logicRows(body,foldLogic(rows));
  }
  if(!oneSided){
    const modes=put(head,'div','','segment');
    for(const [mode,label] of [['side','Side by side'],['over','Overlaid']]){
      const b=put(modes,'button',label);
      const mark=()=>{const on=logicMode===mode;b.classList.toggle('on',on);b.setAttribute('aria-pressed',String(on))};
      mark();
      b.onclick=()=>{logicMode=mode;for(const other of modes.children)other.mark();draw();for(const hop of document.querySelectorAll('.hopChecks'))hop.redraw?.()};
      b.mark=mark;
    }
  }
  draw();
  if(found.was)put(section,'p','Compared with '+found.was+', which was removed from the same place in the file.','logicNote');
  put(section,'p','Read from the source, in order. Collection helpers and constructors are left out.','logicNote');
}
