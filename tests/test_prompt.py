import contextlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from impact_cli import prompt
from impact_cli.cli import main
from impact_cli.graph import compare
from impact_cli.patches import patches
from impact_cli.render import report_files, summary
from impact_cli.syntax import parse


class Prompts(unittest.TestCase):
    def setUp(self):
        self.path = "app/main.py"
        before = b"from lib.util import price\ndef pay(): return price()\n"
        after = (
            b"from lib.util import price\ndef pay(): return price() + 2 # private-"
            + b"\x60" * 5
            + b"\ndef other(): return 'unrelated'\n"
        )
        files = {
            "lib/util.py": b"def price(): return 10\n",
            "tests/test_a.py": b"from app.main import pay\ndef test_pay(): pay()\n",
        }

        def units(code):
            return {p: parse(p, raw) for p, raw in {**files, self.path: code}.items()}

        self.data = compare(units(before), units(after), [self.path], 8)
        self.data.update(base="a" * 40, head="b" * 40)
        self.patches = patches({self.path: (before, after)})

    def test_reachable_entries_and_summary_survive_caller_traversal(self):
        path = "app.py"
        src = b"@app.get('/price')\ndef route(): return total()\ndef total(): return cost()\ndef cost(): return 3\n"
        data = compare({}, {path: parse(path, src)}, [path], 8)
        data.update(base="a", head="b")
        facts = prompt.agent_context(data, "cost")["evidence"]
        self.assertEqual(
            facts["entries"][0]["path"], ["app.py#route", "app.py#total", "app.py#cost"]
        )
        body = summary(data, {"before": "x", "after": "y"})
        self.assertIn("**Only in the new slice**", body)
        self.assertNotIn("**Only in the old slice**", body)
        self.assertIn("/price", body)
        self.assertNotIn("+0 more", body)
        data["after"]["entries"] = [
            dict(data["after"]["entries"][0], name=f"/item/{i}") for i in range(11)
        ]
        self.assertIn("+1 more", summary(data, {"before": "x", "after": "y"}))

    def test_structured_context_for_agents(self):
        for target, scope in [
            (None, "overview"),
            (self.path, "file"),
            ("main.py#pay", "symbol"),
            ("module:app", "module"),
            ("edge:app->lib", "edge"),
        ]:
            payload = prompt.agent_context(self.data, target)
            self.assertEqual(payload["scope"], scope)
            self.assertEqual(payload["base"], self.data["base"])
            self.assertNotIn("private-", json.dumps(payload))
        with TemporaryDirectory() as directory:
            target = Path(directory) / "impact.json"
            target.write_text(json.dumps(self.data))
            out = io.StringIO()
            with (
                contextlib.redirect_stdout(out),
                patch("impact_cli.query._patches", side_effect=AssertionError),
            ):
                main(["prompt", "main.py#pay", "--json", "--report", str(target)])
            result = json.loads(out.getvalue())
            self.assertEqual(
                result["evidence"]["candidate_tests"], ["tests/test_a.py#test_pay"]
            )
            self.assertEqual(result["evidence"]["calls"][0]["key"], "lib/util.py#price")

    def test_symbol_file_architecture_and_modes(self):
        def build(target, intent="explain"):
            return prompt.build(self.data, target, patches=self.patches, intent=intent)

        symbol = build("main.py#pay")
        self.assertEqual(symbol, build("app/main.py#pay"))
        self.assertIn("tests/test_a.py#test_pay", symbol)
        self.assertIn("lib/util.py#price", symbol)
        self.assertIn(chr(96) * 6 + "diff", symbol)
        self.assertNotIn("unrelated", symbol)
        self.assertIn("unrelated", build(self.path))
        self.assertIn("lib (1)", build("module:app"))
        self.assertIn("app/main.py#pay → lib/util.py#price", build("edge:app->lib"))
        self.assertIn("regressions", build(None, "review"))
        self.assertIn("expected outcomes", build(self.path, "tests"))
        self.assertIn("git diff", build(None))
        self.assertNotIn("private-", build(None))
        with self.assertRaisesRegex(ValueError, "Unknown"):
            build("bad-target")

    def test_diff_budget_and_missing_source(self):
        p = {"hunks": [[0, 1, ["+x\n"] * 300]]}
        text = prompt.diff_block(self.data, self.path, p)
        self.assertIn("Diff truncated", text)
        self.assertEqual(text.count("+x\n"), 159)
        self.assertIn("unavailable", prompt.build(self.data, self.path))

    def test_comment_contains_only_fenced_metadata(self):
        self.data["unmapped"] = ["foo</details>\n@person" + chr(96) * 5]
        body = summary(self.data, {"before": "x", "after": "y"})
        self.assertIn("<details><summary>Ask an AI agent about this PR</summary>", body)
        block = body.split("Ask an AI agent about this PR</summary>")[1]
        self.assertIn(chr(96) * 4 + "markdown", block)
        self.assertIn("git diff", block)
        self.assertEqual(block.count("</details>"), 1)
        self.assertNotIn("private-", body)
        self.assertNotIn("return price()", body)
        self.assertLess(len(body), 65536)

    def test_cli_offline_and_clipboard(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for name, content in report_files(self.data, self.patches).items():
                (root / name).write_bytes(content)
            cmd = ["prompt", "main.py#pay", "--report", str(root / "impact.json")]
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                main(cmd)
            self.assertEqual(
                out.getvalue().rstrip(),
                prompt.build(self.data, "pay", patches=self.patches),
            )
            with patch.object(prompt, "copy") as copy:
                main(cmd + ["--copy"])
                copy.assert_called_once_with(out.getvalue().rstrip())
            # A board from a different revision must never contribute source.
            (root / "impact.json").write_text(
                json.dumps(dict(self.data, head="c" * 40))
            )
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                main(cmd)
            self.assertNotIn("private-", out.getvalue())
        with (
            patch("shutil.which", return_value=None),
            self.assertRaisesRegex(ValueError, "clipboard"),
        ):
            prompt.copy("test")
