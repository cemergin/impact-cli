import json
import unittest

from impact_cli.graph import compare
from impact_cli.patches import patches
from impact_cli.query import rows
from impact_cli.render import report_files
from impact_cli.structure import MAX_TREE_NODES, tree_lines
from impact_cli.syntax import parse


def analyze(old, new, configs=(None, None)):
    def units(files):
        return {
            p: parse(p, raw.encode())
            for p, raw in files.items()
            if p.endswith((".py", ".kt", ".ts", ".js"))
        }

    changed = sorted(p for p in old.keys() | new.keys() if old.get(p) != new.get(p))
    return compare(units(old), units(new), changed, 8, configs, trees=(old, new))


class Structure(unittest.TestCase):
    def test_roles_bounded_sites_and_separate_test_calls(self):
        methods = "".join(f"def a{i:02d}(): return cost()\n" for i in range(25))
        old = {
            "src/shop/pay.py": "from lib.price import cost\n" + methods,
            "lib/price.py": "def cost(): return 2\n",
            "tests/test_cost.py": "from shop.pay import z\ndef test_pay(): z()\n",
        }
        new = {
            **old,
            "docs/guide.md": "hello",
            "src/shop/pay.py": old["src/shop/pay.py"] + "def z(): return cost()\n",
        }
        data = analyze(old, new)
        graph = data["structure"]["module_graph"]["after"]
        nodes = {n["id"]: n for n in graph["nodes"]}
        self.assertEqual(nodes["shop"]["role"], "code")
        self.assertEqual(nodes["tests"]["role"], "tests")
        self.assertEqual(nodes["docs"]["role"], "support")
        self.assertEqual(nodes["shop"]["covered_by_tests"], 1)
        (edge,) = graph["edges"]
        self.assertEqual(
            (edge["calls"], edge["changed_calls"], len(edge["sites"])), (26, 1, 20)
        )
        self.assertEqual(
            edge["sites"][0][:3], ["src/shop/pay.py#z", "lib/price.py#cost", 27]
        )
        self.assertIn(edge["sites"][1][0], graph["site_nodes"])
        self.assertEqual(
            graph["test_edges"], [dict(source="tests", target="shop", calls=1, tests=1)]
        )
        self.assertEqual(data["structure"]["module_graph"]["before"]["test_edges"], [])
        self.assertEqual(
            graph,
            analyze(old, dict(reversed(list(new.items()))))["structure"][
                "module_graph"
            ]["after"],
        )

    def test_monorepo_dependencies_ignore_tests_and_preserve_ci_names(self):
        old = {
            "package.json": "",
            "packages/api/package.json": "",
            "packages/web/package.json": "",
            "packages/api/src/a.ts": "export function cost(){return 2}",
        }
        new = {
            **old,
            "packages/web/src/b.ts": "import {cost} from '../../api/src/a'; export function pay(){return cost()}",
            "packages/web/src/b.test.ts": "import {cost} from '../../api/src/a'; function test(){return cost()}",
        }
        d = analyze(old, new)
        s = d["structure"]
        self.assertEqual(s["containment"]["touched_modules"], ["packages/web"])
        self.assertEqual(s["module_graph"]["before"]["edges"], [])
        (edge,) = s["module_graph"]["after"]["edges"]
        self.assertEqual(
            (edge["source"], edge["target"], edge["calls"], edge["is_new"]),
            ("packages/web", "packages/api", 1, True),
        )
        self.assertEqual(d["new_module_edges"][0]["source"], ":packages:web")
        self.assertTrue(any(r.get("is_new") for r in rows(d, "structure", [])))
        cfg = {"modules": {"frontend": "packages/web/**"}}
        self.assertEqual(
            analyze(old, new, (cfg, cfg))["structure"]["containment"][
                "touched_modules"
            ],
            ["frontend"],
        )

    def test_packages_deletion_and_changed_folders(self):
        old = {
            "pyproject.toml": "",
            "src/pkg/a.py": "def a(): pass",
            "legacy/old.py": "def old(): pass",
        }
        new = {
            "pyproject.toml": "",
            "src/pkg/a.py": "def a(): return 0",
            "src/pkg/sub/b.py": "def b(): pass",
            ".github/workflows/build.yml": "hello",
            "migrations/001.sql": "insert",
        }
        s = analyze(old, new)["structure"]
        self.assertIn("pkg/sub", s["containment"]["added_modules"])
        self.assertIn("legacy", s["containment"]["removed_modules"])
        self.assertNotIn("legacy/old.py", s["files"]["after"])
        self.assertEqual(s["files"]["after"]["src/pkg/a.py"], "pkg")
        self.assertEqual(s["after"]["unmapped_changed"], 2)
        self.assertIn(".github/workflows/", str(tree_lines(s["after"])))
        self.assertNotIn(".github", str(tree_lines(s["before"])))

    def test_bounded_deterministic_pruning_and_empty(self):
        files = {f"packages/{i}/package.json": "" for i in range(500)}
        new = {**files, "packages/499/src/example.ts": "function hello(){}"}
        a = analyze(files, new)["structure"]
        b = analyze(files, dict(reversed(list(new.items()))))["structure"]
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))
        self.assertLessEqual(json.dumps(a["after"]).count('"children"'), MAX_TREE_NODES)
        self.assertGreater(a["after"]["children"][0]["omitted_children"], 0)
        self.assertIn("499", str(tree_lines(a["after"])))
        self.assertEqual(analyze({}, {})["structure"]["after"]["children"], [])

    def test_kotlin_root_and_escaped_folder(self):
        path = "src/main/kotlin/com/acme/orders/Order.kt"
        d = analyze(
            {},
            {
                "build.gradle.kts": "",
                path: "fun pay() = 3",
                "</script><script>/note.md": "x",
            },
        )
        self.assertIn(
            "src/main/kotlin/com/acme/orders", str(tree_lines(d["structure"]["after"]))
        )
        self.assertEqual(d["structure"]["files"]["after"][path], "root")
        d.update(base="a", head="b")
        self.assertNotIn(b"</script><script>", report_files(d)["board.html"])

    def test_exact_diff_offsets_for_both_sides_and_unicode(self):
        old = {"a.py": "def price(): return 0\ndef pay(): return price()"}
        new = {
            "a.py": "def price(): return 1\ndef pay(): return '😄 price()', price(), price()"
        }
        for side, files, count in (("before", old, 1), ("after", new, 2)):
            calls = analyze(old, new)[side]["diff_calls"]["a.py"][2]
            self.assertEqual(len(calls), count)
            for start, end, name, key in calls:
                self.assertEqual(
                    files["a.py"].splitlines()[1].encode()[start:end], b"price"
                )
                self.assertEqual((name, key), ("price", "a.py#price"))

    def test_same_line_alias_and_unresolved_targets(self):
        d = analyze(
            {},
            {
                "a.ts": "export function cost(){return 2}",
                "b.ts": "import {cost as due} from './a'; function f(){unknown.due();return due()}",
            },
        )
        start, end, name, key = d["after"]["diff_calls"]["b.ts"][1][0]
        self.assertEqual((name, key), ("due", "a.ts#cost"))
        self.assertEqual(end - start, 3)
        self.assertEqual(len(d["after"]["diff_calls"]["b.ts"][1]), 1)

    def test_local_syntax_colors_cover_both_revisions(self):
        for ext, source in {
            "py": 'def call(): return value("é", 42) # note',
            "js": 'function call() { return value("é", 42) } // note',
            "ts": 'function call(): number { return value("é", 42) } // note',
            "kt": 'fun call() = value("é", 42) // note',
        }.items():
            path = "src/main." + ext
            old, new = source.encode(), source.replace("42", "128").encode()
            colors = patches({path: (old, new)})[path]["colors"]
            for side, raw, n in [("before", old, "42"), ("after", new, "128")]:
                marked = {raw[a:b].decode(): kind for a, b, kind in colors[side][1]}
                self.assertEqual(marked[n], "num")
                self.assertEqual(marked['"é"'], "str")
                self.assertEqual(marked["value"], "fn")
                self.assertIn("kw", marked.values())
                self.assertIn("comment", marked.values())
