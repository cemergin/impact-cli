// Only opaque file-version IDs are saved. Source, filenames and marks stay local.
const reviewFiles=new Map(report.changed_files.map((path,i)=>[path,reviewIds[i]]));
const reviewScope=report.project&&report.pr_number?[report.project,report.pr_number]:[location.pathname];
const reviewKey='impact:review:v1:'+JSON.stringify(reviewScope);
const reviewed=new Set();
let temporaryReview=false;

function loadProgress(){
  let raw;
  try{raw=localStorage.getItem(reviewKey)}
  catch{temporaryReview=true;return}
  let saved;
  try{saved=JSON.parse(raw)}catch{saved=[]}
  const ids=new Set(Array.isArray(saved)?saved:[]);
  reviewed.clear();
  for(const id of reviewFiles.values())if(ids.has(id))reviewed.add(id);
}
function syncProgress(){
  for(const box of document.querySelectorAll('input[data-review-id]')){
    box.checked=reviewed.has(box.dataset.reviewId);
  }
  for(const el of document.querySelectorAll('.reviewProgress')){
    el.hidden=!reviewFiles.size;
    if(el.hidden)continue;
    el.replaceChildren();
    const meter=put(el,'progress','');
    meter.max=reviewFiles.size;meter.value=reviewed.size;
    meter.setAttribute('aria-label','Files reviewed');
    put(el,'span',reviewed.size+' / '+reviewFiles.size+' reviewed');
    if(temporaryReview)put(el,'small','This tab only');
    el.title=temporaryReview?'Browser storage unavailable. Marks last until reload.':'Saved in this browser for this comparison. Editing a file resets its mark.';
  }
}
function reviewCheckbox(parent,path,withText=false){
  const id=reviewFiles.get(path);
  if(!id)return;
  const label=put(parent,'label','',withText?'reviewCheck labeled':'reviewCheck');
  const box=put(label,'input','');
  box.type='checkbox';box.checked=reviewed.has(id);box.dataset.reviewId=id;
  box.setAttribute('aria-label','Reviewed file '+path);
  label.title='Mark entire file as reviewed · '+path;
  if(withText)label.append('Reviewed');
  box.onchange=()=>markReviewed(path,box.checked);
}
function markReviewed(path,done){
  const id=reviewFiles.get(path);
  if(!id)return;
  if(done)reviewed.add(id);else reviewed.delete(id);
  try{localStorage.setItem(reviewKey,JSON.stringify([...reviewed]));temporaryReview=false}
  catch{temporaryReview=true}
  syncProgress();
}
const isReviewed=path=>reviewed.has(reviewFiles.get(path));
window.addEventListener('storage',e=>{
  if(e.key===reviewKey||e.key===null){loadProgress();syncProgress()}
});
loadProgress();
syncProgress();
