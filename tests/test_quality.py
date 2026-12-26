import io
import json
from pathlib import Path
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from impact_cli import quality

try:
    from tools import quality as runner
except ModuleNotFoundError as exc:
    if exc.name != "ast_grep_py":
        raise
    runner = None


def sample():
    return dict(
        base="a",
        head="b",
        added=20,
        deleted=10,
        python_files=1,
        before={"erosion": 0.3, "verbosity": 0.05},
        after={"erosion": 0.2, "verbosity": 0.09},
        ranking=[
            dict(path="cost.py", function="net", line=1, cc=2, before=None, crap=2.5)
        ],
        mutations=[
            dict(path="cost.py", function="net", line=2, outcome=outcome, test="")
            for outcome in ("killed", "survived", "timeout", "error")
        ],
    )


class Evidence(unittest.TestCase):
    def test_revisions_and_summary(self):
        raw = json.dumps(sample())
        for pair in (("x", "b"), ("a", "x"), ("a", None)):
            with self.assertRaisesRegex(ValueError, "exact base"):
                quality.load(raw, *pair)
        md = quality.markdown(quality.load(raw, "a", "b"))
        self.assertIn("1/2 killed", md)
        self.assertIn("30 lines of churn", md)
        self.assertIn("-10.00 pp", md)
        self.assertIn("Timeouts 1", md)
        self.assertIn("cost.py:1", md)

    def test_only_matching_local_evidence_is_loaded(self):
        with TemporaryDirectory() as tmp:
            state = Path(tmp)
            (state / "quality").mkdir()
            path = state / "quality/a-b.json"
            path.write_text(json.dumps(sample()))
            self.assertIsNone(quality.for_comparison(state, "a", None))
            self.assertIsNone(quality.for_comparison(state, "a", "c"))
            self.assertEqual(quality.for_comparison(state, "a", "b")["added"], 20)
            with self.assertRaises(ValueError):
                quality.for_comparison(state, "a", "c", path)

    def test_untrusted_fields(self):
        data = sample()
        data["ranking"][0]["function"] = "</details>\n# injected"
        data["body"] = "do not publish"
        md = quality.markdown(quality.load(json.dumps(data), "a", "b"))
        self.assertNotIn("</details>", md)
        self.assertNotIn("do not publish", md)
        for bad in (-1, 1.01, float("nan"), "x", False):
            data["after"]["verbosity"] = bad
            with self.assertRaises(ValueError):
                quality.load(json.dumps(data), "a", "b")


@unittest.skipUnless(runner, "Install the quality dependency group")
class Isolation(unittest.TestCase):
    def test_child_processes_import_the_revision_under_test(self):
        # The MCP client starts servers without PYTHONPATH.
        child = (
            "import os, subprocess, sys; os.environ.pop('PYTHONPATH');"
            "subprocess.run([sys.executable, '-m', 'impact_cli.probe'], check=True)"
        )
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w") as tar:
            for name, raw in (("__init__", b""), ("probe", b"print('revision')")):
                info = tarfile.TarInfo(f"src/impact_cli/{name}.py")
                info.size = len(raw)
                tar.addfile(info, io.BytesIO(raw))
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            with patch.object(runner, "git", return_value=archive.getvalue()):
                runner.checkout(root, "sha")
            result = runner.run(root, ["-c", child])
        self.assertEqual(result.stdout.strip(), "revision")


@unittest.skipUnless(runner, "Install the quality dependency group")
class Measurements(unittest.TestCase):
    def test_branch_complexity_erosion_and_missing_arcs(self):
        code = b"def fee(x):\n    if x:\n        return 1\n    return 2\n"
        report = dict(
            executed_lines=[1, 2, 3],
            executed_branches=[[2, 3]],
            missing_branches=[[2, 4]],
            summary={"num_branches": 2},
        )
        (row,) = runner.scores("fee.py", code, report)
        self.assertEqual((row["cc"], row["covered_cc"], row["crap"]), (2, 1, 2.5))
        self.assertEqual(
            runner.erosion([{"cc": 10, "sloc": 4}, {"cc": 20, "sloc": 1}]), 0.5
        )
        report["missing_branches"] = []
        with self.assertRaises(ValueError):
            list(runner.scores("fee.py", code, report))

    def test_verbosity_counts_overlaps_once(self):
        code = b"def flag(x):\n    if x:\n        return True\n    else:\n        return False\n"
        self.assertEqual(runner.verbosity({"a.py": code}), 0.8)
        repeated = code + b"".join(f"v{i} = {i}\n".encode() for i in range(22))
        self.assertEqual(runner.verbosity({"a.py": repeated, "b.py": repeated}), 1)

    def test_mutants_are_isolated_and_timeouts_are_inconclusive(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "fee.py"
            raw = "def fee(é):\n    if é: return 2\n    return 1\n".encode()
            path.write_bytes(raw)
            ranked = [dict(path="fee.py", function="fee", line=1)]

            def fake(root, args, timeout=0):
                if not timeout:
                    return subprocess.CompletedProcess([], 0)
                self.assertIn(b"(not (", path.read_bytes())
                raise subprocess.TimeoutExpired("test", 90)

            with patch.object(runner, "run", fake):
                self.assertEqual(
                    runner.mutate(root, ranked, 1)[0]["outcome"], "timeout"
                )
            self.assertEqual(path.read_bytes(), raw)
