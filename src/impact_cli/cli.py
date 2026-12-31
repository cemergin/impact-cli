"""Analyze local files or immutable PR revisions, then optionally publish."""

import argparse
from contextlib import closing
import json
from importlib.metadata import version
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
import math
from . import cache, check, github, history, pr_writer, prompt, quality, query
from .source import git, rev, snapshots, supported, working
from .syntax import parse
from .graph import compare
from .logic import hop_checks, readable_sources, logic
from .render import report_files, summary
from .references import excerpts
from .store import Facts
from .provenance.evidence import hunk_summary


def arguments(argv):
    parser = argparse.ArgumentParser(prog="impact", description=__doc__)
    parser.add_argument(
        "--version", action="version", version="impact " + version("impact-cli")
    )
    commands = parser.add_subparsers(dest="mode", required=True)
    pr = commands.add_parser("pr", help="Analyze a github.com PR from a local clone")
    pr.add_argument("pull", help="PR number or URL matching origin")
    pr.add_argument(
        "--post",
        action="store_true",
        help="Publish a comment or, with --write, update the PR body",
    )
    pr.add_argument(
        "--images", action="store_true", help="Include diagrams when posting"
    )
    pr.add_argument("--hosting", choices=("auto", "branch", "attach"), default="auto")
    pr_writer.register(commands, pr)
    query.register(commands)
    prompt.register(commands)
    check.register(commands)
    for name, desc in (
        ("ui", "Open a saved board"),
        ("certify", "Print the review certificate"),
        ("wiki", "Export an impact map as Markdown"),
        ("matrix", "Export a searchable offline review matrix as HTML"),
    ):
        cmd = commands.add_parser(name, help=desc)
        cmd.add_argument("--repo", type=Path, default=Path.cwd())
        cmd.add_argument(
            "--report",
            type=Path,
            help="Report directory or impact.json (default latest)",
        )
        if name in ("wiki", "matrix"):
            cmd.add_argument("--out", type=Path, required=True)
    local = commands.add_parser("analyze", help="Compare a checkout or two revisions")
    for cmd in (pr, local):
        cmd.add_argument(
            "--quality",
            type=Path,
            help="Read a quality JSON report matching both commits",
        )
    diff = commands.add_parser("diff", help="Print structural symbol changes")
    diff.add_argument("--json", action="store_true")
    watch = commands.add_parser(
        "watch", help="Re-analyze working files when inputs change"
    )
    watch.add_argument("--interval", type=float, default=2)
    watch.add_argument("--once", action="store_true")
    for cmd in (local, diff, watch, pr):
        if cmd != pr:
            cmd.add_argument(
                "--base", default="HEAD", help="Exact base revision (default HEAD)"
            )
            if cmd != watch:
                cmd.add_argument(
                    "--head", help="Exact head revision (default working tree)"
                )
        cmd.add_argument(
            "--open", action="store_true", dest="open_board", help="Open the HTML board"
        )
        cmd.add_argument(
            "--refresh",
            action="store_true",
            help="Rebuild the report and reparse files",
        )
        cmd.add_argument("--repo", type=Path, default=Path.cwd())
        cmd.add_argument(
            "--out",
            type=Path,
            help="Output directory (default under the Git directory)",
        )
        cmd.add_argument(
            "--depth",
            type=int,
            default=20,
            help="Maximum incoming call depth (default 20)",
        )
        cmd.add_argument(
            "--scip", type=Path, help="Compiler index matching the proposed snapshot"
        )
        cmd.add_argument(
            "--base-scip", type=Path, help="Matching baseline index to pair with --scip"
        )
        cmd.add_argument(
            "--require-method-mapping",
            action="store_true",
            help="Return inconclusive for supported source files without a mapped method change",
        )
        cmd.add_argument(
            "--since",
            help="Select a local base or mark new PR impact since a revision or last",
        )
        group = cmd.add_mutually_exclusive_group()
        group.add_argument(
            "--history-commits",
            type=int,
            default=200 if cmd is pr else 0,
            metavar="N",
            help="Inspect N recent commits for co-changes (default 200 for PRs, off locally)",
        )
        group.add_argument(
            "--no-history", dest="history_commits", action="store_const", const=0
        )
        for what in ("entries", "modules", "risk"):
            cmd.add_argument("--max-" + what, type=int, metavar="N")
        for gate in ("new-cycle", "boundary-violation"):
            cmd.add_argument("--fail-on-" + gate, action="store_true")
    args = parser.parse_args(argv)
    if getattr(args, "base_scip", None):
        if not args.scip:
            parser.error("--base-scip requires --scip")
        if args.mode == "pr" and args.since:
            parser.error(
                "Paired indexes require a two-revision comparison. Omit --since."
            )
    for option in (
        "depth",
        "history_commits",
        "max_entries",
        "max_modules",
        "max_risk",
    ):
        if (getattr(args, option, 0) or 0) < 0:
            parser.error("--" + option.replace("_", "-") + " must be nonnegative")
    if args.mode == "watch" and (
        not math.isfinite(args.interval) or args.interval < 0.1
    ):
        parser.error("--interval must be at least 0.1 seconds")
    if args.mode == "pr":
        if args.images and not args.post:
            parser.error("Local PNGs are always rendered. --images requires --post.")
        if not args.write and (args.writer or args.comic or args.allow_leaks):
            parser.error("--writer, --comic and --allow-leaks require --write")
    return args


