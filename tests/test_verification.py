from argparse import ArgumentParser
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import tempfile
from unittest import TestCase
from unittest.mock import patch

from impact_cli import check, doctor, history
from impact_cli.source import git, rev


class Verification(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name).resolve()
        self.state = self.repo / ".git/impact"
        self.state.mkdir(parents=True)
        git(self.repo, "init", "-q")
        git(self.repo, "config", "user.name", "Fixture")
        git(self.repo, "config", "user.email", "fixture@example.invalid")
        self.test = self.repo / "test_pay.py"
        self.test.write_text(
            "from unittest import TestCase\nclass Tests(TestCase):\n    def test_pay(self): self.assertTrue(True)\n"
        )
        self.src = self.repo / "pay.py"
        self.src.write_text("def pay():\n    return 0\n")
        self.commit("initial")
        self.sha = rev(self.repo, "HEAD")
        self.src.write_text("def pay():\n    return 1\n")
        self.data = dict(
            changed_files=["pay.py"],
            base=self.sha,
            head="working tree",
            tip=self.sha,
            changes={"pay.py#pay": "edited"},
            blobs=check._blobs(self.repo, ["pay.py"]),
            before=dict(
                frontier=0, parse_issues=[], nodes={}, edges=[], entries=[], tests=[]
            ),
            after=dict(
                edges=[],
                entries=[],
                frontier=0,
                parse_issues=[],
                tests=["test_pay.py#Tests.test_pay"],
                nodes={"pay.py#pay": dict(label="pay", path="pay.py")},
                test_callers={"pay.py#pay": ["test_pay.py#Tests.test_pay"]},
            ),
        )
        self.parser = ArgumentParser()
        check.register(self.parser.add_subparsers(dest="mode"))

    def commit(self, message):
        git(self.repo, "add", ".")
        git(self.repo, "-c", "commit.gpgsign=false", "commit", "-qm", message)

    def invoke(self, *args):
        (self.state / "latest.json").write_text(json.dumps({"out": str(self.state)}))
        (self.state / "impact.json").write_text(json.dumps(self.data))
        output = io.StringIO()
        with redirect_stdout(output):
            code = check.run(
                self.parser.parse_args([*args, "--json"]), self.repo, self.state
            )
        return code, json.loads(output.getvalue())

    def test_signed_pass_staleness_and_tamper(self):
        code, result = self.invoke("check")
        self.assertEqual(code, 0)
        row = result["receipts"][0]
        self.assertEqual(row["status"], "passed")
        self.assertEqual(row["covers"], ["pay.py"])
        self.assertEqual(
            row["blobs"]["test_pay.py"],
            git(self.repo, "rev-parse", "HEAD:test_pay.py").decode().strip(),
        )
        self.assertFalse(check.receipts(self.repo, self.state, self.data)[0]["stale"])
        extra = self.repo / "new_module.py"
        extra.write_text("VALUE = 1")
        self.assertTrue(check.receipts(self.repo, self.state, self.data)[0]["stale"])
        self.assertEqual(self.invoke("check")[0], 2)
        extra.unlink()
        self.test.write_text("changed")
        self.assertTrue(check.receipts(self.repo, self.state, self.data)[0]["stale"])
        with patch.object(check, "_execute") as execute:
            self.assertEqual(self.invoke("check")[0], 2)
            execute.assert_not_called()
        row["command"] = "malicious"
        (self.state / "receipts.json").write_text(json.dumps([row]))
        self.assertFalse(check.receipts(self.repo, self.state, self.data))

    def test_dry_run_and_inconclusive_do_not_trust_saved_commands(self):
        self.data["test_commands"] = ["false"]
        code, result = self.invoke("check", "--dry-run", "--lint")
        self.assertEqual(code, 0)
        self.assertIn("unittest discover", result["commands"][0])
        self.assertIn("ruff check", result["commands"][1])
        self.assertFalse((self.state / "receipts.json").exists())
        self.data["before"]["frontier"] = 1
        self.assertEqual(self.invoke("check", "--dry-run")[0], 2)
        self.data["before"].update(frontier=0, parse_issues=["pay.py"])
        self.assertEqual(self.invoke("check", "--dry-run")[0], 2)
        self.data["before"]["parse_issues"] = []
        self.data["after"]["tests"] = []
        self.assertEqual(self.invoke("check")[0], 2)

    def test_failed_and_timeout(self):
        with patch.object(check, "_execute", return_value=("failed", 1)):
            self.assertEqual(self.invoke("check")[0], 1)
        args = self.parser.parse_args(["check", "--json"])
        with patch.object(
            subprocess, "run", side_effect=subprocess.TimeoutExpired("python", 5)
        ):
            self.assertEqual(
                check._execute(["python", "-m", "pytest"], self.repo, args),
                ("inconclusive", None),
            )

    def test_python_runner_ignores_fixture_text_and_helpers(self):
        case = b"from unittest import TestCase as Case\nclass Suite(Case):\n    def test_cost(self): pass\n"
        inherited = case.replace(
            b"class Suite(Case):", b"class Fixture(Case): pass\nclass Suite(Fixture):"
        )
        self.assertEqual(check._python_runner(inherited), "unittest")
        for fixture in (b"# import pytest", b"example = 'python -m pytest'"):
            self.assertEqual(check._python_runner(case + fixture), "unittest")
        self.assertEqual(
            check._python_runner(b"import pytest as pt\n" + case), "pytest"
        )
        self.assertEqual(check._python_runner(b"async def test_pay(): pass"), "pytest")
        self.assertEqual(
            check._python_runner(b"class TestPay:\n    def test_pay(self): pass"),
            "pytest",
        )
        self.assertEqual(
            check._python_runner(
                b"from unittest.mock import patch\nclass TestCost:\n    def test_cost(self): pass"
            ),
            "pytest",
        )
        for helper in (
            b"def exercise(): pass",
            b"import pytest\n# def test_pay(): pass",
            b"def test_pay(",
        ):
            self.assertEqual(
                check._test_commands("tests/helper.py", lambda _: helper), []
            )

    def test_command_plan_uses_git_blobs_and_quotes_paths(self):
        for name, text in {
            "package.json": '{"devDependencies":{"vitest":"1"}}',
            "pay.test.ts": "export {}",
            "test_a b; echo no.py": "def test_pay(): pass",
            "gradlew": "fixture",
            "BillTests.kt": "package sample\nclass BillTests {}",
        }.items():
            (self.repo / name).write_text(text)
        self.commit("test fixtures")
        self.data.update(
            head=rev(self.repo, "HEAD"),
            changed_files=["BillTests.kt", "test_a b; echo no.py", "pay.test.ts"],
        )
        self.data["after"]["tests"] = []
        (self.repo / "package.json").write_text('{"devDependencies":{"jest":"1"}}')
        self.assertEqual(
            check.commands(self.repo, self.data),
            [
                "./gradlew test --tests sample.BillTests",
                "npx --no-install vitest run ./pay.test.ts",
                "python -m pytest -- './test_a b; echo no.py'",
            ],
        )
        self.data["head"] = "working tree"
        self.assertIn("jest --runTestsByPath", check.commands(self.repo, self.data)[1])
        self.data["after"]["tests"] = ["../bad.py#x"]
        with self.assertRaises(ValueError):
            check.commands(self.repo, self.data)

    def test_js_helpers_in_test_folders_are_not_commands(self):
        for name, text in {
            "package.json": '{"devDependencies":{"jest":"1"}}',
            "tests/prisma-mock.ts": "jest.mock('./client')\nbeforeEach(() => {})\n// test('no')",
            "tests/pay.ts": "test.each([1])('pays', () => {})",
            "tests/rule.spec.ts": "tester.run('rule', rule)",
        }.items():
            path = self.repo / name
            path.parent.mkdir(exist_ok=True)
            path.write_text(text)
        self.data.update(
            head="working tree",
            changed_files=[
                "tests/pay.ts",
                "tests/prisma-mock.ts",
                "tests/rule.spec.ts",
            ],
        )
        self.data["after"]["tests"] = []
        self.assertEqual(
            check.commands(self.repo, self.data),
            [
                "npx --no-install jest --runTestsByPath ./tests/pay.ts",
                "npx --no-install jest --runTestsByPath ./tests/rule.spec.ts",
            ],
        )

    def test_history_counts_and_entity_lines(self):
        for n in range(1, 5):
            self.src.write_text(f"def pay():\n    return {n}\n")
            if n != 4:
                (self.repo / "schema data").write_text(str(n))
            self.commit(f"edit {n}")
        self.data["tip"] = rev(self.repo, "HEAD")
        result = history.signals(self.repo, self.data, 5)
        self.assertEqual(result["churn"], {"pay.py": 5})
        self.assertEqual(result["symbols"], {"pay.py#pay": 5})
        self.assertEqual(
            result["missing_cochanges"],
            [dict(path="pay.py", peer="schema data", count=3, ratio=0.6)],
        )
        self.assertEqual(result["hotspots"][0]["path"], "pay.py")
        self.assertEqual(
            self.invoke("history", "pay", "--limit", "2")[1]["results"][0]["subject"],
            "edit 4",
        )
        self.assertEqual(
            self.invoke("blame", "pay.py#pay")[1]["results"][1]["subject"], "edit 4"
        )
        with patch.object(history, "git", return_value=b"true\n") as command:
            self.assertTrue(history.signals(self.repo, self.data, 10)["shallow"])
            command.assert_called_once()

    def test_doctor_offline_and_authenticated(self):
        with patch.object(doctor.shutil, "which", side_effect=lambda x: x == "git"):
            checks = doctor.diagnose(self.repo)
            self.assertFalse(checks["authenticated"])
            self.assertTrue(checks["tree_sitter"])
            self.assertTrue(checks["resvg"])
        with (
            patch.object(doctor.shutil, "which", return_value="tool"),
            patch.object(doctor, "git", return_value=b"false"),
            patch.object(doctor.github, "identify", return_value=("a/b", 1)),
            patch.object(doctor.github, "supports_attach", return_value=True),
            patch.object(
                doctor.github,
                "api",
                return_value=dict(
                    full_name="A/B", permissions={"push": True}, visibility="private"
                ),
            ),
            patch.object(subprocess, "run"),
        ):
            checks = doctor.diagnose(self.repo)
        self.assertTrue(checks["authenticated"])
        self.assertTrue(checks["origin_matches"])
        self.assertTrue(checks["attach"])
        self.assertEqual(checks["visibility"], "private")

    def test_end_to_end_cli_pass_fails_after_edits_and_reports_stale(self):
        import os
        import sys

        self.test.write_text(
            "from unittest import TestCase\nfrom pay import pay\n"
            "class Tests(TestCase):\n    def test_pay(self): self.assertEqual(pay(), 2)\n"
        )
        self.commit("wire up test")
        self.src.write_text("def pay():\n    return 2\n")

        def cli(*args, expected=0):
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "impact_cli.cli",
                    *args,
                    "--repo",
                    str(self.repo),
                ],
                capture_output=True,
                text=True,
                env={**os.environ, "XDG_CACHE_HOME": str(self.state / "cache")},
            )
            self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
            return proc.stdout

        cli("analyze")
        result = json.loads(cli("check", "--json"))
        self.assertEqual(result["receipts"][0]["covers"], ["pay.py"])
        self.assertTrue(json.loads(cli("history", "pay", "--json"))["results"])
        self.assertEqual(len(json.loads(cli("blame", "pay", "--json"))["results"]), 2)
        cli("analyze")
        path = self.state / "working/impact.json"
        self.assertFalse(
            json.loads(path.read_bytes())["receipts"][0]["stale"],
            json.loads(path.read_bytes())["changed_files"],
        )
        self.src.write_text("def pay():\n    return 300\n")
        cli("check", "--json", expected=2)
        cli("analyze")
        self.assertTrue(json.loads(path.read_bytes())["receipts"][0]["stale"])
        cli("check", "--json", expected=1)
