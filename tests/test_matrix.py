import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from impact_cli import cli, matrix, query
from impact_cli.graph import compare
from impact_cli.syntax import parse


def report(old, new):
    def units(files):
        return {path: parse(path, raw.encode()) for path, raw in files.items()}

    changed = sorted(p for p in old.keys() | new.keys() if old.get(p) != new.get(p))
    return dict(compare(units(old), units(new), changed, 20), base="abc", head="def")


class Matrix(TestCase):
    def test_screen_and_possible_override_keep_separate_evidence(self):
        d = report(
            {}, {"app.py": "def screen(): pass\ndef base(): pass\ndef impl(): pass"}
        )
        graph = d["after"]
        screen, base, impl = ("app.py#" + name for name in ("screen", "base", "impl"))
        graph.update(
            entries=[dict(kind="screen", name="SCREEN /", path=[screen])],
            edges=[(screen, base, 1, "local"), (base, impl, 2, "possible")],
            test_callers={base: ["test"]},
        )

        def target():
            return next(
                r for r in query.rows(d, "matrix", []) if r.get("symbol") == impl
            )

        self.assertEqual(target()["possible_bindings"], [0])
        self.assertEqual(target()["possible_tests"], 1)
        self.assertEqual(target()["tests"], 0)
        graph["edges"].append((screen, impl, 1, "local"))
        self.assertEqual(target()["possible_bindings"], [])
        self.assertEqual(target()["bindings"], [0])

    def test_shared_origin_cycle_test_boundary_and_removed_path(self):
        old = {
            "a.py": """@app.get('/cart')
def cart(): return first()
def first(): return second()
def second(): return first()
def lost(): pass
""",
            "tests/test_a.py": "from a import cart, lost\ndef test_price(): cart(); lost()",
        }
        new = {
            **old,
            "a.py": old["a.py"]
            .replace("return second()", "return 1 + second()")
            .replace("return first()\ndef lost(): pass", "return 2 + first()"),
        }
        d = report(old, new)
        rows = list(matrix.evidence(d, "after"))
        by_name = {r["label"]: r for r in rows}
        self.assertEqual(set(by_name), {"first", "second"})
        self.assertEqual(len(d["after"]["entries"]), 1)
        self.assertEqual(
            [s[0] for s in by_name["second"]["paths"][0][1]], ["cart", "first"]
        )
        self.assertEqual(by_name["second"]["tests"], ["tests/test_a.py#test_price"])
        self.assertFalse(
            next(r for r in matrix.evidence(d, "before") if r["label"] == "lost")[
                "paths"
            ]
        )
        result = list(query.rows(d, "matrix", []))
        self.assertEqual([r["bindings"] for r in result if "symbol" in r], [[0], [0]])

    def test_type_reference_does_not_create_call_or_hide_other_files(self):
        old = {
            "model.py": "class Invoice:\n    amount: int",
            "api.py": "from model import Invoice\n@app.get('/new')\ndef make(): return Invoice()",
        }
        d = report(
            old,
            {
                **old,
                "model.py": "class Invoice:\n    amount: str",
                "settings.py": "RATE = 2",
            },
        )
        (row,) = matrix.evidence(d, "after")
        self.assertEqual(row["label"], "Invoice")
        self.assertEqual(row["refs"][0][1:3], ["api.py", 3])
        self.assertNotIn("paths", row)
        self.assertEqual(matrix.unmapped_files(d), ["settings.py"])
        self.assertEqual(d["risk"], 0)
        self.assertIn("type_only_files=1", query.brief(d))

    def test_standalone_export_escapes_source_and_preserves_board(self):
        data = report({}, {"a.py": "def hello(): pass"})
        data["pr_title"] = "</script><script>oops()</script>"
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "impact.json").write_text(json.dumps(data))
            out = path / "matrix.html"
            cli.main(["matrix", "--report", tmp, "--out", str(out)])
            html = out.read_text()
            self.assertNotIn(data["pr_title"], html)
            self.assertIn("a.py#hello", html)
            self.assertNotIn("/*DATA*/", html)
            with self.assertRaisesRegex(SystemExit, "separate HTML"):
                cli.main(["matrix", "--report", tmp, "--out", str(path / "board.html")])