def open_board(path):
    if sys.platform == "darwin":
        subprocess.run(["open", str(path)], check=True, stderr=subprocess.PIPE)
    else:
        import webbrowser

        if not webbrowser.open(path.as_uri()):
            raise OSError(f"Could not open a browser. Open {path} manually.")


def update(path, raw):
    if path.is_symlink() or not path.is_file() or path.read_bytes() != raw:
        path.parent.mkdir(exist_ok=True, parents=True)
        cache.replace(path, raw)


def gate(args, data):
    checks = {
        "entries": len(data["after"]["entries"]),
        "modules": len(data["modules"]),
        "risk": data["risk"],
    }
    limits = {
        k: getattr(args, "max_" + k)
        for k in checks
        if getattr(args, "max_" + k) is not None
    }
    failures = [
        f"{k} {checks[k]} > {cap}" for k, cap in limits.items() if checks[k] > cap
    ]
    if args.fail_on_new_cycle and data["new_cycles"]:
        failures.append("new cycle")
    if args.fail_on_boundary_violation and data["boundary_violations"]:
        failures.append("forbidden module dependency")
    if failures:
        print("Policy failed · " + ", ".join(failures), file=sys.stderr)
        return 1
    if args.require_method_mapping:
        missing = [p for p in data["unmapped"] if supported(p)]
        if missing:
            print(
                f"Inconclusive · no mapped method changes in {len(missing)} source file(s) · "
                + ", ".join(missing[:4]),
                file=sys.stderr,
            )
            return 2
    if (
        limits
        or args.fail_on_new_cycle
        or args.fail_on_boundary_violation
        or args.require_method_mapping
    ):
        for side in (data["before"], data["after"]):
            if side["frontier"] or set(side["parse_issues"]).intersection(
                data["changed_files"]
            ):
                print(
                    "Inconclusive · changed file parse errors or truncated caller search",
                    file=sys.stderr,
                )
                return 2
    return 0


def mark_since(data, previous, since):
    prior_entries = {
        (e["kind"], e["name"], e["path"][0])
        for e in previous.get("after", {}).get("entries", [])
    }
    entries = []
    for entry in data["after"]["entries"]:
        entry["new_since"] = (
            entry["kind"],
            entry["name"],
            entry["path"][0],
        ) not in prior_entries
        if entry["new_since"]:
            entries.append(entry["name"])
    fresh = sorted(set(data["changes"]) - set(previous.get("changes", {})))
    data["since"] = {
        "revision": since,
        "symbols": fresh,
        "entries": entries,
    }
    fresh_set = set(fresh)
    for k, d in data["change_details"].items():
        d["new_since"] = k in fresh_set


