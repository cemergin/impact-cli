"""Small synthetic session exports. No client state or remote services required."""

import argparse
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import subprocess

from impact_cli import hooks, pr_writer, query
from impact_cli.provenance import claims, evidence, policy, readers, redact

KEY = "src/a.py#total"


def report():
    node = dict(label="total", path="src/a.py", line=1, last=4)
    return dict(
        base="0" * 40,
        head="1" * 40,
        changed_files=["src/a.py"],
        changes={KEY: "edited"},
        before=dict(nodes={KEY: node}, entries=[], edges=[], tests=[]),
        after=dict(
            nodes={KEY: node},
            entries=[dict(name="GET /amount", path=[KEY])],
            edges=[],
            tests=[],
        ),
        hunks=evidence.hunk_summary(
            {
                "src/a.py": {
                    "hunks": [
                        [
                            1,
                            1,
                            [
                                " def total():\n",
                                "-    return 1\n",
                                "+    return 5 if ok else 0\n",
                            ],
                        ]
                    ]
                }
            }
        ),
    )


class Fixture(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.state = self.repo / ".git" / "impact"
        self.out = self.root / "out"
        self.log = self.root / "synthetic.jsonl"
        self.data = report()
        self.args = argparse.Namespace(
            write=True, writer=None, session=None, comic=False, allow_leaks=False
        )
        self.enterContext(
            patch.dict(os.environ, {"IMPACT_WRITER": "", "IMPACT": "1", "GH_REPO": ""})
        )

    def read(self, agent, *rows):
        self.log.write_text("\n".join(map(json.dumps, rows)))
        return readers.read(agent, self.log, self.repo)


class Adapters(Fixture):
    def test_all_six_export_shapes(self):
        for agent, fixture in {
            "claude": {
                "message": {
                    "role": "assistant",
                    "content": [
                        {
                            "type": "tool_use",
                            "name": "Edit",
                            "input": {"file_path": str(self.repo / "src/a.py")},
                        }
                    ],
                }
            },
            "codex": {
                "type": "response_item",
                "payload": {
                    "type": "custom_tool_call",
                    "name": "apply_patch",
                    "input": "*** Begin Patch\n*** Update File: src/a.py\n@@\n+foo",
                },
            },
            "cursor": {
                "bubbles": [
                    {
                        "role": "assistant",
                        "toolCalls": [
                            {
                                "function": {
                                    "name": "edit_file",
                                    "arguments": json.dumps({"path": "src/a.py"}),
                                }
                            }
                        ],
                    }
                ]
            },
            "antigravity": {
                "steps": [
                    {"type": "CODE_ACTION", "codeAction": {"targetFile": "src/a.py"}}
                ]
            },
            "copilot": {
                "type": "tool.execution_start",
                "data": {"toolName": "edit", "arguments": {"path": "src/a.py"}},
            },
            "opencode": {
                "info": {"role": "assistant"},
                "parts": [
                    {
                        "type": "tool",
                        "tool": "write",
                        "state": {"input": {"filePath": "src/a.py"}},
                    }
                ],
            },
        }.items():
            with self.subTest(agent=agent):
                events = self.read(agent, fixture)
                self.assertEqual(events[-1]["kind"], "edit")
                self.assertEqual(events[-1]["files"], ["src/a.py"])

    def test_result_correlation_with_untrusted_output(self):
        events = self.read(
            "codex",
            {
                "payload": {
                    "type": "function_call",
                    "name": "exec_command",
                    "call_id": "untrusted",
                    "arguments": '{"cmd":"python -m pytest"}',
                }
            },
            {
                "payload": {
                    "type": "function_call_output",
                    "call_id": "untrusted",
                    "output": "Process exited with code 1\nsecret payload",
                }
            },
        )
        self.assertEqual(events[0]["status"], "failed")
        self.assertNotIn("secret payload", str(events))
        self.assertNotIn("untrusted", str(events))

    def test_ignore_unrelated_and_malformed_sessions(self):
        edits = self.read(
            "cursor",
            {"type": "edit", "path": "../src/a.py"},
            {"type": "edit", "path": "/tmp/src/a.py"},
            {"type": "edit", "path": "different.py"},
        )
        self.assertEqual(evidence.build(self.data, edits)["events"], [])
        self.log.write_text("bad JSON")
        with self.assertRaisesRegex(ValueError, "Invalid session"):
            readers.read("codex", self.log, self.repo)
        with self.assertRaises(ValueError):
            readers.read_all(["unknown=ignored"], self.repo)

    def test_private_material_never_serialized(self):
        env = {"USER": "exampleperson", "MY_API_KEY": "some-private-string"}
        secrets = [
            "exampleperson",
            "some-private-string",
            "ghp_123456789xyz",
            "admin@example.org",
            "/Users/alex/notes",
            "/home/someone/file",
            "AKIA123456789EXAMPLE",
            "private-key-data",
            "abcdefgh",
            "sk-proj-123456789",
            "xoxb-abcdefghijkl",
            "custom token",
        ]
        text = "exampleperson @someone some-private-string ghp_123456789xyz admin@example.org /Users/alex/notes /home/someone/file AKIA123456789EXAMPLE -----BEGIN PRIVATE KEY-----\nprivate-key-data\n-----END PRIVATE KEY----- Bearer abcdefgh sk-proj-123456789 xoxb-abcdefghijkl API_KEY='custom token'"
        self.assertTrue(redact.scan(text, env))
        clean = redact.redact(text, env)
        for secret in secrets:
            self.assertNotIn(secret, clean)
        self.assertEqual(redact.scan(clean, env), [])

    def test_edit_after_run_is_stale_and_queryable(self):
        events = self.read(
            "codex",
            dict(type="user_message", message="Fix total API_KEY=an_unpublished_value"),
            dict(type="plan", text="Check the branch"),
            dict(type="decision", text="Preserve rounding"),
            dict(type="edit", path="src/a.py", line=2),
            dict(type="run", command="pytest", exit_code=0),
            dict(type="edit", path="src/a.py", line=2),
        )
        graph = evidence.build(self.data, events)
        self.assertEqual(graph["stale"], {"codex-0-5": [KEY]})
        self.assertEqual(graph["unverified"], [KEY])
        self.assertTrue(
            {"motivates", "in", "edits", "impacts", "edited_after"}
            <= {e[1] for e in graph["edges"]}
        )
        evidence.save(self.state, self.data, graph)
        self.assertNotIn(
            b"an_unpublished_value", (self.state / "graph.sqlite3").read_bytes()
        )
        self.assertEqual(evidence.load(self.state, self.data), graph)
        self.assertIsNone(evidence.load(self.state, {**self.data, "head": "other"}))
        path = self.root / "impact.json"
        path.write_text(json.dumps(self.data))
        self.assertIn(KEY, query.execute(self.state, path, "stale", ["codex-0-5"]))
        self.assertIn(KEY, query.execute(self.state, path, "unverified"))

    def test_receipts_are_scoped_and_stale_results_do_not_verify(self):
        self.data["changed_files"].append("other.py")
        receipt = dict(
            id="a",
            timestamp=15,
            command="pytest",
            status="passed",
            stale=False,
            blobs={"src/a.py": "1", "other.py": "2"},
            covers=["src/a.py"],
        )
        self.data["receipts"] = [receipt]
        self.assertEqual(evidence.build(self.data, [])["unverified"], ["other.py"])
        self.data["receipts"].append(
            dict(receipt, id="b", command="pytest second", status="failed")
        )
        self.assertIn(KEY, evidence.build(self.data, [])["unverified"])
        self.data["receipts"].pop()
        events = self.read("opencode", dict(type="edit", path="src/a.py", timestamp=20))
        self.assertEqual(evidence.build(self.data, events)["stale"], {"a": [KEY]})
        receipt["stale"] = True
        self.assertIn(KEY, evidence.build(self.data, [])["unverified"])
        receipt["covers"] = []
        self.assertIn(KEY, evidence.build(self.data, [])["unverified"])


class Drafts(Fixture):
    def test_claims(self):
        for statement in [
            "New function total",
            "This always applies.",
            "No callers affected.",
            "All tests pass",
            "Version bump only",
            "Tests passed",
        ]:
            with self.subTest(statement=statement):
                self.assertTrue(claims.check(statement, self.data))
        self.assertFalse(
            claims.check("Changed total. Checks remain pending.", self.data)
        )
        self.assertFalse(
            claims.check("<!-- All tests pass -->\n- [ ] All tests pass", self.data)
        )
        self.assertIn("total", " ".join(claims.do_not_say(self.data)))
        self.assertNotIn("return 5", str(self.data["hunks"]))

    def test_no_session_reads_or_writer_calls_by_default(self):
        with (
            patch.object(readers, "read_all") as read,
            patch.object(pr_writer, "_invoke") as writer,
        ):
            pr_writer.write(self.args, self.repo, self.state, self.data, self.out)
            read.assert_not_called()
            writer.assert_not_called()
        self.assertFalse((self.state / "graph.sqlite3").exists())

    def test_policy_template_default_draft_and_media(self):
        (self.repo / ".github").mkdir()
        (self.repo / ".github/PULL_REQUEST_TEMPLATE.md").write_text(
            "## Description\n\n## Testing\n\n- [ ] Confirmed"
        )
        (self.repo / "AGENTS.md").write_text(
            "Disclose all AI assistance. No screenshots or images."
        )
        self.state.mkdir(parents=True)
        (self.state / "comic").write_text("always")
        body = pr_writer.write(self.args, self.repo, self.state, self.data, self.out)
        self.assertIn("AI disclosure", body)
        self.assertIn("## Description", body)
        self.assertIn("- [ ] Confirmed", body)
        self.assertEqual(body, (self.out / "pr.md").read_text())
        self.assertFalse((self.out / "comic.svg").exists())
        self.assertTrue(policy.violations("![a](url)", policy.read(self.repo)))

    def test_gate_override_does_not_allow_claims(self):
        pr_writer.enrich(self.args, self.repo, self.state, self.data)
        self.data["_policy"] = policy.read(self.repo)
        text = "Entry points updated. Tests pending. ghp_123456789abcdef"
        with self.assertRaisesRegex(ValueError, "leak"):
            pr_writer.check_publish(self.args, self.data, text)
        self.args.allow_leaks = True
        pr_writer.check_publish(self.args, self.data, text)
        with self.assertRaisesRegex(ValueError, "unsupported"):
            pr_writer.check_publish(self.args, self.data, text + " All tests pass.")

    def test_adapter_gets_redacted_payload_and_one_edit(self):
        self.read(
            "codex",
            dict(type="request", text="Fix the issue for /Users/alice/HIDDEN"),
            dict(type="edit", path="src/a.py"),
        )
        self.args.session = ["codex=" + str(self.log)]
        self.args.writer = "writer --json"
        self.state.mkdir(parents=True)
        (self.state / "comic").write_text("always")
        with patch(
            "impact_cli.pr_writer.subprocess.run",
            side_effect=[
                subprocess.CompletedProcess([], 0, b"All tests pass."),
                subprocess.CompletedProcess(
                    [], 0, b"Entry points include GET /amount. Tests pending."
                ),
            ],
        ) as run:
            body = pr_writer.write(
                self.args, self.repo, self.state, self.data, self.out
            )
        self.assertIn("pending", body)
        self.assertEqual(run.call_count, 2)
        self.assertNotIn("HIDDEN", str(run.call_args_list))
        payload = json.loads(run.call_args.kwargs["input"])
        self.assertIn("review", payload)
        self.assertTrue(payload["doNotSay"])
        self.assertTrue((self.out / "comic.svg").exists())

    def test_writer_never_invoked_against_policy(self):
        self.args.writer = "forbidden"
        (self.repo / "CONTRIBUTING.md").write_text("AI use is prohibited.")
        with (
            patch("impact_cli.pr_writer.subprocess.run") as run,
            self.assertRaisesRegex(ValueError, "restricts"),
        ):
            pr_writer.write(self.args, self.repo, self.state, self.data, self.out)
        run.assert_not_called()


class Hooks(Fixture):
    def test_reversible_hooks_in_disposable_checkout(self):
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        args = argparse.Namespace(mode="hook", action="install", post_commit=False)
        with redirect_stdout(io.StringIO()):
            hooks.manage(args, self.repo, self.state)
        script = self.state / "bin" / "gh"
        self.assertTrue(script.is_file())
        self.assertTrue(os.access(script, os.X_OK))
        for scope in ("repo", "local"):
            hooks.manage(
                argparse.Namespace(mode="off", scope=scope), self.repo, self.state
            )
            self.assertTrue(hooks.disabled(self.repo, self.state))
            with redirect_stdout(io.StringIO()):
                hooks.manage(args, self.repo, self.state)
            self.assertFalse(hooks.disabled(self.repo, self.state))
        with patch.dict(os.environ, {"IMPACT": "0"}):
            self.assertTrue(hooks.disabled(self.repo, self.state))
        args.action = "uninstall"
        hooks.manage(args, self.repo, self.state)
        self.assertFalse(script.exists())
        args.post_commit = True
        args.action = "install"
        post = self.repo / ".git/hooks/post-commit"
        post.parent.mkdir(exist_ok=True)
        post.write_text("other hook")
        with self.assertRaisesRegex(ValueError, "left unchanged"):
            hooks.manage(args, self.repo, self.state)
        self.assertEqual(post.read_text(), "other hook")
        post.unlink()
        hooks.manage(args, self.repo, self.state)
        self.assertIn("impact_cli.hooks", post.read_text())
        args.action = "uninstall"
        hooks.manage(args, self.repo, self.state)
        self.assertFalse(post.exists())

    def test_preflight_uses_checked_body_and_blocks_leaks(self):
        with (
            patch.object(hooks, "_base", return_value=self.data["base"]),
            patch.object(hooks, "_analyze", return_value=(self.data, self.out)),
            patch.object(hooks, "rev", return_value=self.data["head"]),
        ):
            args = hooks.prepare(
                self.repo, self.state, ["pr", "create", "--title", "Title"]
            )
            self.assertIn("## Verification", args[-1])
            with self.assertRaisesRegex(ValueError, "leak"):
                hooks.prepare(
                    self.repo,
                    self.state,
                    ["pr", "create", "--body=API_KEY=private-value"],
                )
            body = "Entry points updated. Tests pending."
            self.assertEqual(
                hooks.prepare(self.repo, self.state, ["pr", "create", "-b", body])[-1],
                body,
            )


class Integration(Fixture):
    def test_pr_write_import_replay_and_publish_gate(self):
        from impact_cli import cli, github

        def git(*args):
            return subprocess.check_output(
                ["git", "-C", self.repo, *args], text=True
            ).strip()

        git("init", "-q")
        git("remote", "add", "origin", "https://github.com/example/project.git")
        (self.repo / "src").mkdir()
        revisions = []
        for value in (1, 2):
            (self.repo / "src/a.py").write_text(f"def total():\n    return {value}\n")
            git("add", "src/a.py")
            git(
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=test@example.com",
                "commit",
                "-qm",
                "fixture",
            )
            revisions.append(git("rev-parse", "HEAD"))
        self.read(
            "codex",
            dict(type="request", text="Keep API_KEY=private-content private"),
            dict(type="run", command="pytest", exit_code=0),
            dict(type="edit", path="src/a.py"),
        )
        self.enterContext(
            patch.dict(os.environ, {"XDG_CACHE_HOME": str(self.root / "cache")})
        )
        self.enterContext(
            patch.object(github, "metadata", return_value=(*revisions, "open"))
        )
        publish = self.enterContext(
            patch.object(github, "publish", return_value="mocked")
        )
        self.enterContext(redirect_stdout(io.StringIO()))
        args = ["pr", "42", "--repo", str(self.repo), "--write"]
        cli.main([*args, "--session", "codex=" + str(self.log)])
        publish.assert_not_called()
        out = self.state / "pr-42"
        draft = (out / "pr.md").read_text()
        self.assertIn("stale", draft)
        self.assertNotIn("private-content", draft)
        self.assertNotIn("private-content", (out / "impact.json").read_text())
        self.assertNotIn("provenance", json.loads((out / "impact.json").read_bytes()))
        cli.main([*args, "--post"])
        self.assertEqual(publish.call_args.kwargs["draft"], draft)
        with (
            patch.object(pr_writer, "_invoke", return_value="All tests pass."),
            self.assertRaisesRegex(SystemExit, "blocked"),
        ):
            cli.main([*args, "--post", "--writer", "fixture"])
        self.assertEqual(publish.call_count, 1)
        cli.main(
            [
                "provenance",
                "--repo",
                str(self.repo),
                "--session",
                "codex=" + str(self.log),
            ]
        )
        self.assertIn(
            KEY, query.execute(self.state, None, "stale", ["codex-0-2"], repo=self.repo)
        )

    def test_unmatched_tool_output_is_not_a_request(self):
        for kind in ("tool_result", "function_call_output", "reasoning"):
            with self.subTest(kind=kind):
                self.assertEqual(
                    self.read(
                        "claude",
                        {
                            "message": {
                                "role": "user",
                                "content": [
                                    {"type": kind, "content": "unrelated content"}
                                ],
                            }
                        },
                    ),
                    [],
                )
