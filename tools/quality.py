"""Measure Impact itself in disposable checkouts. Run only on trusted revisions."""

import argparse
import ast
from collections import defaultdict
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import tokenize

from ast_grep_py import SgRoot

# Each side uses the same rules, tokenizer, interpreter and test command.
RULES = (
    "if $COND:\n    return True\nelse:\n    return False",
    "if $COND:\n    return False\nelse:\n    return True",
    "return True if $COND else False",
    "return False if $COND else True",
    "list([$ELEMENT for $ITEM in $ITEMS])",
)
SUITE = ["-m", "unittest", "discover", "-s", "tests", "-f"]
SOURCE = "src/impact_cli"


def git(*args):
    return subprocess.check_output(["git", *args])


def checkout(root, sha):
    # Extract tracked files only. Git hooks and local checkout state stay out.
    archive = git("archive", "--format=tar", sha)
    with tarfile.open(fileobj=BytesIO(archive)) as tar:
        tar.extractall(root, filter="data")
    # A child process without PYTHONPATH would import the installed package.
    (root / "impact_cli").symlink_to(Path("src") / "impact_cli")


def run(root, args, timeout=180):
    env = dict(
        os.environ,
        PYTHONPATH=str(root / "src"),
        PYTHONDONTWRITEBYTECODE="1",
        XDG_CACHE_HOME=str(root / ".cache"),
        COVERAGE_FILE=str(root / ".coverage"),
    )
    return subprocess.run(
        [sys.executable, *args],
        cwd=root,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=timeout,
        text=True,
        errors="replace",
    )


def coverage(root):
    for args in (
        ["-m", "coverage", "run", "--branch", "--source", SOURCE, *SUITE],
        ["-m", "coverage", "json", "-o", "coverage.json"],
    ):
        result = run(root, args)
        if result.returncode:
            raise RuntimeError(
                "Clean suite or coverage failed. No mutation conclusions.\n"
                + result.stdout[-1600:]
            )
    report = json.loads((root / "coverage.json").read_bytes())
    if not report["meta"]["branch_coverage"]:
        raise ValueError("Branch coverage required")
    return report["files"]


def tokens(raw):
    skip = {
        tokenize.COMMENT,
        tokenize.NL,
        tokenize.NEWLINE,
        tokenize.INDENT,
        tokenize.DEDENT,
        tokenize.ENCODING,
        tokenize.ENDMARKER,
    }
    return [t for t in tokenize.tokenize(BytesIO(raw).readline) if t.type not in skip]


def verbosity(sources):
    # Exact, repeated 50-token windows spanning at least five source lines.
    locations = set()
    flags = set()
    windows = defaultdict(list)
    for path, raw in sources.items():
        stream = tokens(raw)
        for token in stream:
            locations.update((path, i) for i in range(token.start[0], token.end[0] + 1))
        tree = SgRoot(raw.decode(), "python").root()
        for rule in RULES:
            for match in tree.find_all(pattern=rule):
                span = match.range()
                flags.update(
                    (path, i) for i in range(span.start.line + 1, span.end.line + 2)
                )
        for i in range(len(stream) - 49):
            first, last = stream[i].start[0], stream[i + 49].end[0]
            if last - first >= 4:
                windows[tuple(t.string for t in stream[i : i + 50])].append(
                    (path, first, last)
                )
    for copies in windows.values():
        if len(copies) > 1:
            for path, start, end in copies:
                flags.update((path, i) for i in range(start, end + 1))
    return len(flags & locations) / len(locations) if locations else None


def functions(tree):
    def walk(node, prefix):
        if isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
        ):
            name = (
                node.name
                if not isinstance(node, ast.Lambda)
                else f"lambda@{node.lineno}"
            )
            prefix = prefix + "." + name if prefix else name
            if not isinstance(node, ast.ClassDef):
                yield prefix, node
        for child in ast.iter_child_nodes(node):
            yield from walk(child, prefix)

    return list(walk(tree, ""))


def scores(path, raw, report):
    defs = functions(ast.parse(raw))
    owner = {}
    for name, node in defs:
        for line in range(node.lineno, node.end_lineno + 1):
            owner[line] = node
    executable = set(report["executed_lines"])
    arcs = set(map(tuple, report["executed_branches"]))
    all_arcs = arcs | set(map(tuple, report["missing_branches"]))
    if len(all_arcs) != report["summary"]["num_branches"]:
        raise ValueError(f"Incomplete branch arcs in {path}")
    code = {line for t in tokens(raw) for line in range(t.start[0], t.end[0] + 1)}
    decisions = defaultdict(set)
    taken = defaultdict(set)
    for line, dest in all_arcs:
        decisions[line].add(dest)
        if (line, dest) in arcs:
            taken[line].add(dest)
    for name, node in defs:
        lines = {i for i in range(node.lineno, node.end_lineno + 1) if owner[i] is node}
        origins = lines & decisions.keys()
        cc = 1 + sum(len(decisions[i]) - 1 for i in origins)
        body = node.body if isinstance(node, ast.Lambda) else node.body[0]
        ran = any(taken[i] for i in origins) or any(
            i >= body.lineno and i != node.lineno for i in lines & executable
        )
        ambiguous = body.lineno == node.lineno and node.lineno in executable and not ran
        covered = int(ran) + sum(max(0, len(taken[i]) - 1) for i in origins)
        crap = None if ambiguous else round(cc + cc**2 * (1 - covered / cc) ** 3, 3)
        yield dict(
            path=path,
            function=name,
            line=node.lineno,
            cc=cc,
            covered_cc=None if ambiguous else covered,
            crap=crap,
            sloc=max(1, len(lines & code)),
            signature=ast.dump(node),
        )


