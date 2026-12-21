"""Bounded, local-only call site excerpts from the exact indexed snapshots."""

from collections import defaultdict
import json

from .patches import MAX_PATCH_BYTES, MAX_FILE_BYTES
from .source import blobs


def excerpts(repo, trees, local, data, patches):
    remaining = MAX_PATCH_BYTES - len(json.dumps(patches, ensure_ascii=False).encode())
    result = {"after": {}, "before": {}}
    for side, tree in zip(("after", "before"), reversed(trees)):
        wanted = defaultdict(set)
        for sites in data[side]["references"].values():
            for site in sites:
                wanted[site["path"]].add(site["line"])
        for path, lines in data[side]["definitions"].items():
            for line, spans in lines.items():
                if any(key in data["changes"] for _, _, _, key in spans):
                    wanted[path].add(line)
        if remaining <= 0 or not wanted:
            continue
        paths = sorted(p for p in wanted if p in tree)
        sources = blobs(
            repo, [tree[p] for p in paths if not tree[p].startswith("local-")]
        )
        try:
            for path in paths:
                if remaining <= 0:
                    return result
                raw = (
                    local[path] if tree[path].startswith("local-") else next(sources)[1]
                )
                if len(raw) > MAX_FILE_BYTES or b"\0" in raw:
                    continue
                lines = raw.removesuffix(b"\n").split(b"\n")
                for line in sorted(wanted[path]):
                    if not 1 <= line <= len(lines):
                        continue
                    first = max(1, line - 2)
                    snippet = lines[first - 1 : line + 2]
                    cost = sum(len(row) + 1 for row in snippet)
                    if cost > min(remaining, 16000):
                        continue
                    remaining -= cost
                    result[side].setdefault(path, {})[line] = [
                        first,
                        [row.decode("utf8", "replace") for row in snippet],
                    ]
        finally:
            sources.close()
    return result
