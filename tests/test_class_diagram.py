import json
from pathlib import Path
import shutil
import subprocess
import unittest

from impact_cli.graph import compare
from impact_cli.render import report_files
from impact_cli.store import decode, encode
from impact_cli.syntax import parse

ROOT = Path(__file__).parents[1]


def analyze(old, new, cached=False):
    def units(files):
        result = {k: parse(k, source.encode()) for k, source in files.items()}
        if cached:
            return {p: decode(encode(unit)) for p, unit in result.items()}
        return result

    diagram = {}
    paths = sorted(p for p in old.keys() | new.keys() if old.get(p) != new.get(p))
    data = compare(units(old), units(new), paths, 1, diagram=diagram)
    data.update(base="base", head="head")
    return data, diagram


def edges(diagram, side=-1):
    nodes = diagram["nodes"]
    return {
        (nodes[a][1], nodes[b][1], kind, prop): e[side]
        for e in diagram["edges"]
        for a, b, kind, prop in [e[:4]]
        if e[side]
    }


class ClassDiagramTests(unittest.TestCase):
    def test_shared_contract_and_database_fields_across_revisions(self):
        path = "Billing.kt"
        src = (ROOT / "examples" / path).read_text()
        old = {path: src}
        new = {
            path: src.replace(
                "@ManyToOne val customer: Customer", "val customer: Customer"
            )
        }
        data, diagram = analyze(old, new)
        self.assertEqual(diagram, analyze(old, new, True)[1])
        before, after = edges(diagram, -2), edges(diagram)
        self.assertIn(("Invoice", "Customer", "many-to-one", "customer"), before)
        self.assertNotIn(("Invoice", "Customer", "many-to-one", "customer"), after)
        self.assertIn(("Invoice", "Customer", "field", "customer"), after)
        self.assertIn(("Statement", "Invoice", "one-to-many", "invoices"), after)
        self.assertIn(("Invoice", "Record", "extends", ""), after)
        self.assertIn(("Subscription", "Payable", "implements", ""), after)
        self.assertNotIn("Billing.kt#Subscription", data["type_graph"]["changes"])
        self.assertNotIn(
            "Billing.kt#Subscription", data["type_graph"]["after"]["nodes"]
        )
        self.assertEqual(
            next(n for n in diagram["nodes"] if n[1] == "Invoice")[4][0], "entity"
        )

    def test_unchanged_graph_includes_isolates_and_never_guesses_ids(self):
        files = {
            "m.kt": """class A
// @Entity
class B(val aId: Long, a: A) {
    fun run() {
        val x: A = a
    }
}
class Isolated
"""
        }
        data, diagram = analyze(files, files)
        self.assertFalse(data["type_graph"]["changes"])
        self.assertEqual([n[1] for n in diagram["nodes"]], ["A", "B", "Isolated"])
        self.assertEqual(diagram["nodes"][1][4][0], "class")
        self.assertEqual(set(edges(diagram)), {("B", "A", "uses", "")})
        self.assertEqual(edges(diagram), edges(diagram, -2))

    def test_cross_language_fields_self_edges_aliases_and_types(self):
        files = {
            "a.ts": "export interface K {} export class Account {}",
            "b.ts": """import {Account as A, K} from './a'
@Entity() export class Entry implements K {
  @ManyToOne(() => A) owner: A;
  parent?: Entry;
  label: string;
}
interface View { entry: Entry }""",
            "c.js": "class Base {} class Derived extends Base {}",
            "a.py": "class Item: pass\nclass Box:\n    items: list[Item]\n    def local(self):\n        other: Item\n",
        }
        _, diagram = analyze({}, files)
        links = edges(diagram)
        self.assertEqual(links["Entry", "Account", "many-to-one", "owner"], [3])
        self.assertIn(("Entry", "K", "implements", ""), links)
        self.assertIn(("Entry", "Entry", "field", "parent"), links)
        self.assertIn(("View", "Entry", "field", "entry"), links)
        self.assertIn(("Derived", "Base", "extends", ""), links)
        self.assertIn(("Box", "Item", "field", "items"), links)
        self.assertNotIn(("Box", "Item", "field", "other"), links)
        self.assertFalse(edges(diagram, -2))
        _, removed = analyze(files, {})
        self.assertEqual(edges(removed, -2), links)
        self.assertFalse(edges(removed))

    def test_offline_index_is_data_and_not_in_shared_outputs(self):
        files = {"danger</script><script>alert(1)</script>.py": "class Hidden: pass"}
        data, diagram = analyze(files, files)
        output = report_files(data, diagram=diagram)
        html = output["board.html"].decode()
        self.assertNotIn("</script><script>alert(1)", html)
        embedded = html.split('id="classData" type="application/json">')[1].split(
            "</script>"
        )[0]
        self.assertEqual(json.loads(embedded), json.loads(json.dumps(diagram)))
        self.assertNotIn(b"Hidden", output["impact.json"])
        self.assertNotIn(b"Hidden", output["after.mmd"])

    @unittest.skipUnless(shutil.which("node"), "Node is required for board logic")
    def test_scopes_and_deterministic_layout(self):
        src = (ROOT / "examples" / "Billing.kt").read_text()
        files = {
            "Billing.kt": src,
            "tests/Example.kt": "package example.billing\nclass Example(val item: Invoice)",
        }
        data, diagram = analyze({}, files)
        script = (ROOT / "src/impact_cli/class_layout.js").read_text()
        checks = """
const assert=require('node:assert/strict');
const graph=classSnapshot(data,1,changes),groups=new Set(Object.keys(classStyles));
assert.equal(classSnapshot(data,0,changes).nodes.size,0);
const root=[...graph.nodes.values()].find(n=>n.name==='Invoice').id;
const focus=classScope(graph,'focus',root,false,groups);
assert.ok(focus.nodes.some(n=>n.name==='Subscription'));
assert.ok(focus.nodes.some(n=>n.name==='Payable'));
assert.ok(focus.nodes.every(n=>!n.test));
assert.equal(classScope(graph,'all',null,true,groups).nodes.length,graph.nodes.size);
assert.equal(classScope(graph,'entities',null,false,groups).nodes.length,4);
groups.delete('association');
assert.ok(!classScope(graph,'focus',root,true,groups).edges.some(e=>e.group==='association'));
const nodes=Array.from({length:700},(_,id)=>({id,path:'src/'+(id%12)+'/index.ts',name:'Type'+id}));
const links=nodes.map(({id})=>({a:id,b:(id+1)%nodes.length}));
const folders=classFolders(nodes,links);
assert.equal(new Set(folders.nodes.flatMap(n=>n.members.map(m=>m.id))).size,700);
assert.ok(folders.edges.length>0);
for(const [ns,es,r] of [[focus.nodes,focus.edges,root],[nodes,links,null],[folders.nodes,folders.edges,null]]){
  const positions=classLayout(ns,es,r);
  assert.deepEqual(positions,classLayout(ns,es,r));
  assert.equal(new Set([...positions.values()].map(p=>JSON.stringify(p))).size,ns.length);
}
"""
        subprocess.run(
            ["node", "-"],
            input="const data="
            + json.dumps(diagram)
            + ",changes="
            + json.dumps(data["type_graph"]["changes"])
            + ";\n"
            + script
            + checks,
            check=True,
            text=True,
        )

    @unittest.skipUnless(shutil.which("node"), "Node is required for board logic")
    def test_changed_functions_have_cards_and_call_links(self):
        files = {
            "a.py": "from b import helper\nclass Box:\n    def run(self): return helper()\n",
            "b.py": "def helper(): return other()\ndef other(): return 1\n",
        }
        data, diagram = analyze({}, files)
        script = (ROOT / "src/impact_cli/class_layout.js").read_text()
        checks = """
const assert=require('node:assert/strict');
const graph=classSnapshot(data,1,changes);
addChangedCode(graph,side,Object.keys(side.nodes));
const cards=[...graph.nodes.values()],box=cards.find(n=>n.name==='Box'),file=cards.find(n=>n.name==='b.py');
assert.deepEqual(box.methods,['a.py#Box.run']);
assert.deepEqual(file.methods,['b.py#helper','b.py#other']);
assert.equal(file.change,'added');
const kinds=new Set(Object.keys(classStyles)),view=classScope(graph,'changes',null,false,kinds);
assert.equal(view.nodes.length,2);
assert.deepEqual(view.edges.map(e=>[e.a,e.b,e.kind,e.lines]),[[box.id,file.id,'calls',[3]]]);
kinds.delete('calls');
assert.equal(classScope(graph,'changes',null,false,kinds).edges.length,0);
"""
        subprocess.run(
            ["node", "-"],
            input="const data="
            + json.dumps(diagram)
            + ",side="
            + json.dumps(data["after"])
            + ",changes="
            + json.dumps(data["type_graph"]["changes"])
            + ";\n"
            + script
            + checks,
            check=True,
            text=True,
        )
