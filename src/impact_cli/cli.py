"""Analyze local files or immutable PR revisions, then optionally publish."""

import argparse
from importlib.metadata import version
from pathlib import Path
import subprocess
import sys
from . import github
from .source import git, rev, snapshots
from .syntax import parse
from .graph import compare
from .render import write_outputs


def arguments(argv):
    parser = argparse.ArgumentParser(prog="impact", description=__doc__)
    parser.add_argument(
        "--version", action="version", version="impact " + version("impact-cli")
    )
    commands = parser.add_subparsers(dest="mode", required=True)
    local = commands.add_parser(
        "analyze", help="Compare the working tree, or two explicit revisions"
    )
    local.add_argument(
        "--base", default="HEAD", help="Exact base revision (default HEAD)"
    )
    local.add_argument(
        "--head",
        help="Exact head revision (default working tree, including untracked source)",
    )
    pr = commands.add_parser("pr", help="Analyze a github.com PR from a local clone")
    pr.add_argument("pull", help="PR number or URL matching origin")
    pr.add_argument(
        "--post", action="store_true", help="Create/update one GitHub comment"
    )
    pr.add_argument(
        "--images",
        action="store_true",
        help="With --post, store PNGs on impact-assets and embed them",
    )
    for cmd in [local, pr]:
        cmd.add_argument(
            "--repo", type=Path, default=Path.cwd(), help="Path to Git checkout"
        )
        cmd.add_argument(
            "--out",
            type=Path,
            help="Output directory (default .impact/working or .impact/pr-N under current directory)",
        )
        cmd.add_argument(
            "--depth",
            type=int,
            default=20,
            help="Maximum incoming call depth (default 20)",
        )
    args = parser.parse_args(argv)
    if args.depth < 0:
        parser.error("Depth must be nonnegative")
    if args.mode == "pr" and args.images and not args.post:
        parser.error("Local PNGs are always rendered. --images requires --post.")
    return args


def run(args):
    repo = Path(
        git(args.repo, "rev-parse", "--show-toplevel").decode().strip()
    ).resolve()
    if args.mode == "pr":
        project, number = github.identify(repo, args.pull)
        pr = github.revisions(repo, project, number)
        if args.post and pr[2] != "open":
            raise ValueError("Posting requires an open PR.")
        base = git(repo, "merge-base", pr[0], pr[1]).decode().strip()
        head = pr[1]
        label = f"pr-{number}"
    else:
        base = rev(repo, args.base)
        head = rev(repo, args.head) if args.head else None
        label = "working" if not head else head[:12]
    out = (args.out or Path(".impact") / label).resolve()
    print(f"Indexing {base[:12]} → {head[:12] if head else 'working tree'}", flush=True)
    old, new, changed = snapshots(repo, base, head, parse, out)
    data = compare(old, new, changed, args.depth)
    data.update(base=base, head=head or "working tree", depth=args.depth)
    if args.mode == "pr":
        data["project"] = project
    charts = write_outputs(data, out)
    print(
        f"{len(data['changes'])} symbol changes · {len(data['after']['entries'])} entry bindings · {len(data['unmapped'])} unmapped files"
    )
    print("Board:", out / "board.html")
    print("PR preview:", out / "comment.md")
    if args.mode == "pr" and args.post:
        print(
            "GitHub:",
            github.publish(project, number, pr, data, out, charts, args.images),
        )


def main(argv=None):
    args = arguments(argv)
    try:
        run(args)
    except subprocess.CalledProcessError as e:
        detail = (e.stderr or b"").decode(errors="replace").strip()
        sys.exit(f"{e.cmd[0]} failed: {detail or e.returncode}")
    except (ValueError, OSError) as e:
        sys.exit(f"impact: {e}")


if __name__ == "__main__":
    main()