def display(args, data, out):
    if args.mode == "diff":
        if args.json:
            print(
                json.dumps(
                    {
                        k: data[k]
                        for k in (
                            "base",
                            "head",
                            "change_details",
                            "call_deltas",
                            "new_module_edges",
                            "new_cycles",
                            "boundary_violations",
                            "risk",
                            "unmapped",
                            *(["since"] if "since" in data else []),
                        )
                    },
                    sort_keys=True,
                )
            )
        else:
            for k, detail in data["change_details"].items():
                print(
                    detail["change_kind"],
                    k,
                    "← " + detail["moved_from"] if "moved_from" in detail else "",
                )
    else:
        print(
            f"{len(data['changes'])} symbol changes · {len(data['after']['entries'])} entry bindings · {len(data['unmapped'])} unmapped files · risk {data['risk']}/100"
        )
        if data.get("quality"):
            print(quality.markdown(data["quality"]))
        commands = data.get("test_commands", [])
        if commands:
            print(f"Suggested test commands ({len(commands)})")
            for command in commands[:5]:
                print("  " + command)
            if len(commands) > 5:
                print("  See all with impact query tests --cmd")
        print("Board:", out / "board.html")
        print("PR preview:", out / "comment.md")


def analyze(args, repo, state, repeat=False):
    project = number = None
    if args.mode == "pr":
        project, number = github.identify(repo, args.pull)
        pr = github.revisions(repo, project, number)
        if args.post and pr[2] != "open":
            raise ValueError("Posting requires an open PR.")
        base = git(repo, "merge-base", pr[0], pr[1]).decode().strip()
        head = pr[1]
        label = f"pr-{number}"
        title = pr[3] if len(pr) > 3 else ""
        scope = ("pr", project, number, pr[0], title)
    else:
        base = rev(repo, args.base)
        head = rev(repo, args.head) if getattr(args, "head", None) else None
        label = head[:12] if head else "working"
        scope = "commits" if head else "working"
    tip = head or (base if args.base == "HEAD" else rev(repo, "HEAD"))
    checkpoint = state / (label if project else "local") / "state.json"
    since = None
    if args.since:
        since = args.since
        if since == "last":
            if not checkpoint.exists():
                raise ValueError(
                    "No previous comparison. Analyze once without --since."
                )
            since = json.loads(checkpoint.read_bytes())["tip"]
        since = rev(repo, since)
        if not project:
            base = since
    out = (args.out or state / label).resolve()
    updates, local = ({}, {}) if head else working(repo, tip, out)
    manifest = cache.manifest_path(out)
    receipts = state / "receipts.json"
    scip = args.scip.read_bytes() if args.scip else None
    base_scip = args.base_scip.read_bytes() if args.base_scip else None
    measurements = quality.for_comparison(
        state, base, head, getattr(args, "quality", None)
    )
    scope = [
        measurements,
        scope,
        args.history_commits,
        git(repo, "rev-parse", "--is-shallow-repository").strip().decode()
        if args.history_commits
        else None,
        since,
        cache.digest(scip) if scip is not None else None,
        cache.digest(base_scip) if base_scip is not None else None,
        cache.digest(receipts.read_bytes()) if receipts.is_file() else None,
    ]
    key = cache.fingerprint(repo, base, tip, args.depth, scope, updates)
    files = None if args.refresh and not repeat else cache.load(manifest, key, out)
    if files is not None:
        if repeat:
            return 0
        data = json.loads(files["impact.json"])
        if check.receipts(repo, state, data) != data.get("receipts", []):
            files = None

    def status(*values):
        if args.mode != "diff":
            print(*values, flush=True)

    if files is None:
        status(f"Indexing {base[:12]} → {head[:12] if head else 'working tree'}")
        with closing(Facts(state, args.refresh and not repeat)) as store:
            old, new, changed, patches, configs, hashes, trees = snapshots(
                repo, base, tip, parse, updates, local, store
            )
            store.flush()
            status(f"Parsed {store.misses} files · reused {store.hits}")
            diagram = {}
            data = compare(
                old,
                new,
                changed,
                args.depth,
                configs,
                scip,
                trees,
                diagram=diagram,
                base_scip=base_scip,
            )
            if since:
                previous = {}
                if since == tip and head:
                    previous = data
                elif since != base:
                    _, prior, paths, _, prev_configs, _, prev_trees = snapshots(
                        repo, base, since, parse, {}, {}, store
                    )
                    previous = compare(
                        old, prior, paths, args.depth, prev_configs, trees=prev_trees
                    )
                mark_since(data, previous, since)
            for side in ("before", "after"):
                store.save_edges(key + ":" + side, data[side]["edges"])
        data.update(
            base=base,
            head=head or "working tree",
            tip=tip,
            blobs=hashes,
            depth=args.depth,
            hunks=hunk_summary(patches),
        )
        if measurements:
            data["quality"] = measurements
        if project:
            data.update(project=project, pr_number=number, pr_title=title)
        if args.history_commits:
            data["history"] = history.signals(repo, data, args.history_commits)
        data["test_commands"] = check.commands(repo, data)
        data["receipts"] = check.receipts(repo, state, data)
        sources = readable_sources(repo, trees, local, data)
        files = report_files(
            data,
            patches,
            trees=trees,
            snippets=excerpts(repo, trees, local, data, patches),
            diagram=diagram,
            logic={
                "functions": logic(data, sources),
                "hops": hop_checks(data, sources),
            },
        )
        cache.save(manifest, key, out, files)
    else:
        status("Cache hit · reusing unchanged report")
    charts = {side: files[side + ".mmd"].decode("utf8") for side in ("before", "after")}
    update(out / "comment.md", summary(data, charts).encode())
    update(state / "latest.json", json.dumps({"out": str(out)}).encode())
    update(checkpoint, json.dumps({"tip": tip}).encode())
    display(args, data, out)
    if args.open_board and not repeat:
        open_board(out / "board.html")
    result = gate(args, data)
    if args.mode == "pr":
        draft = pr_writer.write(args, repo, state, data, out) if args.write else None
        if draft is not None:
            status("Draft:", out / "pr.md")
        if args.post and not result:
            if args.write:
                pr_writer.check_publish(args, data, draft)
            images = args.images and data.get("_policy", {}).get("media", True)
            status(
                "GitHub:",
                github.publish(
                    project,
                    number,
                    pr,
                    data,
                    out,
                    charts,
                    images,
                    files,
                    hosting=args.hosting,
                    draft=draft,
                ),
            )
    return result


