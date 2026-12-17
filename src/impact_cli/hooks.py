"""Reversible opt-in PATH shim and an independent Git post-commit hook."""

from argparse import Namespace
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

from .cache import replace
from .source import git, rev


def _common(repo):
    return Path(
        git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
        .decode()
        .strip()
    )


def disabled(repo, state):
    return (
        os.getenv("IMPACT") == "0"
        or (state / "off-local").exists()
        or (_common(repo) / "impact" / "off-repo").exists()
    )


def _script(state, post):
    args = [
        sys.executable,
        "-P",
        "-m",
        "impact_cli.hooks",
        "post" if post else "gh",
        str(state),
    ]
    return (
        "#!/bin/sh\n# impact-cli managed hook v1\nexec " + shlex.join(args) + ' "$@"\n'
    ).encode()


def manage(args, repo, state):
    common = _common(repo)
    flags = {"local": state / "off-local", "repo": common / "impact" / "off-repo"}
    if args.mode == "off":
        path = flags[args.scope]
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        replace(path, b"off\n")
        return
    if args.post_commit:
        path = Path(
            git(
                repo,
                "rev-parse",
                "--path-format=absolute",
                "--git-path",
                "hooks/post-commit",
            )
            .decode()
            .strip()
        )
        if (
            path.resolve() != common.resolve() / "hooks" / "post-commit"
            or path.parent.is_symlink()
        ):
            raise ValueError("Refusing to modify custom or symlinked Git hooks.")
    else:
        path = state / "bin" / "gh"
        if path.parent.is_symlink():
            raise ValueError("Refusing to modify a symlinked hook directory.")
    content = _script(state, args.post_commit)
    if path.is_symlink() or (
        path.exists() and (not path.is_file() or path.read_bytes() != content)
    ):
        raise ValueError("An existing hook differs. It was left unchanged.")
    if args.action == "uninstall":
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    if not path.exists():
        with path.open("xb") as f:
            f.write(content)
        path.chmod(0o700)
    for marker in flags.values():
        marker.unlink(missing_ok=True)
    if not args.post_commit:
        print("Activate for this shell and its coding agents:")
        print(f'export PATH={shlex.quote(str(path.parent))}:"$PATH"')


def _argument(args, *flags):
    for i, arg in enumerate(args):
        for name in flags:
            if arg == name:
                if i + 1 >= len(args):
                    raise ValueError("Missing gh option value.")
                return args[i + 1], slice(i, i + 2)
            if arg.startswith(name + "="):
                return arg[len(name) + 1 :], slice(i, i + 1)
            if len(name) == 2 and arg.startswith(name) and len(arg) > 2:
                return arg[2:], slice(i, i + 1)
    return None, None


def _base(repo, args):
    requested, _ = _argument(args, "--base", "-B")
    if requested:
        candidates = ["refs/remotes/origin/" + requested, "refs/heads/" + requested]
    else:
        candidates = [
            "refs/remotes/origin/HEAD",
            "refs/remotes/origin/main",
            "refs/remotes/origin/master",
            "refs/heads/main",
            "refs/heads/master",
        ]
    for ref in candidates:
        try:
            return git(repo, "merge-base", rev(repo, ref), "HEAD").decode().strip()
        except subprocess.CalledProcessError:
            pass
    raise ValueError("No local base ref found. Fetch the base or pass --base to gh.")


def _analyze(repo, state, base):
    out = state / "hook-report"
    subprocess.run(
        [
            sys.executable,
            "-P",
            "-m",
            "impact_cli.cli",
            "analyze",
            "--base",
            base,
            "--head",
            "HEAD",
            "--out",
            str(out),
        ],
        cwd=repo,
        stdout=sys.stderr,
        check=True,
    )
    return json.loads((out / "impact.json").read_bytes()), out


def prepare(repo, state, args):
    """Gate supplied prose or provide a local draft for ordinary gh pr create."""
    from . import pr_writer
    from .check import receipts
    from .provenance import policy

    if _argument(args, "--repo", "-R")[0] or os.getenv("GH_REPO"):
        raise ValueError(
            "Cross-repository PRs require manual review. Use IMPACT=0 to bypass."
        )
    head, _ = _argument(args, "--head", "-H")
    if head and rev(repo, head) != rev(repo, "HEAD"):
        raise ValueError("The requested PR head differs from HEAD.")
    if any(
        arg
        in (
            "--fill",
            "--fill-first",
            "--fill-verbose",
            "--web",
            "-w",
            "--editor",
            "-e",
            "--recover",
            "--template",
            "-T",
        )
        for arg in args
    ):
        raise ValueError(
            "Interactive or generated gh bodies require IMPACT=0 or an explicit --body."
        )
    body, location = _argument(args, "--body", "-b")
    file, span = _argument(args, "--body-file", "-F")
    if file is not None:
        if body is not None:
            raise ValueError("Specify one PR body.")
        body = (
            sys.stdin.read() if file == "-" else Path(file).read_text(encoding="utf8")
        )
        location = span
    remaining = args.copy()
    if location:
        del remaining[location]
        if _argument(remaining, "--body", "-b", "--body-file", "-F")[0] is not None:
            raise ValueError("Specify one PR body.")
    data, out = _analyze(repo, state, _base(repo, args))
    data["receipts"] = receipts(repo, state, data)
    context = Namespace(write=True, session=None, allow_leaks=False)
    pr_writer.enrich(context, repo, state, data)
    if body is None:
        body = pr_writer.write(context, repo, state, data, out)
    else:
        data["_policy"] = policy.read(repo)
        pr_writer.check_publish(context, data, body)
    if data["head"] != rev(repo, "HEAD"):
        raise ValueError("HEAD changed during review. Retry.")
    return [*remaining, "--body", body]


def main(mode, root, *argv):
    state = Path(root)
    args = list(argv)
    if mode == "gh":
        paths = [
            p
            for p in os.get_exec_path()
            if Path(p).resolve() != (state / "bin").resolve()
        ]
        binary = shutil.which("gh", path=os.pathsep.join(paths))
        if not binary:
            raise ValueError("The original gh was not found on PATH.")
    if mode == "post" or (
        args[:2] == ["pr", "create"] and not {"--help", "-h"}.intersection(args)
    ):
        try:
            repo = Path(
                git(Path.cwd(), "rev-parse", "--show-toplevel").decode().strip()
            )
            actual = (
                Path(git(repo, "rev-parse", "--absolute-git-dir").decode().strip())
                / "impact"
            )
        except subprocess.CalledProcessError:
            actual = None
        if actual == state and not disabled(repo, state):
            if mode == "post":
                try:
                    base = rev(repo, "HEAD^")
                except subprocess.CalledProcessError:
                    base = rev(repo, "HEAD")
                _analyze(repo, state, base)
            else:
                args = prepare(repo, state, args)
    if mode == "gh":
        # Multiple activated worktrees may each have a shim on PATH.
        # Remove this one before forwarding so two shims cannot recurse.
        os.execve(
            binary, [binary, *args], {**os.environ, "PATH": os.pathsep.join(paths)}
        )


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f"impact hook: {exc}")
