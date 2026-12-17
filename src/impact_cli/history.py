"""Bounded, commit-only behavioral signals and on-demand line history."""

from collections import Counter, defaultdict
import math
import re

from .source import blobs, git, rev, supported
from .syntax import parse


def _log(repo, tip, limit):
    """Parse raw -z records without treating pathnames as separators or options."""
    raw = git(
        repo,
        "log",
        "--format=%x00%H",
        "--raw",
        "--no-renames",
        "--no-abbrev",
        "--no-merges",
        "-z",
        f"--max-count={limit}",
        tip,
        "--",
    )
    items = iter(raw.split(b"\0"))
    commit = None
    for token in items:
        if not token:
            continue
        if token.lstrip(b"\n").startswith(b":"):
            old, new = token.split()[2:4]
            path = next(items).decode(errors="replace")
            commit[path] = (old.decode(), new.decode())
        else:
            if commit is not None:
                yield commit
            commit = {}
    if commit is not None:
        yield commit


def _churn(repo, changes, keys):
    """Compare historical definitions, bounded separately from the commit scan."""
    by_path = defaultdict(list)
    for key in keys:
        by_path[key.rsplit("#", 1)[0]].append(key)
    requests = defaultdict(set)
    selected = []
    truncated = False
    for path, pair in changes:
        if path not in by_path or not supported(path):
            continue
        if len(selected) >= 100:
            truncated = True
            break
        selected.append((path, pair))
        for sha in pair:
            if sha.strip("0"):
                requests[sha].add(path)
    definitions = {}
    for sha, raw in blobs(repo, sorted(requests)):
        if len(raw) > 512_000:
            truncated = True
            continue
        for path in sorted(requests[sha]):
            unit = parse(path, raw)
            if unit.bad:
                truncated = True
                continue
            definitions[path, sha] = {s.key: s.digest for s in unit.functions}
    counts = Counter()
    for path, pair in selected:
        old, new = [
            definitions.get((path, sha)) if sha.strip("0") else {} for sha in pair
        ]
        if old is not None and new is not None:
            for key in by_path[path]:
                if old.get(key) != new.get(key):
                    counts[key] += 1
    return dict(sorted(counts.items())), truncated


def signals(repo, data, limit=200):
    shallow = git(repo, "rev-parse", "--is-shallow-repository").strip() == b"true"
    result = dict(
        commits=0,
        shallow=shallow,
        churn={},
        hotspots=[],
        missing_cochanges=[],
        symbols={},
    )
    changed = set(data["changed_files"])
    if shallow or limit <= 0 or not changed:
        return result
    tip = data.get("tip") or data.get("head")
    tip = rev(repo, "HEAD" if not tip or tip == "working tree" else tip)
    counts, together = Counter(), Counter()
    revisions = []
    for commit in _log(repo, tip, limit):
        result["commits"] += 1
        counts.update(commit.keys())
        affected = changed.intersection(commit)
        for path in sorted(affected):
            revisions.append((path, commit[path]))
        # Repository imports otherwise create an unbounded cartesian product.
        if len(commit) <= 500:
            peers = commit.keys() - changed
            together.update((path, peer) for path in affected for peer in peers)
    result["churn"] = {p: counts[p] for p in sorted(changed)}
    if counts:
        threshold = max(
            3, sorted(counts.values(), reverse=True)[math.ceil(len(counts) / 10) - 1]
        )
        result["hotspots"] = [
            dict(path=p, commits=n)
            for p, n in sorted(result["churn"].items(), key=lambda x: (-x[1], x[0]))
            if n >= threshold
        ]
    result["missing_cochanges"] = [
        dict(path=p, peer=q, count=n, ratio=round(n / counts[p], 3))
        for (p, q), n in sorted(together.items(), key=lambda x: (-x[1], x[0]))
        if n >= 3 and n * 5 >= 3 * counts[p]
    ]
    result["symbols"], result["symbols_truncated"] = _churn(
        repo, revisions, data.get("changes", {})
    )
    return result


def entity(repo, data, query, mode, limit):
    """Resolve one report symbol against its committed revision before tracing lines."""
    before = data["before"]["nodes"]
    after = data["after"]["nodes"]
    nodes = {**before, **after}
    matches = (
        [query]
        if query in nodes
        else [
            k
            for k, n in nodes.items()
            if query in (n["label"], n["label"].rsplit(".", 1)[-1])
        ]
    )
    if len(matches) != 1:
        raise ValueError(
            "Expected one symbol from the report. Use its full path#label key."
        )
    key = matches[0]
    path = nodes[key]["path"]
    ref = data.get("tip", data["head"]) if key in after else data["base"]
    sha = rev(repo, "HEAD" if ref == "working tree" else ref)
    raw = git(repo, "cat-file", "blob", f"{sha}:{path}")
    fn = next((f for f in parse(path, raw).functions if f.key == key), None)
    if fn is None:
        raise ValueError(
            "This symbol has no committed line range at the selected revision."
        )
    span = f"{fn.line},{fn.last}"
    if mode == "history":
        raw = git(
            repo,
            "log",
            "-L",
            f"{span}:{path}",
            "--no-patch",
            f"--max-count={limit}",
            "--format=%H%x09%aI%x09%s",
            sha,
        )
        results = [
            dict(zip(("sha", "date", "subject"), line.split("\t", 2)))
            for line in raw.decode(errors="replace").splitlines()
            if line
        ]
    else:
        raw = git(repo, "blame", "--line-porcelain", "-L", span, sha, "--", path)
        results = []
        for line in raw.decode(errors="replace").splitlines():
            if m := re.fullmatch(
                r"([0-9a-f]{40,64}) [0-9]+ ([0-9]+)(?: [0-9]+)?", line
            ):
                results.append(dict(sha=m[1], line=int(m[2])))
            elif line.startswith("author "):
                results[-1]["author"] = line[7:]
            elif line.startswith("summary "):
                results[-1]["subject"] = line[8:]
    return dict(symbol=key, revision=sha, results=results)
