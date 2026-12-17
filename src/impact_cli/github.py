"""GitHub transport. Only publish() performs remote writes."""

import base64
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from .cache import replace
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
    return pr["base"]["sha"], pr["head"]["sha"], pr["state"], pr.get("title", "")


def revisions(repo, project, number):
    info = metadata(project, number)
    base, head = info[:2]
    for sha in [base, head]:
        if not re.fullmatch("[a-f0-9]{40}", sha):
            raise ValueError("Invalid GitHub commit ID")
        try:
            rev(repo, sha)
        except subprocess.CalledProcessError:
            options = ("fetch", "--no-tags", "--no-write-fetch-head", "origin")
            try:
                git(repo, *options, sha)
            except subprocess.CalledProcessError:
                if sha != head:
                    raise
                git(repo, *options, f"refs/pull/{number}/head")
            # A force-push could have moved the PR ref during the fetch.
            rev(repo, sha)
    return info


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


START = "<!-- impact-cli:start -->"
END = "<!-- impact-cli:end -->"


def defuse_mentions(markdown):
    """Neutralize generated prose while preserving literal inline and fenced code."""
    out, fence = [], None
    for line in markdown.splitlines(keepends=True):
        if fence:
            if re.fullmatch(
                rf" {{0,3}}{fence[0]}{{{len(fence)},}}[ \t]*", line.rstrip("\r\n")
            ):
                fence = None
            out.append(line)
        elif m := re.match(r" {0,3}(`{3,}|~{3,})", line):
            fence = m[1]
            out.append(line)
        else:
            cursor = 0
            for span in re.finditer(r"(?<![\\`])(`+)(?!`).*?(?<!`)\1(?!`)", line):
                out.append(
                    re.sub(r"@(?!\u200b)", "@\u200b", line[cursor : span.start()])
                )
                out.append(span[0])
                cursor = span.end()
            out.append(re.sub(r"@(?!\u200b)", "@\u200b", line[cursor:]))
    return "".join(out)


def _digest(text):
    # gh replaces local attachment references on upload. Keep the fingerprint
    # stable across that rewrite while still hashing the PNG bytes via its tag.
    text = re.sub(
        r"(!\[(?:Proposed|Baseline) impact\]\()(?:\./impact-[a-f0-9]{64}-(?:before|after)\.png|https://github\.com/user-attachments/assets/[\w-]+)\)",
        r"\1attachment)",
        text.replace("\r\n", "\n"),
    )
    return hashlib.sha256(text.encode()).hexdigest()


def managed(previous, content, *, legacy=False):
    """Refuse to overwrite edits inside our block or malformed marker pairs."""
    if START in content or END in content:
        raise ValueError("Nested impact markers in generated content")
    content = defuse_mentions(content).strip()
    block = f"{START}\n<!-- contentSha:{_digest(content)} -->\n{content}\n{END}"
    if START not in previous and END not in previous:
        if legacy and previous.startswith(MARKER):
            return block
        return previous + ("\n\n" if previous else "") + block
    if previous.count(START) != 1 or previous.count(END) != 1:
        raise ValueError(
            "Malformed impact markers. Resolve the conflict before posting."
        )
    prefix, _, tail = previous.partition(START)
    region, end, suffix = tail.partition(END)
    match = re.fullmatch(
        r"\n<!-- contentSha:([a-f0-9]{64}) -->\n(.*)\n",
        region.replace("\r\n", "\n"),
        re.S,
    )
    if not end or not match or _digest(match[2]) != match[1]:
        raise ValueError(
            "The managed impact block was edited. Preserve edits outside its markers."
        )
    return prefix + block + suffix


def supports_attach(action="comment"):
    try:
        return b"--attach" in subprocess.check_output(
            ["gh", "pr", action, "--help"], stderr=subprocess.PIPE, timeout=10
        )
    except (OSError, subprocess.SubprocessError):
        return False


def _attach(project, number, action, files, body):
    with TemporaryDirectory() as folder:
        args = [
            "gh",
            "pr",
            action,
            str(number),
            "--repo",
            "github.com/" + project,
            "--body-file",
            "-",
        ]
        for path, raw in files.items():
            (Path(folder) / path).write_bytes(raw)
            args.extend(["--attach", path])
        return subprocess.run(
            args, cwd=folder, input=body.encode(), capture_output=True
        )


