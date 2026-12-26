import argparse
import asyncio
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from impact_cli import agents, query


def report():
    nodes = {}
    for key in ("start", "a", "b", "end"):
        nodes[key] = dict(
            path=key + ".py",
            label=key,
            line=1,
            last=4,
            module="app",
            change="edited" if key == "end" else "context",
        )
    nodes["end"].update(
        gaps=[["ambiguous", 3, "pay"], ["dynamic", 4, "call"], ["external", 1, "len"]],
        ambiguous_candidates={"3:pay": ["one#pay", "two#pay"]},
    )
    graph = dict(
        nodes=nodes,
        edges=[
            [a, b, 1, "local"]
            for a, b in (
                ("start", "a"),
                ("a", "end"),
                ("start", "b"),
                ("b", "end"),
                ("b", "start"),
                ("start", "a"),
            )
        ],
        entries=[dict(name="GET /", path=["start", "a", "end"])],
        tests=["test.py#test"],
        test_callers={"end": ["test.py#test"]},
        parse_issues=["syntax.py"],
        frontier=1,
    )
    return dict(
        before={**graph, "edges": []},
        after=graph,
        changes={"end": "edited"},
        changed_files=["end.py", "README.md"],
        unmapped=["README.md"],
        test_commands=["pytest tests/test.py"],
        call_deltas={"end": {"added": [["new", "import"]]}},
        change_details={
            "end": {"risk": 55, "contract_changed": True, "change_kind": "signature"}
        },
        reading_order=["end"],
        risk=55,
        new_module_edges=[dict(source="api", target="db")],
        history=dict(
            commits=5,
            symbols={"end": 2},
            churn={"end.py": 3},
            missing_cochanges=[dict(path="end.py", peer="fixtures.json")],
        ),
    )


class QueryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name).resolve()
        self.out = self.state / "report"
        self.out.mkdir()
        self.data = report()
        self.file = self.out / "impact.json"
        self.file.write_text(json.dumps(self.data))
        (self.state / "latest.json").write_text(json.dumps({"out": str(self.out)}))

    def cli(self, *args):
        parser = argparse.ArgumentParser()
        query.register(parser.add_subparsers(dest="mode"))
        with redirect_stdout(io.StringIO()) as stream:
            query.run(parser.parse_args(["query", *args]), self.state, self.state)
        return stream.getvalue()

    def results(self, *args):
        return json.loads(self.cli(*args, "--json", "--budget", "5000"))["rows"]

    def test_brief_history_outline_and_reports(self):
        brief = self.cli("brief")
        self.assertIn("change=signature", brief)
        self.assertIn("new_module_edge", brief)
        self.assertIn("fixtures.json", brief)
        self.assertIn("test_command", brief)
        self.assertEqual(brief, query.brief(self.data) + "\n")
        self.assertEqual(
            self.results("history", "end")[0], {"symbol": "end", "commits": 2}
        )
        self.assertIn("fixtures.json", self.cli("history", "end.py"))
        self.assertEqual(len(self.results("outline")), 4)
        (self.state / "latest.json").unlink()
        with self.assertRaisesRegex(ValueError, "No latest"):
            self.cli("brief")
        for p in (self.out, self.file):
            self.assertEqual(brief, self.cli("brief", "--report", str(p)))

    def test_paths_diamond_cycle_and_sides(self):
        paths = [{"path": ["start", k, "end"]} for k in ("a", "b")]
        self.assertEqual(self.results("paths", "GET /"), paths)
        self.assertEqual(self.results("trace", "start", "end"), paths)
        self.assertEqual(self.results("trace", "start", "end", "--side", "before"), [])
        self.assertEqual(self.results("trace", "end", "end"), [{"path": ["end"]}])
        why = self.results("why", "end.py")
        self.assertEqual(
            [r["path"] for r in why if "entry" in r], [r["path"] for r in paths]
        )
        self.assertEqual([r["caller"] for r in why if "caller" in r], ["a", "b"])
        self.assertIn("test.py#test", why[0]["tests"])
        self.assertIn("calls", why[1])
        with self.assertRaisesRegex(ValueError, "target"):
            self.cli("trace", "a")

    def test_coverage_and_gaps(self):
        gaps = self.results("gaps")
        self.assertIn("two#pay", gaps[0]["candidates"])
        self.assertEqual(gaps[1]["bucket"], "internal_unmatched")
        self.assertNotIn("external", str(gaps))
        self.assertIn({"parse_issue": "syntax.py"}, gaps)
        self.assertIn({"unmapped": "README.md"}, gaps)
        self.assertIn({"frontier": 1}, gaps)
        self.assertEqual(self.cli("tests", "--cmd"), "pytest tests/test.py\n")
        self.assertEqual(self.results("tests")[0], {"test": "test.py#test"})
        self.assertFalse(self.cli("tests", "--cmd", "--budget", "8").strip())

    def test_budget_never_splits_commands_json_or_unicode(self):
        for size in range(1, 160):
            for structured in (True, False):
                text = query.format_rows(
                    "outline", [{"key": "🥁世界"}] * 8, size, structured
                )
                self.assertLessEqual(len(text.encode()), size)
                if structured:
                    json.loads(text)
        for size in (1, 2, 10, 50, 250):
            raw = self.cli("why", "end", "--json", "--budget", str(size))
            self.assertLessEqual(len(raw.encode()), size)
            json.loads(raw)
        with self.assertRaises(ValueError):
            self.cli("brief", "--budget", "0")

    def test_sql_and_cypher_are_read_only(self):
        self.assertEqual(
            self.results("--sql", "select count(*) from nodes")[1]["values"], [4]
        )
        result = self.results(
            "--cypher", "MATCH (a)-[:CALLS]->(b) WHERE b.risk > 40 RETURN a.key,b.key"
        )
        self.assertEqual(
            [r["values"] for r in result[1:]], [["a", "end"], ["b", "end"]]
        )
        for sql in (
            "ATTACH DATABASE 'other' AS other",
            "select * from sqlite_master",
            "select load_extension('x')",
            "select * from nodes; drop table nodes",
            "select randomblob(1000000)",
            "select x'1234'",
        ):
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                self.results("--sql", sql)

    def test_search_fts5_with_matched_hunks(self):
        try:
            with sqlite3.connect(":memory:") as db:
                db.execute("CREATE VIRTUAL TABLE test USING fts5(text)")
        except sqlite3.OperationalError:
            self.skipTest("FTS5 unavailable")
        patches = {"end.py": {"hunks": [[2, 4, ["+needle\n"]]]}}
        board = self.out / "board.html"
        board.write_text(
            "const [report,svgs,charts,maps,changes]="
            + json.dumps([self.data, {}, {}, {}, patches])
            + ";"
        )
        self.assertEqual(
            self.results("--fts", "needle"),
            [{"kind": "hunk", "path": "end.py", "line": 4}],
        )
        self.assertIn("symbol", self.cli("--fts", "end"))
        self.assertIn("README.md", self.cli("--fts", "README"))
        board.write_text(board.read_text().replace("GET /", "GET /other"))
        self.assertEqual(self.results("--fts", "needle"), [])

    def test_authenticated_evidence_only(self):
        self.assertEqual(
            self.results("unverified"),
            [{"unverified": "README.md"}, {"unverified": "end"}],
        )
        graph = {"stale": {"r1": ["end"]}, "unverified": ["end"]}
        with (
            patch("impact_cli.check.receipts", return_value=[]) as receipts,
            patch("impact_cli.provenance.evidence.build", return_value=graph),
        ):
            self.assertEqual(
                self.results("stale", "r1"), [{"run": "r1", "edited_after": "end"}]
            )
            self.assertEqual(self.results("unverified"), [{"unverified": "end"}])
            self.assertEqual(receipts.call_count, 2)
            with self.assertRaisesRegex(ValueError, "Unknown run"):
                self.cli("stale", "other")

    def save_board(self, logic, data=None):
        (self.out / "board.html").write_text(
            '<script id="logicData" type="application/json">'
            + json.dumps(logic).replace("/", r"\/")
            + "</script>const [report,svgs,charts,maps,changes]="
            + json.dumps([data or self.data, {}, {}, {}, {}])
            + ";"
        )

    def test_logic_quotes_changed_steps_and_checks_from_the_board(self):
        def step(text, line, depth=0, kind="call"):
            return {"kind": kind, "text": text, "line": line, "depth": depth}

        guard = step("if ok", 2, 0, "check")
        rows = [["same", step(f"log({n})", n), step(f"log({n})", n)] for n in (1, 2)]
        rows += [
            ["same", guard, guard],
            ["edited", step("pay(a)", 3, 1), step("pay(b)", 4, 1)],
            ["removed", step("a/b()", 5), None],
            ["added", None, step("done()", 6)],
        ]
        hops = {
            "a": {"end": {"rows": []}},
            "b": {"end": {"rows": [["added", None, guard]]}},
            "start": {"end": {"unread": True}, "a": {"rows": []}},
        }
        functions = {"end": {"rows": rows, "was": "finish"}}
        self.save_board({"functions": functions, "hops": hops})
        self.assertEqual(
            self.results("logic", "end"),
            [
                {
                    "symbol": "end",
                    "change": "edited",
                    "steps": 6,
                    "changed": 3,
                    "compared_with": "finish",
                },
                {"unchanged_steps": 2},
                {"step": "same", "kind": "check", "line": 2, "text": "if ok"},
                {
                    "step": "edited",
                    "kind": "call",
                    "depth": 1,
                    "line": 4,
                    "text": "pay(b)",
                    "was_line": 3,
                    "was": "pay(a)",
                },
                {"step": "removed", "kind": "call", "was_line": 5, "was": "a/b()"},
                {"step": "added", "kind": "call", "line": 6, "text": "done()"},
                {
                    "caller": "b",
                    "check": "added",
                    "kind": "check",
                    "line": 2,
                    "text": "if ok",
                },
                {"caller": "a", "checks": "none found"},
                {"caller": "start", "checks": "unknown"},
            ],
        )
        self.assertEqual(
            self.results("logic", "a"),
            [
                {"symbol": "a", "change": "context", "logic": "not recorded"},
                {"caller": "start", "checks": "none found"},
            ],
        )
        self.save_board({"functions": {"end": {"unread": True}}, "hops": {}})
        self.assertEqual(self.results("logic", "end")[0]["logic"], "unreadable")
        self.assertNotIn("pay(b)", self.cli("why", "end", "--budget", "5000"))

    def test_logic_keeps_what_a_changed_check_leads_to(self):
        def step(kind, text, depth):
            return {"kind": kind, "text": text, "line": 1, "depth": depth}

        leave = step("exit", "return null", 1)
        call = step("call", "log()", 0)
        rows = [
            ["edited", step("check", "if a", 0), step("check", "if b", 0)],
            ["same", leave, leave],
            ["same", call, call],
        ]
        self.save_board({"functions": {"end": {"rows": rows}}, "hops": {}})
        found = self.results("logic", "end")
        self.assertEqual(found[2]["text"], "return null")
        self.assertEqual(found[3], {"unchanged_steps": 1})

    def test_logic_needs_the_board_of_this_report(self):
        with self.assertRaisesRegex(ValueError, "board.html"):
            self.cli("logic", "end")
        self.save_board({"functions": {}, "hops": {}}, {**self.data, "risk": 1})
        with self.assertRaisesRegex(ValueError, "board.html"):
            self.cli("logic", "end")

    def test_mcp_parity_when_installed(self):
        from impact_cli.mcp_server import build_server

        try:
            server = build_server(self.state)
        except ValueError as exc:
            if isinstance(exc.__cause__, ImportError):
                self.skipTest("Optional SDK unavailable")
            raise

        async def exercise():
            self.assertEqual(
                {t.name for t in await server.list_tools()}, set(query.VERBS)
            )
            result = await server.call_tool("brief", {"budget": 128})
            self.assertEqual(result[0].text, query.brief(self.data, 128))

        asyncio.run(exercise())

    def test_stdio_round_trip_when_installed(self):
        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError:
            self.skipTest("Optional SDK unavailable")
        subprocess.run(["git", "init", "-q", self.state], check=True)
        server = StdioServerParameters(
            command=sys.executable,
            args=[
                "-m",
                "impact_cli.cli",
                "mcp",
                "--repo",
                str(self.state),
                "--report",
                str(self.file),
            ],
        )

        async def exercise():
            async with (
                stdio_client(server) as streams,
                ClientSession(*streams) as session,
            ):
                await session.initialize()
                tools = await session.list_tools()
                self.assertEqual({t.name for t in tools.tools}, set(query.VERBS))
                response = await session.call_tool(
                    "trace",
                    {"targets": ["start", "end"], "as_json": True, "budget": 200},
                )
                self.assertFalse(response.isError)
                self.assertEqual(len(response.content), 1)
                value = response.content[0].text
                self.assertLessEqual(len(value.encode()), 200)
                self.assertEqual(len(json.loads(value)["rows"]), 2)

        asyncio.run(exercise())


class SetupTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()

    def test_install_round_trip_all_clients(self):
        names = list(agents.AGENTS)
        self.assertEqual(
            len(agents.install(self.home, names, dry_run=True)), len(names)
        )
        self.assertFalse(list(self.home.rglob("*")))
        agents.install(self.home, names)
        agents.install(self.home, names)
        for _, root, file in agents.AGENTS.values():
            self.assertTrue((self.home / root / "skills/impact/SKILL.md").exists())
            self.assertIn("impact", (self.home / file).read_text())
        agents.install(self.home, names, uninstall=True)
        self.assertFalse([f for f in self.home.rglob("*") if f.is_file()])

    def test_preserve_existing_and_later_edits(self):
        config = self.home / ".claude.json"
        original = b'{"other":false,"mcpServers":{"other":{"command":"server"}}}'
        config.write_bytes(original)
        with patch("impact_cli.agents.shutil.which", return_value=None):
            self.assertEqual(len(agents.install(self.home)), 1)
        self.assertEqual((self.home / ".claude.json.impact.bak").read_bytes(), original)
        updated = json.loads(config.read_bytes())
        updated["other"] = True
        config.write_text(json.dumps(updated))
        agents.install(self.home, ["claude"], uninstall=True)
        self.assertEqual(
            json.loads(config.read_bytes()), {**json.loads(original), "other": True}
        )
        config = self.home / ".codex/config.toml"
        config.parent.mkdir()
        config.write_text('# original\nmodel = "model"')
        agents.install(self.home, ["codex"])
        agents.install(self.home, ["codex"], uninstall=True)
        self.assertEqual(config.read_text(), '# original\nmodel = "model"')

    def test_no_custom_settings_clobber_or_symlink_traversal(self):
        config = self.home / ".claude.json"
        config.write_text('{"mcpServers":{"impact":{"command":"custom"}}}')
        with self.assertRaises(ValueError):
            agents.install(self.home, ["codex", "claude"])
        self.assertFalse((self.home / ".codex").exists())
        (self.home / ".cursor").symlink_to(self.home)
        with self.assertRaisesRegex(ValueError, "symlink"):
            agents.install(self.home, ["cursor"])
