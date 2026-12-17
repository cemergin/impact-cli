import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from impact_cli import github


class Posting(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.expected = ("b" * 40, "a" * 40, "open")
        self.data = {
            "head": self.expected[1],
            "after": {"nodes": {"one": 1}},
            "before": {"nodes": {}},
        }
        self.comments = [
            [dict(user={"login": "someone-else"}, body=github.MARKER, id=5)]
        ]
        self.writes = []
        self.rev = self.expected

        def api(path, body=None, method="GET", paginate=False):
            if method != "GET":
                self.writes.append((path, method, body))
            if "/pulls/" in path:
                return dict(
                    base={"sha": self.rev[0]},
                    head={"sha": self.rev[1]},
                    state=self.rev[2],
                )
            if path == "user":
                return {"login": "me"}
            if paginate:
                return self.comments
            if "matching-refs" in path:
                return []
            if "/git/" in path:
                return {"sha": "c" * 40}
            return {"html_url": "posted"}

        self.enterContext(patch.dict("os.environ", {"GITHUB_ACTIONS": "false"}))
        self.enterContext(patch.object(github, "api", side_effect=api))
        self.enterContext(
            patch.object(
                github,
                "summary",
                side_effect=lambda d, c, urls: github.MARKER + str(urls),
            )
        )

    def publish(self, images=False):
        return github.publish(
            "owner/project", 42, self.expected, self.data, self.out, {}, images
        )

    def test_create_then_update_only_own_marked_comment(self):
        self.publish()
        self.assertEqual(
            self.writes[0][:2], ("repos/owner/project/issues/42/comments", "POST")
        )
        self.comments.append(
            [
                dict(
                    user={"login": "me"},
                    body=github.MARKER + "old",
                    id=12,
                    html_url="same",
                )
            ]
        )
        self.publish()
        self.assertEqual(
            self.writes[1][:2], ("repos/owner/project/issues/comments/12", "PATCH")
        )
        self.comments[-1][0]["body"] = self.writes[1][2]["body"]
        self.assertEqual(self.publish(), "same")
        self.assertEqual(len(self.writes), 2)

    def test_images_are_pinned_to_asset_commit(self):
        (self.out / "after.png").write_bytes(b"only png")
        self.publish(True)
        self.assertEqual(self.writes[-2][2]["ref"], "refs/heads/impact-assets")
        self.assertIn(
            "/blob/" + "c" * 40 + "/pr-42/after.png?raw=true",
            self.writes[-1][2]["body"],
        )
        self.assertEqual(self.writes[2][2]["parents"], [])

    def test_stale_head_prevents_writes(self):
        self.rev = ("b" * 40, "d" * 40, "open")
        with self.assertRaises(ValueError):
            self.publish(True)
        self.assertEqual(self.writes, [])

    def test_existing_branch_must_be_owned(self):
        refs = [{"ref": "refs/heads/impact-assets", "object": {"sha": "d" * 40}}]
        with patch.object(
            github, "api", side_effect=[refs, {"message": "ordinary work"}]
        ) as call:
            with self.assertRaises(ValueError):
                github.upload("owner/project", 42, "a" * 40, {"after": b"png"})
            self.assertEqual(call.call_count, 2)

    def test_same_tree_does_not_commit_again(self):
        refs = [{"ref": "refs/heads/impact-assets", "object": {"sha": "d" * 40}}]
        parent = {"message": "impact-cli assets for PR #42", "tree": {"sha": "e" * 40}}
        with patch.object(
            github, "api", side_effect=[refs, parent, {"sha": "f" * 40}, parent["tree"]]
        ) as call:
            self.assertEqual(
                github.upload("owner/project", 42, "a" * 40, {"after": b"png"}),
                "d" * 40,
            )
            self.assertEqual(call.call_count, 4)

    def test_wrong_repo_rejected(self):
        with patch.object(
            github, "git", return_value=b"git@github.com:owner/project.git"
        ):
            with self.assertRaises(ValueError):
                github.identify(".", "https://github.com/other/repo/pull/42")
            self.assertEqual(
                github.identify(".", "https://github.com/owner/project/pull/42"),
                ("owner/project", 42),
            )