def erosion(rows):
    masses = [(r["cc"], r["cc"] * math.sqrt(r["sloc"])) for r in rows]
    total = sum(m for _, m in masses)
    return sum(m for cc, m in masses if cc > 10) / total if total else None


def measure(root, paths):
    sources = {p: (root / p).read_bytes() for p in paths if (root / p).is_file()}
    report = coverage(root) if sources else {}
    rows = [
        row for path, raw in sources.items() for row in scores(path, raw, report[path])
    ]
    return dict(verbosity=verbosity(sources), erosion=erosion(rows)), rows


def ranking(before, after):
    old = {(r["path"], r["function"]): r for r in before}
    changed = []
    for row in after:
        prior = old.get((row["path"], row["function"]), {})
        if prior.get("signature") == row["signature"]:
            continue
        changed.append({**row, "before": prior.get("crap")})
    return sorted(
        changed, key=lambda r: (-(r["crap"] or r["cc"]), r["path"], r["line"])
    )


def mutants(raw, line):
    # Invert one predicate per run. AST byte offsets preserve Unicode and formatting.
    tree = ast.parse(raw)
    owner = next(n for _, n in functions(tree) if n.lineno == line)
    offsets = [0]
    for part in raw.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(part))
    stack = [owner]
    while stack:
        node = stack.pop()
        if node is not owner and isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
        ):
            continue
        if isinstance(node, (ast.If, ast.IfExp)):
            t = node.test
            a = offsets[t.lineno - 1] + t.col_offset
            b = offsets[t.end_lineno - 1] + t.end_col_offset
            yield t.lineno, raw[:a] + b"(not (" + raw[a:b] + b"))" + raw[b:]
        stack.extend(reversed(list(ast.iter_child_nodes(node))))


def mutate(root, ranked, budget):
    if not budget or not ranked:
        return []
    if run(root, SUITE).returncode:
        raise RuntimeError("Unmutated suite failed")
    trials = []
    for row in ranked:
        if len(trials) >= budget:
            break
        path = root / row["path"]
        raw = path.read_bytes()
        limit = 3 if not trials else 1
        for line, variant in mutants(raw, row["line"]):
            try:
                compile(variant, str(path), "exec")
                path.write_bytes(variant)
                result = run(root, SUITE, timeout=90)
                failure = re.search(r"^(?:FAIL|ERROR): (.+)$", result.stdout, re.M)
                outcome = (
                    "survived"
                    if result.returncode == 0
                    else "killed"
                    if failure
                    else "error"
                )
                test = failure[1] if failure else ""
            except subprocess.TimeoutExpired:
                outcome, test = "timeout", ""
            except SyntaxError:
                continue
            finally:
                path.write_bytes(raw)
            trials.append(
                dict(
                    path=row["path"],
                    function=row["function"],
                    line=line,
                    outcome=outcome,
                    test=test,
                )
            )
            limit -= 1
            if len(trials) >= budget or not limit:
                break
    return trials


def compare(base, head, budget, root):
    a, b = root / "base", root / "head"
    checkout(a, base)
    checkout(b, head)
    paths = sorted(
        p.decode()
        for p in git(
            "diff", "--no-renames", "--name-only", "-z", base, head, "--", SOURCE
        ).split(b"\0")
        if p.endswith(b".py")
    )
    size = (
        git("diff", "--no-renames", "--numstat", base, head, "--", SOURCE)
        .decode()
        .splitlines()
    )
    lines = [r.split("\t")[:2] for r in size if not r.startswith("-")]
    added = sum(int(r[0]) for r in lines)
    deleted = sum(int(r[1]) for r in lines)
    before, old = measure(a, paths)
    after, new = measure(b, paths)
    ranked = ranking(old, new)
    mutations = mutate(b, ranked, budget)
    for row in ranked:
        row.pop("signature")
    return dict(
        base=base,
        head=head,
        added=added,
        deleted=deleted,
        before=before,
        after=after,
        python_files=len(paths),
        ranking=ranked[:5],
        mutations=mutations,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--mutants", type=int, default=5, choices=range(0, 21))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    head = (
        git("rev-parse", "--verify", "--end-of-options", args.head + "^{commit}")
        .decode()
        .strip()
    )
    base = git("merge-base", "--", args.base, head).decode().strip()
    with tempfile.TemporaryDirectory(prefix="impact-quality-") as temp:
        data = compare(base, head, args.mutants, Path(temp).resolve())
    if not args.out:
        args.out = (
            Path(git("rev-parse", "--absolute-git-dir").decode().strip())
            / "impact"
            / "quality"
            / f"{base}-{head}.json"
        )
    args.out.parent.mkdir(exist_ok=True, parents=True)
    args.out.write_text(
        json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n"
    )
    from impact_cli.quality import load, markdown

    print(markdown(load(args.out.read_bytes(), base, head)))


if __name__ == "__main__":
    main()
