import json
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch

from impact_cli.graph import compare
from impact_cli.references import excerpts
from impact_cli.render import report_files, summary
from impact_cli.store import decode, encode
from impact_cli.syntax import parse


def comparison(old, new, cached=False):
    def units(files):
        result = {p: parse(p, source.encode()) for p, source in files.items()}
        if cached:
            return {p: decode(encode(u)) for p, u in result.items()}
        return result

    changed = sorted(p for p in old.keys() | new.keys() if old.get(p) != new.get(p))
    return compare(units(old), units(new), changed, 0)


class Navigation(unittest.TestCase):
    def test_definitions_use_utf8_spans_in_each_adapter(self):
        files = {
            "x.ts": "const café = () => 1;",
            "x.js": "const x = '🍊'; function pick() {}",
            "x.kt": "class Fruit {\n fun goûter() = 1\n}\n",
            "x.py": "@decorate\nasync def coût(): return 1",
        }
        data = comparison({}, files)
        for path, source in files.items():
            ((line, spans),) = data["after"]["definitions"][path].items()
            ((a, b, name, key),) = spans
            self.assertEqual(source.encode().splitlines()[line - 1][a:b].decode(), name)
            self.assertEqual(data["after"]["references"][key], [])
        self.assertIn(2, data["after"]["definitions"]["x.py"])

    def test_caller_sites_survive_depth_limit_and_use_their_own_revision(self):
        files = {
            "api.py": "def price(): return 1\n",
            "widget.py": "from api import price as cost\ndef show():\n    cost()\n    return cost()",
            "tests/test_api.py": "from api import price\ndef test_api(): price()",
        }
        new = {**files, "api.py": "def price(): return 2\n"}
        d = comparison(files, new)
        key = "api.py#price"
        self.assertNotIn("widget.py#show", d["after"]["nodes"])
        sites = d["after"]["references"][key]
        self.assertEqual(
            [(s["line"], s["test"]) for s in sites], [(2, True), (3, False), (4, False)]
        )
        removed = comparison(files, {**files, "api.py": "# gone"})
        self.assertEqual(removed["before"]["references"][key], sites)
        self.assertNotIn(key, removed["after"]["references"])
        self.assertEqual(
            json.dumps(d, sort_keys=True),
            json.dumps(comparison(files, new, True), sort_keys=True),
        )

    def test_local_excerpts_bounded_and_only_embedded_as_data(self):
        marker = "</script><script>secret()</script>/*PAYLOAD*/"
        files = {"x.py": f"def f(): return 1\ndef g():\n    return f() # {marker}\n"}
        data = comparison({}, files)
        data.update(base="a", head="b")
        params = (
            ".",
            ({}, {"x.py": "local-1"}),
            {"x.py": files["x.py"].encode()},
            data,
            {},
        )
        snippets = excerpts(*params)
        self.assertEqual(snippets["after"]["x.py"][3], [1, files["x.py"].splitlines()])
        self.assertIn(1, snippets["after"]["x.py"])
        with patch("impact_cli.references.MAX_PATCH_BYTES", 1):
            self.assertFalse(excerpts(*params)["after"])
        output = report_files(data, snippets=snippets)
        self.assertIn(b"secret()", output["board.html"])
        self.assertNotIn(marker.encode(), output["board.html"])
        self.assertNotIn(b"secret()", output["impact.json"])
        self.assertNotIn(
            "secret()",
            summary(
                data,
                {side: output[side + ".mmd"].decode() for side in ("before", "after")},
            ),
        )

    def test_kotlin_nested_and_imported_types_with_unchanged_consumers(self):
        base = "package shop\nsealed interface Choice {\n data class Yes(val ok: Boolean): Choice\n data object No: Choice\n}\n"
        caller = "package ui\nimport shop.Choice as C\nclass Screen {\n fun run(): C = C.Yes(true)\n fun none() = C.No\n}\n"
        old = {"base.kt": base, "part.kt": caller}
        new = {
            **old,
            "base.kt": base.replace("Boolean", "Int").replace("data object", "object"),
        }
        graph = comparison(old, new)["type_graph"]
        yes = "base.kt#Choice.Yes"
        self.assertEqual(graph["changes"][yes], "edited")
        self.assertNotIn("part.kt#Screen", graph["changes"])
        self.assertEqual(graph["after"]["nodes"][yes]["kind"], "data class")
        for side in ("before", "after"):
            edges = graph[side]["edges"]
            self.assertIn(("part.kt#Screen", yes, "constructs", 4), edges)
            self.assertIn(("part.kt#Screen", "base.kt#Choice.No", "member", 5), edges)
            self.assertIn((yes, "base.kt#Choice", "nested in", 3), edges)
            self.assertIn((yes, "base.kt#Choice", "implements", 3), edges)
        self.assertEqual(graph, comparison(old, new, True)["type_graph"])

    def test_ts_and_js_relationships_are_not_method_calls(self):
        files = {
            "base.ts": "export interface Base { code: number }",
            "x.ts": "import {Base as B} from './base'; export interface I extends B {}\nclass Item implements I {code=1}\ntype Batch = Item[]; function build(): Batch { return [new Item()] }",
            "x.js": "export class A {}\nclass B extends A {}\nconst x = () => new B()",
        }
        d = comparison({}, files)
        edges = d["type_graph"]["after"]["edges"]
        self.assertIn(("x.ts#I", "base.ts#Base", "extends", 1), edges)
        self.assertIn(("x.ts#Item", "x.ts#I", "implements", 2), edges)
        self.assertIn(("x.ts#Batch", "x.ts#Item", "uses", 3), edges)
        self.assertIn(("usage:x.ts#build", "x.ts#Item", "constructs", 3), edges)
        self.assertIn(("x.js#B", "x.js#A", "extends", 2), edges)
        self.assertIn(("usage:x.js#x", "x.js#B", "constructs", 3), edges)
        self.assertNotIn("x.ts#I", d["after"]["nodes"])
        self.assertFalse(comparison(files, files)["type_graph"]["changes"])

    def test_types_follow_two_directed_steps_per_revision(self):
        source = """class Far: pass
class Leaf: other: Far
class Old: leaf: Leaf
class New: leaf: Leaf
class Focus: dep: Old
class User: value: Focus
class Client: user: User
class Third: client: Client
class Sibling: shared: Old
"""
        old = {"tree.py": source}
        new = {"tree.py": source.replace("dep: Old", "dep: New")}
        graph = comparison(old, new)["type_graph"]
        self.assertEqual(graph["changes"], {"tree.py#Focus": "edited"})
        for side, dependency in (("before", "Old"), ("after", "New")):
            chain = ["Client", "User", "Focus", dependency, "Leaf"]
            self.assertEqual(
                set(graph[side]["nodes"]), {"tree.py#" + name for name in chain}
            )
            self.assertEqual(
                {(a, b) for a, b, _, _ in graph[side]["edges"]},
                {("tree.py#" + a, "tree.py#" + b) for a, b in zip(chain, chain[1:])},
            )
        self.assertEqual(graph, comparison(old, new, True)["type_graph"])

    @unittest.skipUnless(shutil.which("node"), "Node is needed to run board logic")
    def test_outer_cards_preserve_shared_paths_and_skip_cycles_and_hidden_branches(
        self,
    ):
        files = {
            "tree.py": """class Root:
    a: A
    b: B
    c: C
    d: D
    e: E
class A:
    root: Root
    x: Shared
    b: B
class B: x: Shared
class C: pass
class D: pass
class E: y: Extra
class Shared: pass
class Extra: pass
""",
            "tests/test_types.py": "from tree import A\nclass Trial: a: A",
        }
        graph = comparison({}, files)["type_graph"]
        script = (Path(__file__).parents[1] / "src/impact_cli/types.js").read_text()
        setup = """
const assert=require('node:assert/strict'), ResizeObserver=class{};
const keyOrder=(a,b)=>a.localeCompare(b);
"""
        harness = """
typeKey='tree.py#Root';
let branch=typeLevels(false);
assert.equal(branch.direct.length,5);
assert.deepEqual(branch.indirect.map(e=>e.id),['tree.py#Shared']);
assert.deepEqual([...branch.indirect[0].via.keys()],['tree.py#A','tree.py#B']);
expandedTypes.add('outgoing');
assert.deepEqual(typeLevels(false).indirect.map(e=>e.id),['tree.py#Shared','tree.py#Extra']);
assert.equal(typeLevels(true).indirect.length,0);
includeTestTypes=true;
assert.deepEqual(typeLevels(true).indirect.map(e=>e.id),['tests/test_types.py#Trial']);
"""
        subprocess.run(
            ["node", "-"],
            input="const report="
            + json.dumps({"type_graph": graph})
            + ";\n"
            + setup
            + script
            + harness,
            check=True,
            text=True,
        )

    def test_python_type_only_edit_aliases_and_removal(self):
        old = {
            "a.py": "from dataclasses import dataclass\n@dataclass\nclass Item: x:int\n",
            "b.py": "from a import Item as I\nclass Child(I): pass\ndef new() -> I: return I(1)\n",
            "c.py": "def other(): return Item()",
        }
        new = {**old, "a.py": old["a.py"].replace(":int", ":str")}
        d = comparison(old, new)
        self.assertEqual(d["changes"], {})
        graph = d["type_graph"]
        self.assertEqual(graph["changes"], {"a.py#Item": "edited"})
        self.assertEqual(graph["after"]["nodes"]["a.py#Item"]["kind"], "dataclass")
        self.assertEqual(
            graph["after"]["edges"],
            [
                ("b.py#Child", "a.py#Item", "extends", 2),
                ("usage:b.py#new", "a.py#Item", "constructs", 3),
                ("usage:b.py#new", "a.py#Item", "uses", 3),
            ],
        )
        removed = comparison(old, {"b.py": old["b.py"], "c.py": old["c.py"]})[
            "type_graph"
        ]
        self.assertEqual(removed["changes"]["a.py#Item"], "removed")
        self.assertFalse(removed["after"]["nodes"])

    @unittest.skipUnless(shutil.which("node"), "Node is needed to run board logic")
    def test_definition_links_select_revision_and_type_links_group_sites(self):
        root = Path(__file__).parents[1] / "src/impact_cli"
        files = {
            "x.py": "class Model: pass\ndef save(x: Model) -> Model:\n    return Model()\n",
            "tests/test_m.py": "from x import Model\ndef test_m(): Model()",
        }
        data = comparison(
            files,
            {
                "x.py": files["x.py"].replace("pass", "x:int").replace("save", "store"),
                "tests/test_m.py": files["tests/test_m.py"],
            },
        )
        setup = """
const assert=require('node:assert/strict'),changes={},$=()=>({}),ResizeObserver=class{};
const picked=[],buttons=[],plural=(n,label)=>n+' '+label;
function put(p,t,text){
  const b={text,append(){},setAttribute(){},classList:{add(){}}};
  if(t==='button')buttons.push(b);
  return b;
}
function bindReferences(button,...args){button.onclick=()=>picked.push(args)}
const keyOrder=(a,b)=>a.localeCompare(b);
"""
        harness = """
sourceText({},'x.py',2,null,'-def save(x: Model) -> Model:');
sourceText({},'x.py',null,2,'+def store(x: Model) -> Model:');
buttons.forEach(b=>b.onclick());
assert.deepEqual(picked,[['x.py#save','before'],['x.py#store','after']]);
typeKey='x.py#Model';
assert.deepEqual(typeLinks(true).map(x=>[x.id,x.lines]),[['usage:x.py#store',new Set([2,3])]]);
includeTestTypes=true;
assert.equal(typeLinks(true).length,2);
typeSide='before';
assert.ok(typeLinks(true).some(x=>x.id==='usage:x.py#save'));
"""
        scripts = "".join((root / f).read_text() for f in ("diff.js", "types.js"))
        subprocess.run(
            ["node", "-"],
            input="const report="
            + json.dumps(data)
            + ";\n"
            + setup
            + scripts
            + harness,
            check=True,
            text=True,
        )

    @unittest.skipUnless(shutil.which("node"), "Node is needed to run board logic")
    def test_review_shortcuts_resolve_nested_removed_and_referenced_types(self):
        old = {
            "x.py": """class Outer:
    class Inner:
        def gone(self): return 1
class Kept: pass
"""
        }
        new = {
            "x.py": """class Outer:
    def added(self): return 2
class Kept: pass
class Extra: pass
def make():
    return Extra(), Extra(), Outer()
def unrelated(): return 0
"""
        }
        graph = comparison(old, new)["type_graph"]
        script = (
            Path(__file__).parents[1] / "src/impact_cli/navigation.js"
        ).read_text()
        setup = """
const assert=require('node:assert/strict'), $=()=>({}), keyOrder=(a,b)=>a.localeCompare(b);
"""
        harness = """
const targets=(line,last,side='after')=>reviewTypes('x.py',line?{line,last}:null,side)
  .map(t=>[t.key,t.side]);
assert.deepEqual(targets(3,3,'before'),[['x.py#Outer.Inner','before']]);
assert.deepEqual(targets(2,2),[['x.py#Outer','after']]);
assert.deepEqual(targets(5,6),[['x.py#Extra','after'],['x.py#Outer','after']]);
assert.deepEqual(targets(7,7),[]);
assert.deepEqual(targets(null),[
  ['x.py#Extra','after'],['x.py#Outer','after'],['x.py#Outer.Inner','before']
]);
typeGraph=null;
assert.deepEqual(targets(2,2),[]);
"""
        subprocess.run(
            ["node", "-"],
            input="let typeGraph="
            + json.dumps(graph)
            + ";\n"
            + setup
            + script.replace("/*SITE_PREVIEWS*/", "{}")
            + harness,
            check=True,
            text=True,
        )
