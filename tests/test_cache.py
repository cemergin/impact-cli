"""End-to-end checks for cold and warm CLI runs in isolated Git repositories."""

import io
import json
import os
from contextlib import redirect_stdout, chdir
from pathlib import Path
import subprocess
import tempfile
from unittest import TestCase
from unittest.mock import patch

from impact_cli import cache, cli


class Reports(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.enterContext(
            patch.dict(os.environ, {"XDG_CACHE_HOME": str(root / "cache")})
        )
        self.repo = root / "checkout"
        self.repo.mkdir()
        self.enterContext(chdir(self.repo))
        self.git("init", "-q")
        self.git("remote", "add", "origin", "https://github.com/owner/project.git")
        self.src = self.repo / "orders.py"
        self.src.write_text("def total():return 1")
        self.first = self.commit()
        self.out = self.repo / ".git" / "impact" / "working"
        self.open = self.enterContext(patch.object(cli, "open_board"))

    def git(self, *args):
        return subprocess.check_output(["git", *args], text=True).strip()

    def commit(self):
        self.git("add", "orders.py")
        self.git(
            "-c",
            "user.name=Local",
            "-c",
            "user.email=test@example.org",
            "commit",
            "-qm",
            "fixture",
        )
        return self.git("rev-parse", "HEAD")

    def invoke(self, *args, hit=False):
        with redirect_stdout(io.StringIO()) as output:
            with (
                patch.object(cli, "snapshots", wraps=cli.snapshots) as index,
                patch.object(cli, "report_files", wraps=cli.report_files) as render,
            ):
                cli.main(list(args))
        self.assertEqual("Cache hit" in output.getvalue(), hit)
        self.assertEqual(index.call_count, int(not hit))
        self.assertEqual(render.call_count, int(not hit))

    def test_unchanged_reuses_all_outputs_and_opens_exact_board(self):
        self.invoke("analyze")
        self.open.assert_not_called()
        self.assertEqual(self.git("status", "--porcelain"), "")
        stamps = {p: p.stat().st_mtime_ns for p in self.out.iterdir()}
        self.invoke("analyze", "--open", hit=True)
        self.open.assert_called_once_with(self.out / "board.html")
        self.assertEqual(stamps, {p: p.stat().st_mtime_ns for p in stamps})
        self.invoke("analyze", "--refresh")
        self.invoke("analyze", "--depth", "1")
        self.invoke("analyze", "--depth", "1", hit=True)

    def test_working_tree_content_and_path_changes(self):
        self.src.write_text("def total():return 2")
        self.invoke("analyze")
        self.git("add", "orders.py")
        self.invoke("analyze", hit=True)
        before = self.src.stat()
        self.src.write_text("def total():return 3")
        os.utime(self.src, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.invoke("analyze")
        extra = Path("new.ts")
        extra.write_text("export function cost(){return 1}")
        self.invoke("analyze")
        extra.write_text("export function cost(){return 2}")
        self.invoke("analyze")
        extra.unlink()
        self.src.unlink()
        self.invoke("analyze")
        data = json.loads((self.out / "impact.json").read_bytes())
        self.assertEqual(data["changes"], {"orders.py#total": "removed"})
        self.invoke("analyze", hit=True)

    def test_review_ids_follow_each_file_across_board_refreshes(self):
        def versions():
            self.invoke("analyze")
            html = (self.out / "board.html").read_text()
            ids, _ = json.JSONDecoder().raw_decode(html.split("const reviewIds=", 1)[1])
            report = json.loads((self.out / "impact.json").read_text())
            self.assertNotIn("reviewIds", report)
            self.assertNotIn("private fixture", html)
            return dict(zip(report["changed_files"], ids, strict=True))

        self.src.write_text("def total(): return 2")
        text = Path("notes.md")
        text.write_text("private fixture A")
        first = versions()
        text.write_text("private fixture B")
        second = versions()
        self.assertEqual(first["orders.py"], second["orders.py"])
        self.assertNotEqual(first["notes.md"], second["notes.md"])
        self.src.unlink()
        deleted = versions()
        self.assertNotEqual(deleted["orders.py"], second["orders.py"])
        self.assertEqual(deleted["notes.md"], second["notes.md"])
        self.invoke("analyze", hit=True)

    def test_missing_or_tampered_output_and_corrupt_manifest(self):
        self.invoke("analyze")
        (self.out / "board.html").unlink()
        self.invoke("analyze")
        (self.out / "after.png").write_bytes(b"bad")
        self.invoke("analyze")
        self.assertTrue((self.out / "after.png").read_bytes().startswith(b"\x89PNG"))
        cache.manifest_path(self.out).write_text("{broken")
        self.invoke("analyze")
        (self.out / "comment.md").unlink()
        self.invoke("analyze", hit=True)
        self.assertIn("Change impact", (self.out / "comment.md").read_text())

    def test_explicit_revisions_ignore_local_edits_and_track_head(self):
        custom = self.repo / "a custom report"
        opts = ["analyze", "--base", self.first, "--head", "HEAD", "--out", str(custom)]
        self.invoke(*opts, "--open")
        self.open.assert_called_once_with(custom / "board.html")
        self.src.write_text("def total():return 2")
        self.invoke(*opts, hit=True)
        self.commit()
        self.invoke(*opts)
        self.invoke(*opts, hit=True)
        self.invoke("analyze", "--head", "HEAD", "--out", str(custom))

    def test_renamed_pull_request_refreshes_the_board(self):
        same = (self.first, self.first, "open")
        with patch.object(
            cli.github, "metadata", return_value=(*same, "First title")
        ) as meta:
            self.invoke("pr", "42")
            meta.return_value = (*same, "Revised title")
            self.invoke("pr", "42")
            self.invoke("pr", "42", hit=True)
        board = self.repo / ".git" / "impact" / "pr-42" / "board.html"
        self.assertIn("Revised title", board.read_text())
        self.assertNotIn("First title", board.read_text())

    def test_pr_revalidates_and_publishes_even_on_hits(self):
        self.src.write_text("def total():return 2")
        second = self.commit()
        with (
            patch.object(
                cli.github, "metadata", return_value=(self.first, second, "open")
            ) as metadata,
            patch.object(cli.github, "publish", return_value="url") as publish,
        ):
            self.invoke("pr", "42", "--open")
            self.open.assert_called_once_with(
                self.repo / ".git" / "impact" / "pr-42" / "board.html"
            )
            self.src.write_text("def total():return 3")
            self.invoke("pr", "42", "--post", "--images", hit=True)
            publish.assert_called_once()
            self.assertEqual(metadata.call_count, 2)
            metadata.return_value = (self.first, self.commit(), "open")
            self.invoke("pr", "42")
            metadata.return_value = (self.first, second, "closed")
            with self.assertRaisesRegex(SystemExit, "open PR"):
                cli.main(["pr", "42", "--post"])
            publish.assert_called_once()