def _images(project, number, head, hosting, files, action, original):
    urls, attachments, tag = None, {}, ""
    if files:
        if hosting == "auto":
            visibility = api(f"repos/{project}")
            hosting = (
                "branch"
                if visibility.get("visibility") == "public"
                or "visibility" not in visibility
                and visibility.get("private") is False
                else "attach"
            )
        if hosting == "branch":
            sha = upload(project, number, head, files)
            urls = {
                s: f"https://github.com/{project}/blob/{sha}/pr-{number}/{s}.png?raw=true"
                for s in files
            }
        elif hosting == "attach":
            digest = hashlib.sha256(b"".join(files.values())).hexdigest()
            tag = f"\n\n<!-- impact-cli:attachments:{digest} -->"
            region = original.partition(START)[2].partition(END)[0]
            known = dict(
                re.findall(
                    r"!\[(Proposed|Baseline) impact\]\((https://github\.com/user-attachments/assets/[\w-]+)\)",
                    region,
                )
            )
            names = {"after": "Proposed", "before": "Baseline"}
            if tag in region and all(names[s] in known for s in files):
                urls = {s: known[names[s]] for s in files}
            elif (action == "edit" or not original) and supports_attach(action):
                # --edit-last can target an unrelated human comment. Only let
                # gh create a new one or update an explicitly identified PR.
                urls = {s: f"./impact-{digest}-{s}.png" for s in files}
                attachments = {urls[s]: raw for s, raw in files.items()}
            else:
                tag = ""
        else:
            raise ValueError("Unknown image hosting mode")

    return urls, attachments, tag


def _body(data, charts, draft, files, urls, tag, original):
    generated = summary(data, charts, urls) if draft is None else draft
    if draft is not None and files:
        if urls:
            generated += "\n\n" + "\n\n".join(
                f"![{'Proposed' if s == 'after' else 'Baseline'} impact]({url})"
                for s, url in urls.items()
            )
        else:
            generated += "\n\n" + "\n\n".join(
                "```mermaid\n" + charts[s] + "\n```" for s in files
            )
    return managed(original, generated + tag, legacy=draft is None)


def publish(
    project,
    number,
    expected,
    data,
    out,
    charts,
    images,
    artifacts,
    hosting="auto",
    draft=None,
):
    root = f"repos/{project}"
    comments = f"{root}/issues/{number}/comments"
    pull = f"{root}/pulls/{number}"

    def check():
        current = metadata(project, number)
        if (
            current[:3] != expected[:3]
            or current[2] != "open"
            or data["head"] != current[1]
        ):
            raise ValueError(
                "PR is closed or its revisions changed. Re-run the analysis."
            )

    check()
    actor = (
        "github-actions[bot]"
        if os.getenv("GITHUB_ACTIONS") == "true"
        else api("user")["login"]
    )

    def existing():
        if draft is not None:
            pr = api(pull)
            if (pr.get("user") or {}).get("login") != actor:
                raise ValueError(
                    "Only the PR author can publish a generated description."
                )
            return pr
        pages = api(comments + "?per_page=100", paginate=True)
        return next(
            (
                c
                for page in pages
                for c in page
                if (c.get("user") or {}).get("login") == actor
                and (
                    START in (c.get("body") or "")
                    or (c.get("body") or "").startswith(MARKER)
                )
            ),
            None,
        )

    previous = existing()
    original = (previous or {}).get("body") or ""
    # Reject conflicts before creating any remote assets.
    managed(original, "", legacy=draft is None)
    action = "edit" if draft is not None else "comment"
    files = (
        {s: artifacts[s + ".png"] for s in visible_sides(data, charts)}
        if images
        else {}
    )
    urls, attachments, tag = _images(
        project, number, data["head"], hosting, files, action, original
    )
    body = _body(data, charts, draft, files, urls, tag, original)
    replace(out / "comment.md", body.encode())
    if previous and original == body:
        return previous["html_url"]
    check()
    if previous and (current := existing()) != previous:
        if (
            not current
            or current.get("id") != previous.get("id")
            or current.get("body") != previous.get("body")
        ):
            raise ValueError(
                "The PR text changed while preparing the update. Re-run before posting."
            )
    if attachments:
        result = _attach(project, number, action, attachments, body)
        url = result.stdout.decode(errors="replace").strip()
        if result.returncode == 0:
            return url
        # Partial uploads can still write a comment. Never blindly retry a POST.
        if url or existing() != previous:
            raise ValueError(
                "GitHub reported a partial upload. Inspect the published text before retrying."
            )
        urls, tag = None, ""
        body = _body(data, charts, draft, files, urls, tag, original)
        replace(out / "comment.md", body.encode())
        check()
    if draft is not None:
        result = api(pull, {"body": body}, "PATCH")
    elif previous:
        result = api(
            f"{root}/issues/comments/{previous['id']}", {"body": body}, "PATCH"
        )
    else:
        result = api(comments, {"body": body}, "POST")
    return result["html_url"]
