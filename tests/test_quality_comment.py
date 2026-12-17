"""Exercise the exact publisher script without credentials or a network."""

import json
from pathlib import Path
import shutil
import subprocess
from textwrap import dedent
import unittest


@unittest.skipUnless(shutil.which("node"), "Node is required for GitHub Actions")
class Publisher(unittest.TestCase):
    def test_scoped_create_update_stale_and_fork(self):
        workflow = Path(__file__).parents[1] / ".github/workflows/quality-comment.yml"
        body = dedent(workflow.read_text().split("script: |\n", 1)[1])
        self.assertNotIn("actions/checkout", workflow.read_text())
        script = """
const assert=require('node:assert/strict');
const AsyncFunction=Object.getPrototypeOf(async function(){}).constructor;
const publish=new AsyncFunction('github','context','require',SCRIPT);
const pr={number:5,state:'open',base:{sha:'target'},head:{sha:'abc',repo:{id:9}}};
const q={base:'base',head:'abc',added:3,deleted:1,python_files:1,
  before:{erosion:null,verbosity:0.04},after:{erosion:0.2,verbosity:0.03},
  ranking:[{function:'@evil [link](url)',path:'demo.py',line:1,before:3,crap:5}],
  mutations:[{outcome:'killed'},{outcome:'timeout'}]};
const fs={lstatSync:()=>({isFile:()=>true,size:1024}),readFileSync:()=>JSON.stringify(q)};
const context={repo:{owner:'a',repo:'b'},payload:{pull_request:pr},runId:123,serverUrl:'https://github.com'};
const comments=[{body:'<!-- impact-cli:quality:v1 -->',user:{login:'someone'}}];
let writes=0;
const github={paginate:async()=>comments,rest:{
  pulls:{get:async()=>({data:pr}),list:async()=>({data:[pr]})},
  repos:{compareCommitsWithBasehead:async()=>({data:{merge_base_commit:{sha:'base'}}})},
  issues:{
    createComment:async p=>{writes++;comments.push({...p,id:42,user:{login:'github-actions[bot]'}})},
    updateComment:async p=>{writes++;assert.equal(p.comment_id,42);comments[1].body=p.body}
  }
}};
(async()=>{
 const run=()=>publish(github,context,()=>fs);
 await run();await run();assert.equal(writes,1);assert.equal(comments.length,2);
 assert(!comments[1].body.includes('@evil'));assert(comments[1].body.includes('1/1 killed'));
 q.head='other';q.added=80;await run();assert.equal(writes,1);
 q.head='abc';q.base='other';await run();assert.equal(writes,1);
 q.base='base';context.payload={workflow_run:{path:'.github/workflows/quality.yml',head_sha:'abc',head_repository:{id:9,owner:{login:'fork'}},head_branch:'topic',id:456}};
 await run();assert.equal(writes,2);assert(comments[1].body.includes('+80'));
 pr.state='closed';q.added=99;await run();assert.equal(writes,2);
})().catch(e=>{console.error(e);process.exitCode=1})
"""
        subprocess.run(
            ["node", "-"],
            input=script.replace("SCRIPT", json.dumps(body)),
            text=True,
            check=True,
        )
