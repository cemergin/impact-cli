import json
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch

from impact_cli.layout import layout
from impact_cli.patches import patches
from impact_cli.render import report_files, review_ids
from impact_cli.graph import compare
from impact_cli.syntax import parse


class Board(unittest.TestCase):
    def test_long_chain_with_branches_and_recursion(self):
        src = b"""@app.get('/a')
def api(): return service()
def service(): return left()+right()
def left(): return changed()
def right(): return changed()
def changed(): return downstream()
def downstream(): return changed()
"""
        data = compare({}, {"api.py": parse("api.py", src)}, ["api.py"], 20)
        side = data["after"]
        result = layout(side)
        self.assertEqual(result["levels"], 6)
        self.assertEqual(len(result["cards"]), 7)
        self.assertEqual(len(result["links"]), 8)
        self.assertEqual(sum(route is None for _, _, route in result["links"]), 1)
        self.assertEqual(result, layout(json.loads(json.dumps(side, sort_keys=True))))
        self.assertEqual(
            len(result["cards"]), len({(x, y) for _, x, y, _ in result["cards"]})
        )

    def test_diff_is_source_text_only_in_board(self):
        old = b"def amount(): return 1\n"
        new = b"def amount(): return '</script><img src=x onerror=alert(1)>'\n"
        path = "pricing #1.py"
        data = compare({path: parse(path, old)}, {path: parse(path, new)}, [path], 20)
        data.update(base="a", head="b")
        source = patches({path: (old, new)})
        self.assertEqual(source[path]["added"], 1)
        self.assertEqual(source[path]["removed"], 1)
        files = report_files(data, source)
        self.assertNotIn(b"</script><img", files["board.html"])
        self.assertIn(b"onerror=alert", files["board.html"])
        for name, raw in files.items():
            if name != "board.html":
                self.assertNotIn(b"onerror=alert", raw)
        self.assertEqual(files, report_files(data, source))

    def test_context_between_hunks_is_local_numbered_and_colored(self):
        path = "demo.py"
        middle = (
            b"one = 1\n\npass\n# hidden caf\xc3\xa9\r\nvalue = 42\npass\npass\npass\n"
        )
        old = b"start = 0\n" + middle + b"end = 1\n"
        new = b"start = 2\nmore = 0\n" + middle + b"end = 3\n"
        source = patches({path: (old, new)})
        diff = source[path]
        self.assertEqual(
            diff["gaps"], [[5, 6, [" # hidden café\r\n", " value = 42\n"]]]
        )
        self.assertIn((8, 10, "num"), diff["colors"]["after"][7])
        self.assertEqual((diff["added"], diff["removed"]), (3, 2))
        data = compare({path: parse(path, old)}, {path: parse(path, new)}, [path], 20)
        data.update(base="a", head="b")
        files = report_files(data, source)
        for name, raw in files.items():
            self.assertEqual(b"hidden caf" in raw, name == "board.html")

    def test_context_budget_prioritizes_edits_in_every_file(self):
        middle = b"pass\n" * 1000
        old = b"x = 1\n" + middle + b"y = 2\n"
        new = b"x = 3\n" + middle + b"y = 4\n"
        with patch("impact_cli.patches.MAX_PATCH_BYTES", 1000):
            result = patches({"a.py": (old, new), "b.py": (b"", b"pass\n")})
        self.assertEqual(result["a.py"]["gaps"], [None])
        self.assertEqual(result["b.py"]["added"], 1)

    def test_review_keeps_context_out_of_reverse_slice(self):
        path = "billing.py"
        helpers = b"def apply(): pass\ndef wrap(): return apply()\n"
        old = parse(path, helpers + b"def charge(): return apply()")
        new = parse(path, helpers + b"def charge(): return wrap()")
        data = compare({path: old}, {path: new}, [path], 20)
        self.assertEqual(
            data["indirect_calls"],
            {"billing.py#charge": {"billing.py#apply": "billing.py#wrap"}},
        )
        for side, target in (("before", "apply"), ("after", "wrap")):
            g = data[side]
            self.assertEqual(list(g["nodes"]), ["billing.py#charge"])
            self.assertEqual(g["edges"], [])
            self.assertEqual(
                g["direct_calls"]["billing.py#charge"],
                [(path + "#" + target, 3, "local")],
            )
            self.assertEqual(g["call_targets"][path + "#" + target]["label"], target)
        removed = parse(path, helpers + b"def charge(): pass")
        data = compare({path: old}, {path: removed}, [path], 20)
        self.assertEqual(data["indirect_calls"], {})

    def test_offline_review_embeds_assets_and_treats_title_as_data(self):
        data = compare({}, {}, [], 20)
        data.update(base="a", head="b", pr_title="</script><script>alert(9)</script>")
        board = report_files(data)["board.html"].decode()
        self.assertNotIn("</script><script>alert(9)", board)
        self.assertNotIn("/*walkthrough", board)
        self.assertIn("function initWalkthrough()", board)
        self.assertIn('id="walk"', board)
        self.assertIn("<main hidden>", board)
        self.assertIn(".currentCard{", board)
        self.assertNotIn("/*prompt*/", board)
        for name in (
            "copyPrompt",
            "drawModuleMap",
            "boundarySites",
            "diffKey",
            "dialog.onclick",
            "manualPrompt",
        ):
            self.assertIn(name, board)

    @unittest.skipUnless(shutil.which("node"), "Node is needed to run browser logic")
    def test_module_layout_handles_cycles_and_disconnected_groups(self):
        script = (Path(__file__).parents[1] / "src/impact_cli/structure.js").read_text()
        setup = "const report={unmapped:[]},ResizeObserver=class{};"
        harness = """
const assert=require('node:assert/strict');
const nodes=['one','two','three','four'].map(id=>({id}));
const edges=[[0,1],[1,2],[2,0],[1,1]].map(([a,b])=>({source:nodes[a].id,target:nodes[b].id}));
const cols=moduleColumns(nodes,edges);
assert.deepEqual(cols.map(col=>col.map(n=>n.id)),[['one','four'],['two'],['three']]);
assert.deepEqual(moduleColumns(nodes,edges),cols);
assert.deepEqual(moduleColumns(nodes,[]),[nodes]);
assert.deepEqual(moduleColumns(nodes,edges.concat([
  {source:'missing',target:'one'},{source:'four',target:'missing'}
])),cols);
const $=()=>({hidden:false}),matchMedia=()=>({matches:false});
const grid={clientWidth:900,classList:{contains:()=>false},getBoundingClientRect:()=>({})};
moduleDrawing={grid,svg:{replaceChildren(){}},buttons:new Map(),links:[[edges[0],{}]]};
drawModuleMap();
"""
        subprocess.run(
            ["node", "-"], input=setup + script + "\n" + harness, text=True, check=True
        )

    @unittest.skipUnless(shutil.which("node"), "Node is needed to run browser logic")
    def test_board_prompts_and_quality_in_minimal_report(self):
        root = Path(__file__).parents[1] / "src/impact_cli"
        scripts = "\n".join(
            (root / path).read_text() for path in ("walkthrough.js", "prompt.js")
        )
        template = dict(
            intents={"explain": "Explain", "review": "Review", "tests": "Test"},
            guidance="Safety",
            questions="Questions",
        )
        setup = """
const assert=require('node:assert/strict'),patches=new Map();
const side={nodes:{a:{},b:{}},edges:[['a','b',9,'local']],entries:[],test_callers:{},
  direct_calls:{a:[['b',9,'local'],['b',3,'local'],['c',11,'local']]},
  call_targets:{c:{path:'lib.js',line:2,last:5}}};
const report={base:'a',head:'b',before:{...side,direct_calls:{}},after:side,
  changes:{a:'edited',b:'added'},reading_order:['b','a'],changed_files:[]};
let structure, moduleSide='after';
const labels=[], $=()=>({}),put=(p,tag,text)=>{labels.push(text);return {}};
"""
        harness = """
assert.equal(focusKey,'b');
assert.match(symbolPrompt('missing'),/Details unavailable/);
assert.ok(symbolPrompt('c').includes('a (L11)'));
assert.ok(symbolPrompt('b').includes('Called by (1)** a (L3, L9)'));
assert.ok(!symbolPrompt('b','before').includes('L3'));
structure={module_graph:{after:{}}};
assert.ok(modulePrompt(null,{tests:2}).includes('\\n- 2 distinct test callers'));
for(const intent of ['explain','review','tests']){
  const text=formatPrompt('body',intent);
  assert.equal(text.split('\\n')[0],promptTemplate.intents[intent]);
  assert.equal(text.includes('Questions'),intent==='explain');
  assert.ok(text.includes('Safety'));
}
qualityPanel({before:{},after:{},mutations:[],ranking:[
  {before:37.591,crap:45.261},{before:null,crap:35},{before:null,crap:null,cc:4}
]});
assert.ok(labels.some(s=>s.includes('37.59 → 45.26')));
assert.ok(labels.some(s=>s.includes('35.00')));
assert.ok(labels.some(s=>s.includes('CC only 4')));
assert.ok(labels.some(s=>s.includes('Lower is better')));
"""
        subprocess.run(
            ["node", "-"],
            input=setup
            + scripts.replace("/*PROMPT_TEMPLATE*/", json.dumps(template))
            + harness,
            text=True,
            check=True,
        )

    @unittest.skipUnless(shutil.which("node"), "Node is needed to run browser logic")
    def test_board_prefers_a_certain_path_over_a_shorter_possible_one(self):
        root = Path(__file__).parents[1] / "src/impact_cli"
        setup = """
const assert=require('node:assert/strict'),patches=new Map(),$=()=>({});
const nodes=Object.fromEntries(['api','one','two','base','first','other'].map(k=>[k,{}]));
const side={nodes,entries:[{kind:'http',name:'GET /a',path:['api']},{kind:'http',name:'GET /b',path:['other']}],
  test_callers:{},edges:[['api','base',1,'receiver'],['base','first',2,'possible'],['other','base',3,'receiver'],
  ['api','one',4,'local'],['one','two',5,'local'],['two','first',6,'receiver']]};
const report={before:side,after:side,changes:{first:'edited'},reading_order:['first'],changed_files:[]};
"""
        harness = """
const [a,b]=pathsTo(proposed,'first').paths;
assert.deepEqual(a.steps,['api','one','two','first']);
assert.equal(a.possible,false);
assert.deepEqual(b.steps,['other','base','first']);
assert.equal(b.possible,true);
"""
        subprocess.run(
            ["node", "-"],
            input=setup + (root / "walkthrough.js").read_text() + harness,
            text=True,
            check=True,
        )

    def test_added_removed_and_no_newline(self):
        cases = {
            "new": (b"", b"new"),
            "gone": (b"gone\n", b""),
            "binary": (b"\0", b"a"),
            "bad": (b"\xff", b"b"),
            "empty": (b"", b""),
        }
        diffs = patches(cases)
        self.assertEqual(diffs["new"]["hunks"], [[0, 1, ["+new"]]])
        self.assertEqual(diffs["gone"]["hunks"], [[1, 0, ["-gone\n"]]])
        self.assertEqual(diffs["empty"]["hunks"], [])
        self.assertIn("notice", diffs["binary"])
        self.assertIn("notice", diffs["bad"])

    @unittest.skipUnless(shutil.which("node"), "Node is needed to run browser logic")
    def test_inline_limit_counts_all_hunks_and_only_selected_edits(self):
        script = (Path(__file__).parents[1] / "src/impact_cli/diff.js").read_text()
        setup = r"""
const assert=require('node:assert/strict');
const $=()=>null;
const changes={};
const report={before:{nodes:{key:{line:2,last:200}}},after:{nodes:{key:{line:2,last:200}}}};
"""
        harness = r"""
const testPatch={hunks:[[2,2,['+one',' a',' b',' c','+two',' d',' e',' f']],
  [11,13,[' j',' k',' l','+three']]],gaps:[[8,10,[' g',' h',' i']]]};
const folded=inlineChanges(testPatch).rows;
assert.deepEqual(folded.map(r=>r.value??'…'),['+one',' a','…',' c','+two',' d','…',' l','+three']);
const expanded=folded.flatMap(r=>r.hidden?.flatMap(i=>i.gap?[...patchRows(i.gap)]:i)??r);
assert.deepEqual(expanded.map(r=>r.next),Array.from({length:15},(_,i)=>i+2));
assert.deepEqual(expanded.filter(r=>!r.match).map(r=>r.value.trim()).join(''),'abcdefghijkl');
assert.deepEqual(expanded.filter(r=>!r.match).map(r=>r.old),Array.from({length:12},(_,i)=>i+2));
for(const count of [1,29,30,31,80]){
  const lines=Array.from({length:count-1},(_,i)=>'+edit '+i);
  const patch={hunks:[[1,1,['-outside','+outside','-first',' context']],
    [12,12,[' context',...lines,' context']],[220,220,['+unrelated']]]};
  const preview=inlineChanges(patch,'key');
  assert.equal(preview.added,count-1);
  assert.equal(preview.removed,1);
  const visible=preview.rows.filter(r=>r?.match).map(r=>r.value);
  assert.deepEqual(visible,['-first',...lines].slice(0,30));
}
"""
        subprocess.run(
            ["node", "-"], input=setup + script + "\n" + harness, text=True, check=True
        )

    @unittest.skipUnless(shutil.which("node"), "Node is needed to run browser logic")
    def test_folded_levels_route_through_original_slots(self):
        script = (Path(__file__).parents[1] / "src/impact_cli/map.js").read_text()
        setup = "const $=()=>({});\n"
        harness = r"""
const assert=require('node:assert/strict');
const normal=columnLayout(4,new Set());
const folded=columnLayout(4,new Set([1,2]));
assert.deepEqual(columnLayout(0,new Set()),[]);
assert.deepEqual(normal.map(c=>c.x),[30,338,646,954]);
assert.deepEqual(folded.map(c=>c.x),[30,334,398,466]);
assert.deepEqual(folded.map(c=>c.width),[248,12,12,248]);
const pos=i=>({col:i,x:folded[i].x,y:90});
const path=wirePath(pos(0),pos(3),[100,180],folded,320);
assert.ok(path.includes('334 120 h12')&&path.includes('398 200 h12'));
assert.ok(path.endsWith('464 90'));
assert.ok(wirePath(pos(1),pos(2),[],folded,320).startsWith('M346 90'));
assert.equal(wirePath(pos(2),pos(1),null,folded,320),'M410 90 h18 V302 H318 V90 H332');
assert.deepEqual(columnLayout(4,new Set()),normal);
"""
        subprocess.run(
            ["node", "-"], input=setup + script + "\n" + harness, text=True, check=True
        )

    def test_review_ids_distinguish_paths_and_both_revisions(self):
        data = {"changed_files": ["a.py", "b.py"]}
        old = {"a.py": "old", "b.py": "old"}
        new = {"a.py": "new", "b.py": "new"}
        ids = review_ids(data, (old, new))
        self.assertNotEqual(ids[0], ids[1])
        old["a.py"] = "updated base"
        current = review_ids(data, (old, new))
        self.assertNotEqual(ids[0], current[0])
        self.assertEqual(ids[1], current[1])

    @unittest.skipUnless(shutil.which("node"), "Node is needed to run browser logic")
    def test_review_marks_are_local_scoped_and_resilient(self):
        script = (Path(__file__).parents[1] / "src/impact_cli/progress.js").read_text()
        setup = r"""
const assert=require("node:assert/strict");
const storage=new Map();
const localStorage={getItem:key=>storage.get(key),setItem:(key,val)=>storage.set(key,val)};
const window={addEventListener(){}},document={querySelectorAll:()=>[]};
let box;
const put=(p,tag)=>tag==="input"?box:{};
function openBoard(number,reviewIds){
  const report={project:"org/demo",pr_number:number,changed_files:["a.py","b.py"]};
"""
        harness = r"""
  const toggle=(path,checked)=>{
    const parent={};
    box={dataset:{},setAttribute(){}};
    reviewCheckbox(parent,path);
    box.checked=checked;box.onchange();
  };
  return {reviewed,toggle};
}
const first=openBoard(1,["a1","b1"]);
first.toggle("a.py",true);first.toggle("b.py",true);
assert.equal(openBoard(1,["a1","b1"]).reviewed.size,2);
assert.equal(openBoard(2,["a1","b1"]).reviewed.size,0);
const next=openBoard(1,["a2","b1"]);
assert.deepEqual([...next.reviewed],["b1"]);
next.toggle("b.py",false);
assert.equal(openBoard(1,["a2","b1"]).reviewed.size,0);
localStorage.getItem=()=>{throw Error("Storage disabled")};
localStorage.setItem=localStorage.getItem;
const offline=openBoard(1,["a1","b1"]);
offline.toggle("a.py",true);
assert.equal(offline.reviewed.size,1);
"""
        subprocess.run(
            ["node", "-"], input=setup + script + "\n" + harness, text=True, check=True
        )

    def test_no_huge_payload(self):
        with patch("impact_cli.patches.MAX_PATCH_BYTES", 10):
            self.assertIn("notice", patches({"x": (b"", b"a" * 500)})["x"])
