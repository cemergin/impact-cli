// The complete declaration index is separate from the bounded two-hop review.
const classStyles={
  implements:{label:'Implements',color:'#7553ba',triangle:true,dash:[7,4]},
  extends:{label:'Extends',color:'#265893',triangle:true},
  association:{label:'DB relation',color:'#bf5420'},
  field:{label:'Field',color:'#04766e'},
  dependency:{label:'Uses',color:'#56718b',dash:[5,4]},
  nested:{label:'Nested in',color:'#956323',dash:[2,4]},
  calls:{label:'Calls',color:'#c02f73'},
};
const classGroup=kind=>kind in classStyles?kind:kind.includes('-to-')?'association':kind==='nested in'?'nested':'dependency';
const classKey=n=>n.path+'#'+n.name;
function classSnapshot(data,side,changes){
  const nodes=new Map();
  data.nodes.forEach(([path,name,test,before,after],id)=>{
    const version=side?after:before;
    if(!version)return;
    const n={id,path,name,test,kind:version[0],line:version[1],incoming:[],outgoing:[]};
    n.change=changes[classKey(n)];
    nodes.set(id,n);
  });
  for(const [a,b,kind,field,before,after] of data.edges){
    const lines=side?after:before;
    if(!lines.length)continue;
    const edge={a,b,kind,field,lines,group:classGroup(kind)};
    nodes.get(a).outgoing.push(edge);nodes.get(b).incoming.push(edge);
  }
  return {nodes};
}

// Functions outside a type get one card per file, so every change has a place.
function addChangedCode(graph,side,order){
  const cards=new Map([...graph.nodes.values()].map(n=>[classKey(n),n])),owners=new Map();
  let id=Math.max(-1,...graph.nodes.keys())+1;
  for(const key of order){
    const fn=side.nodes[key];
    if(!fn)continue;
    const owner=fn.path+'#'+fn.label.split('.').slice(0,-1).join('.');
    let card=cards.get(owner)||cards.get(fn.path);
    if(!card){
      card={id:id++,path:fn.path,name:fn.path.split('/').at(-1),test:fn.test,kind:'file',line:fn.line,incoming:[],outgoing:[]};
      cards.set(fn.path,card);graph.nodes.set(card.id,card);
    }
    card.methods??=[];card.methods.push(key);owners.set(key,card);
  }
  for(const card of new Set(owners.values())){
    const kinds=new Set(card.methods.map(k=>side.nodes[k].change));
    card.change??=card.kind==='file'&&kinds.size===1&&!kinds.has('relinked')?[...kinds][0]:'edited';
  }
  const calls=new Map();
  for(const [a,b,line,via] of side.edges){
    const from=owners.get(a),to=owners.get(b);
    if(!from||!to||from===to||via==='possible')continue;
    const key=from.id+'/'+to.id;
    if(!calls.has(key))calls.set(key,{a:from.id,b:to.id,kind:'calls',field:'',lines:[],group:'calls'});
    const edge=calls.get(key);
    if(!edge.lines.includes(line))edge.lines.push(line);
  }
  for(const edge of calls.values()){
    edge.lines.sort((a,b)=>a-b);
    graph.nodes.get(edge.a).outgoing.push(edge);graph.nodes.get(edge.b).incoming.push(edge);
  }
}

function classScope(graph,scope,root,tests,groups){
  const ids=new Set();
  function add(id){
    const n=graph.nodes.get(id);
    if(n&&(tests||!n.test))ids.add(id);
  }
  if(scope==='focus'){
    add(root);
    const n=graph.nodes.get(root);
    if(n&&ids.has(root)){
      n.incoming.forEach(e=>add(e.a));
      n.outgoing.forEach(e=>{
        add(e.b);
        // Peers implementing the same interface belong on the same canvas.
        if(e.kind==='implements'&&ids.has(e.b)){
          for(const peer of graph.nodes.get(e.b).incoming)if(peer.kind==='implements')add(peer.a);
        }
      });
    }
  }else{
    for(const n of graph.nodes.values()){
      if((scope==='all'&&n.kind!=='file')||(scope==='entities'&&n.kind==='entity'))add(n.id);
      if(scope!=='changes'||!n.change||(!tests&&n.test))continue;
      add(n.id);
      for(const e of n.outgoing){
        if(['implements','extends','association'].includes(e.group))add(e.b);
      }
    }
  }
  const nodes=[...ids].map(id=>graph.nodes.get(id));
  const edges=nodes.flatMap(n=>n.outgoing.filter(e=>ids.has(e.b)&&groups.has(e.group)));
  return {nodes,edges};
}

