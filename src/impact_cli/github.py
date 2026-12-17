"""GitHub transport. Only publish() performs remote writes."""

import base64
import json
import os
import re
import subprocess
from .source import git, rev
from .render import summary, visible_sides

MARKER = "<!-- impact-cli:report:v1 -->"
BRANCH = "impact-assets"


def api(path, body=None, method="GET", paginate=False):
    args = ["gh", "api", "--hostname", "github.com", path, "--method", method]
    if paginate:
        args += ["--paginate", "--slurp"]
    if body is not None:
        args += ["--input", "-"]
    output = subprocess.check_output(
        args,
        input=json.dumps(body).encode() if body is not None else None,
        stderr=subprocess.PIPE,
    )
    return json.loads(output)


def identify(repo, value):
    origin = (
        git(repo, "remote", "get-url", "origin").decode().strip().removesuffix(".git")
    )
    m = re.fullmatch(
        r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)([\w.-]+/[\w.-]+)",
        origin,
    )
    if not m:
        raise ValueError("PR mode requires a github.com origin in the local clone.")
    project = m[1]
    url = re.fullmatch(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)/?", value)
    if url:
        if url[1].lower() != project.lower():
            raise ValueError("PR URL does not match the clone origin.")
        value = url[2]
    if not re.fullmatch("[1-9][0-9]*", value):
        raise ValueError("Expected a PR number or github.com pull URL.")
    return project, int(value)


def metadata(project, number):
    pr = api(f"repos/{project}/pulls/{number}")
    return pr["base"]["sha"], pr["head"]["sha"], pr["state"]


def revisions(repo, project, number):
    base, head, state = metadata(project, number)
    for sha in [base, head]:
        if not re.fullmatch("[a-f0-9]{40}", sha):
            raise ValueError("Invalid GitHub commit ID")
        try:
            rev(repo, sha)
        except subprocess.CalledProcessError:
            git(repo, "fetch", "--no-tags", "--no-write-fetch-head", "origin", sha)
    return base, head, state


def upload(project, number, head, files):
    root = f"repos/{project}/git"
    refs = api(f"{root}/matching-refs/heads/{BRANCH}")
    parent = next(
        (r["object"]["sha"] for r in refs if r["ref"] == "refs/heads/" + BRANCH), None
    )
    tree = {}
    if parent:
        commit = api(f"{root}/commits/{parent}")
        if not commit["message"].startswith("impact-cli assets for PR #"):
            raise ValueError(
                "The impact-assets branch is already in use by another process."
            )
        tree["base_tree"] = commit["tree"]["sha"]
    items = []
    for name, raw in sorted(files.items()):
        blob = api(
            f"{root}/blobs",
            dict(content=base64.b64encode(raw).decode(), encoding="base64"),
            "POST",
        )
        items.append(
            dict(
                path=f"pr-{number}/{name}.png",
                type="blob",
                mode="100644",
                sha=blob["sha"],
            )
        )
    new = api(f"{root}/trees", dict(**tree, tree=items), "POST")["sha"]
    if new == tree.get("base_tree"):
        return parent
    sha = api(
        f"{root}/commits",
        dict(
            message=f"impact-cli assets for PR #{number} at {head}",
            tree=new,
            parents=[parent] if parent else [],
        ),
        "POST",
    )["sha"]
    if parent:
        api(f"{root}/refs/heads/{BRANCH}", dict(sha=sha, force=False), "PATCH")
    else:
        api(f"{root}/refs", dict(ref="refs/heads/" + BRANCH, sha=sha), "POST")
    return sha


def publish(project, number, expected, data, out, charts, images):
    def check():
        current = metadata(project, number)
        if current != expected or current[2] != "open" or data["head"] != current[1]:
            raise ValueError(
                "PR is closed or its revisions changed. Re-run the analysis."
            )

    check()
    root = f"repos/{project}"
    comments = f"{root}/issues/{number}/comments"
    actor = (
        "github-actions[bot]"
        if os.getenv("GITHUB_ACTIONS") == "true"
        else api("user")["login"]
    )
    pages = api(comments + "?per_page=100", paginate=True)
    previous = next(
        (
            c
            for page in pages
            for c in page
            if c["user"]["login"] == actor and (c.get("body") or "").startswith(MARKER)
        ),
        None,
    )
    urls = None
    if images:
        files = {
            s: (out / (s + ".png")).read_bytes() for s in visible_sides(data, charts)
        }
        if files:
            sha = upload(project, number, data["head"], files)
            urls = {
                s: f"https://github.com/{project}/blob/{sha}/pr-{number}/{s}.png?raw=true"
                for s in files
            }
    body = summary(data, charts, urls)
    (out / "comment.md").write_text(body, encoding="utf8")
    if previous and previous["body"] == body:
        return previous["html_url"]
    check()
    if previous:
        result = api(
            f"{root}/issues/comments/{previous['id']}", {"body": body}, "PATCH"
        )
    else:
        result = api(comments, {"body": body}, "POST")
    return result["html_url"]