def export_matrix(args, state):
    from .matrix import html

    data, path = query.read_report(state, args.report)
    if (
        args.out.suffix.lower() != ".html"
        or args.out.resolve() == path.with_name("board.html").resolve()
    ):
        raise ValueError("Choose a separate HTML file for the matrix, e.g. review.html")
    update(args.out, html(data))
    print("Matrix:", args.out)
    return 0


def run(args):
    if args.mode == "query" and args.verb == "matrix" and args.report is not None:
        return query.run(args, None, None)
    if args.mode == "matrix" and args.report is not None:
        return export_matrix(args, None)
    if args.mode == "prompt" and args.report is not None:
        return prompt.run(args, None)
    repo = Path(
        git(args.repo, "rev-parse", "--show-toplevel").decode().strip()
    ).resolve()
    state = (
        Path(git(repo, "rev-parse", "--absolute-git-dir").decode().strip()) / "impact"
    )
    if args.mode == "prompt":
        return prompt.run(args, state)
    if args.mode == "matrix":
        return export_matrix(args, state)
    if args.mode in ("check", "doctor", "history", "blame"):
        return check.run(args, repo, state)
    if args.mode in ("query", "mcp", "install-agent"):
        return query.run(args, repo, state)
    if args.mode in ("hook", "off", "config"):
        return pr_writer.run(args, repo, state)
    if args.mode in ("ui", "certify", "wiki"):
        data, path = query.read_report(state, args.report)
        if args.mode == "ui":
            board = path.with_name("board.html").resolve()
            if not board.is_file():
                raise ValueError("Board missing. Re-run the analysis.")
            open_board(board)
        elif args.mode == "wiki":
            from .wiki import export

            update(args.out, export(data).encode())
        else:
            from .render import certificate

            data["receipts"] = check.receipts(repo, state, data)
            print(certificate(data))
        return 0
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    result = analyze(args, repo, state)
    if args.mode == "watch" and not args.once:
        while True:
            time.sleep(args.interval)
            analyze(args, repo, state, True)
    return result


def main(argv=None):
    args = arguments(argv)
    try:
        code = run(args)
        if code:
            raise SystemExit(code)
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    except subprocess.CalledProcessError as e:
        detail = (e.stderr or b"").decode(errors="replace").strip()
        sys.exit(f"{e.cmd[0]} failed: {detail or e.returncode}")
    except (ValueError, OSError, sqlite3.Error) as e:
        sys.exit(f"impact: {e}")


if __name__ == "__main__":
    main()