const classW=240,classH=102;
function classLayout(nodes,edges,root=null){
  // Dense repository maps stay in stable path order. Zooming never runs a
  // physics simulation or changes which card a pointer is over.
  const items=[...nodes].sort((a,b)=>a.id-b.id);
  const pos=new Map(),dx=333,dy=143;
  if(root!=null&&items.length<=32&&items.some(n=>n.id===root)){
    const to=new Set(edges.filter(e=>e.a===root).map(e=>e.b));
    const from=new Set(edges.filter(e=>e.b===root).map(e=>e.a));
    const cols=[[],[root],[]];
    for(const {id} of items)if(id!==root)cols[to.has(id)?2:from.has(id)?0:1].push(id);
    for(const [i,col] of cols.entries()){
      col.forEach((id,j)=>pos.set(id,{x:i*(classW+177),y:(j-(col.length-1)/2)*122}));
    }
    return pos;
  }
  if(items.length>100||!edges.length){
    const cols=Math.max(1,Math.ceil(Math.sqrt(items.length*.8)));
    items.forEach(({id},i)=>pos.set(id,{x:(i%cols)*dx,y:Math.floor(i/cols)*dy}));
    return pos;
  }
  const next=new Map(items.map(n=>[n.id,new Set()]));
  const prev=new Map(items.map(n=>[n.id,new Set()]));
  for(const {a,b} of edges)if(a!==b){next.get(a).add(b);prev.get(b).add(a)}
  const rank=new Map(),visiting=new Set();
  function level(id){
    if(rank.has(id))return rank.get(id);
    visiting.add(id);
    let depth=0;
    for(const to of next.get(id))if(!visiting.has(to))depth=Math.max(depth,1+level(to));
    visiting.delete(id);rank.set(id,depth);
    return depth;
  }
  for(const n of items)level(n.id);
  const max=Math.max(...rank.values());
  const cols=Array.from({length:Math.min(max+1,Math.ceil(Math.sqrt(items.length)))},()=>[]);
  const isolated=[];
  for(const {id} of items){
    if(!next.get(id).size&&!prev.get(id).size)isolated.push(id);
    else cols[Math.round((max-rank.get(id))*(cols.length-1)/(max||1))].push(id);
  }
  // Sweep each layer toward its neighbors' average vertical position.
  const row=new Map();
  function order(col,adj){
    const score=id=>{
      const near=[...adj.get(id)].filter(k=>row.has(k));
      return near.length?near.reduce((sum,k)=>sum+row.get(k),0)/near.length:row.get(id)||0;
    };
    col.sort((a,b)=>score(a)-score(b)||a-b);
    col.forEach((id,i)=>row.set(id,i-(col.length-1)/2));
  }
  for(let i=0;i<2;i++){
    for(const col of cols)order(col,prev);
    for(const col of [...cols].reverse())order(col,next);
  }
  const height=Math.max(...cols.map(col=>col.length));
  cols.forEach((col,x)=>col.forEach(id=>pos.set(id,{x:x*dx,y:(row.get(id)+(height-1)/2)*dy})));
  isolated.forEach((id,i)=>pos.set(id,{x:i%cols.length*dx,y:(height+Math.floor(i/cols.length))*dy}));
  return pos;
}

// Split large sets at directory boundaries. Keep all declarations reachable,
// even when generated classes share one directory or a single source file.
function classFolders(nodes,edges){
  function split(items){
    const parts=items.map(n=>n.path.split('/').slice(0,-1));
    let depth=0;
    while(parts[0][depth]&&parts.every(p=>p[depth]===parts[0][depth]))depth++;
    const buckets=new Map();
    for(const [i,node] of items.entries()){
      const key=parts[i][depth]||'.';
      if(!buckets.has(key))buckets.set(key,[]);
      buckets.get(key).push(node);
    }
    if(buckets.size<2||buckets.size>20){
      const sorted=[...items].sort((a,b)=>keyOrder(a.name,b.name)||a.id-b.id);
      const size=Math.max(40,Math.ceil(items.length/10)),out=[];
      for(let i=0;i<sorted.length;i+=size){
        const members=sorted.slice(i,i+size);
        out.push({name:members[0].name.slice(0,6)+' … '+members.at(-1).name.slice(0,6),members,kind:'Name range'});
      }
      return out;
    }
    return [...buckets].map(([name,members])=>({name:name==='.'?(parts[0][depth-1]||'Root files'):name,members,kind:'Folder'}));
  }
  const folders=split(nodes);
  while(folders.length<8){
    const big=folders.reduce((a,b)=>a.members.length>=b.members.length?a:b);
    if(big.members.length<=100)break;
    const children=split(big.members);
    if(children.length+folders.length>17)break;
    folders.splice(folders.indexOf(big),1,...children);
  }
  const parent=new Map(),pairs=new Map();
  folders.forEach((f,i)=>{
    f.id=-1-i;f.outgoing=[];f.incoming=[];f.changed=f.members.filter(n=>n.change).length;
    for(const n of f.members)parent.set(n.id,f.id);
  });
  for(const e of edges){
    const a=parent.get(e.a),b=parent.get(e.b);
    if(a===b)continue;
    const key=a+'/'+b;
    if(!pairs.has(key))pairs.set(key,{a,b,group:'dependency',kind:'links',count:0});
    pairs.get(key).count++;
  }
  return {nodes:folders,edges:[...pairs.values()]};
}
