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
                    title="Improve review navigation",
                )
            if path == "repos/owner/project":
                return {"private": False}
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
            "owner/project",
            42,
            self.expected,
            self.data,
            self.out,
            {},
            images,
            {"after.png": b"only png"},
        )

    def test_create_then_update_only_own_marked_comment(self):
        self.comments[0].insert(0, dict(user=None, body=github.MARKER, id=4))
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

    def test_defuse_handles_code_and_is_idempotent(self):
        original = "@alice `@code` @team/dev\n~~~py\n@decorator\n~~~\n@bob"
        result = github.defuse_mentions(original)
        self.assertEqual(
            result,
            "@\u200balice `@code` @\u200bteam/dev\n~~~py\n@decorator\n~~~\n@\u200bbob",
        )
        self.assertEqual(github.defuse_mentions(result), result)

    def test_managed_region_preserves_notes_and_refuses_overwrite(self):
        previous = github.managed("my notes @alice", "first") + "\nmore notes"
        new = github.managed(previous, "second @bob")
        self.assertTrue(new.startswith("my notes @alice"))
        self.assertTrue(new.endswith("\nmore notes"))
        self.assertIn("second @\u200bbob", new)
        self.assertEqual(github.managed(new, "second @bob"), new)
        with self.assertRaisesRegex(ValueError, "edited"):
            github.managed(new.replace("second", "third"), "replacement")
        with self.assertRaises(ValueError):
            github.managed(new + github.END, "replacement")

    def test_edited_comment_aborts_before_image_upload(self):
        body = github.managed("my note", "first").replace("first", "edited")
        self.comments[0].append(dict(id=12, user={"login": "me"}, body=body))
        with self.assertRaises(ValueError):
            self.publish(True)
        self.assertFalse(self.writes)

    def test_fetch_falls_back_to_pr_ref_and_verifies_expected_sha(self):
        import subprocess

        error = subprocess.CalledProcessError(1, "git")
        with (
            patch.object(
                github, "rev", side_effect=[self.expected[0], error, self.expected[1]]
            ) as verify,
            patch.object(github, "git", side_effect=[error, b""]) as fetch,
        ):
            self.assertEqual(
                github.revisions(".", "owner/project", 42),
                (*self.expected, "Improve review navigation"),
            )
        self.assertEqual(fetch.call_args.args[-1], "refs/pull/42/head")
        self.assertEqual(verify.call_args.args[-1], self.expected[1])

    def test_private_attach_and_failure_fallback(self):
        import subprocess

        api = github.api.side_effect

        def private(path, *args, **kwargs):
            if path == "repos/owner/project":
                return {"visibility": "private", "private": True}
            return api(path, *args, **kwargs)

        github.api.side_effect = private

        def upload(args, cwd, input, **kwargs):
            self.assertEqual(args[0:4], ["gh", "pr", "comment", "42"])
            self.assertNotIn("--edit-last", args)
            name = args[args.index("--attach") + 1]
            self.assertEqual((Path(cwd) / name).read_bytes(), b"only png")
            self.assertIn(name.encode(), input)
            return subprocess.CompletedProcess(args, 0, stdout=b"posted\n")

        with (
            patch.object(github, "supports_attach", return_value=True),
            patch.object(subprocess, "run", side_effect=upload),
        ):
            self.assertEqual(self.publish(True), "posted")
        self.assertEqual(self.writes, [])
        with (
            patch.object(github, "supports_attach", return_value=True),
            patch.object(
                github,
                "_attach",
                return_value=subprocess.CompletedProcess([], 1, stdout=b""),
            ),
        ):
            self.publish(True)
        self.assertEqual(len(self.writes), 1)
        self.assertIn("None", self.writes[0][2]["body"])
        with patch.object(github, "supports_attach", return_value=False):
            self.publish(True)
        self.assertEqual(len(self.writes), 2)
        self.assertIn("None", self.writes[1][2]["body"])
        with (
            patch.object(github, "supports_attach", return_value=True),
            patch.object(
                github,
                "_attach",
                return_value=subprocess.CompletedProcess([], 1, stdout=b"partial"),
            ),
        ):
            with self.assertRaisesRegex(ValueError, "partial"):
                self.publish(True)
        self.assertEqual(len(self.writes), 2)

    def test_draft_updates_only_own_description_and_preserves_user_text(self):
        api = github.api.side_effect
        author = "me"

        def own_pr(path, *args, **kwargs):
            result = api(path, *args, **kwargs)
            if "/pulls/" in path:
                result.update(body="Human text", user={"login": author}, html_url="url")
            return result

        github.api.side_effect = own_pr

        def publish():
            return github.publish(
                "owner/project",
                42,
                self.expected,
                self.data,
                self.out,
                {},
                False,
                {},
                draft="Generated @bob",
            )

        self.assertEqual(publish(), "url")
        self.assertEqual(self.writes[0][:2], ("repos/owner/project/pulls/42", "PATCH"))
        self.assertTrue(self.writes[0][2]["body"].startswith("Human text"))
        self.assertIn("Generated @\u200bbob", self.writes[0][2]["body"])
        author = "someone-else"
        with self.assertRaisesRegex(ValueError, "author"):
            publish()
        self.assertEqual(len(self.writes), 1)

    def test_attachment_rewrites_are_idempotent_and_existing_comment_is_never_edit_last(
        self,
    ):
        files = {"after": b"image"}
        with patch.object(github, "supports_attach", return_value=True):
            urls, attachments, tag = github._images(
                "owner/repo", 42, self.expected[1], "attach", files, "comment", ""
            )
            self.assertEqual(attachments[urls["after"]], b"image")
            first = github.managed("", f"![Proposed impact]({urls['after']})" + tag)
            url = "https://github.com/user-attachments/assets/1234-abcd"
            published = first.replace(urls["after"], url)
            reused, pending, marker = github._images(
                "owner/repo",
                42,
                self.expected[1],
                "attach",
                files,
                "comment",
                published,
            )
            self.assertEqual(reused, {"after": url})
            self.assertEqual(pending, {})
            self.assertEqual(
                github.managed(published, f"![Proposed impact]({url})" + marker),
                published,
            )
            self.assertEqual(
                github._images(
                    "owner/repo",
                    42,
                    self.expected[1],
                    "attach",
                    {"after": b"new image"},
                    "comment",
                    published,
                ),
                (None, {}, ""),
            )

    def test_explicit_branch_and_attach_skip_visibility_probe(self):
        with (
            patch.object(github, "api") as lookup,
            patch.object(github, "upload", return_value="a" * 40),
            patch.object(github, "supports_attach", return_value=False),
        ):
            urls, _, _ = github._images(
                "owner/repo",
                42,
                self.expected[1],
                "branch",
                {"after": b"png"},
                "comment",
                "",
            )
            self.assertIn("blob/" + "a" * 40, urls["after"])
            self.assertEqual(
                github._images(
                    "owner/repo",
                    42,
                    self.expected[1],
                    "attach",
                    {"after": b"png"},
                    "comment",
                    "",
                ),
                (None, {}, ""),
            )
            lookup.assert_not_called()
