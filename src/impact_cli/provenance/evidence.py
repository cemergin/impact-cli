"""Match signed check receipts to the changes in one report."""

from collections import defaultdict
import hashlib
import re

from .redact import sanitize


def hunk_summary(patches):
    result = {}
    for path, patch in sorted(patches.items()):
        hunks = []
        for old, start, rows in patch.get("hunks", []):
            changed = [r[1:] for r in rows if r.startswith(("+", "-"))]
            hunks.append(
                dict(
                    line=start,
                    last=start + max(0, sum(not r.startswith("-") for r in rows) - 1),
                    old_line=old,
                    old_last=old + max(0, sum(not r.startswith("+") for r in rows) - 1),
                    conditional=any(
                        re.search(
                            r"\b(if|else|elif|when|switch|case|unless|except|catch)\b|\?|&&|\|\|",
                            row,
                        )
                        for row in changed
                    ),
                    digest=hashlib.sha256("".join(rows).encode()).hexdigest(),
                )
            )
        if hunks:
            result[path] = hunks
    return result


def build(data):
    """Only a current passing receipt verifies the changes it covers."""
    targets = defaultdict(set)
    for key in data["changes"]:
        node = data["after"]["nodes"].get(key) or data["before"]["nodes"].get(key)
        if node:
            targets[node["path"]].add(key)
    for path in data.get("changed_files", []):
        if not targets[path]:
            targets[path].add(path)
    latest = {
        r["command"]: r
        for r in sorted(data.get("receipts", []), key=lambda r: r.get("timestamp", 0))
    }
    runs, stale, verified, failed = [], {}, set(), set()
    for r in latest.values():
        scope = set(r.get("covers", r["blobs"])) & targets.keys()
        if not scope:
            continue
        covered = set().union(*(targets[path] for path in scope))
        if r["stale"]:
            stale[r["id"]] = sorted(covered)
        elif r["status"] == "passed":
            verified |= covered
        elif r["status"] == "failed":
            failed |= covered
        runs.append({k: r[k] for k in ("id", "status", "command", "stale")})
    return sanitize(
        dict(
            runs=runs,
            stale=stale,
            unverified=sorted(set().union(*targets.values()) - (verified - failed)),
        )
    )
