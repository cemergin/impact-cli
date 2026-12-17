"""Render source changes locally, using the exact bytes given to the parsers."""

import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

MAX_FILE_BYTES = 2_000_000
MAX_PATCH_BYTES = 8_000_000


def parse_patch(lines):
    hunks = []
    added = removed = 0
    for line in lines:
        if line.startswith("@@ "):
            match = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@", line)
            if not match:
                raise ValueError("Invalid Git hunk header")
            hunks.append([int(match[1]), int(match[2]), []])
        elif hunks:
            rows = hunks[-1][2]
            if line.startswith("\\"):
                rows[-1] = rows[-1].removesuffix("\n")
            elif line.startswith(("+", "-", " ")):
                added += int(line.startswith("+"))
                removed += int(line.startswith("-"))
                rows.append(line)
    return {"added": added, "removed": removed, "hunks": hunks}


def between_hunks(raw, hunks, budget):
    """Include just the unchanged lines between consecutive Git hunks."""
    lines = raw.split(b"\n")
    gaps = []
    for (_, start, rows), (old, new, _) in zip(hunks, hunks[1:]):
        first = start + sum(not row.startswith("-") for row in rows)
        missing = lines[first - 1 : new - 1]
        size = sum(len(line) + 2 for line in missing)
        if size > budget:
            gaps.append(None)
            continue
        budget -= size
        gaps.append(
            [
                old - len(missing),
                first,
                [" " + line.decode() + "\n" for line in missing],
            ]
        )
    return gaps, budget


def patches(pairs):
    # A single no-index diff also covers untracked files. Synthetic numeric
    # names avoid filename quoting and keep project attributes out of the diff.
    result = {}
    files = []
    if not pairs:
        return result
    with TemporaryDirectory(prefix="impact-diff-") as directory:
        root = Path(directory)
        for side in ("old", "new"):
            (root / side).mkdir()
        for path, (old, new) in sorted(pairs.items()):
            if old is None or new is None:
                result[path] = {
                    "notice": "Source exceeds the 2 MB per-file preview limit."
                }
                continue
            if b"\0" in old or b"\0" in new:
                result[path] = {"notice": "Binary source has no text preview."}
                continue
            try:
                old.decode()
                new.decode()
            except UnicodeDecodeError:
                result[path] = {"notice": "This file is not UTF-8 text."}
                continue
            result[path] = parse_patch([])
            if old == new:
                continue
            name = str(len(files))
            files.append(path)
            (root / "old" / name).write_bytes(old)
            (root / "new" / name).write_bytes(new)
        if not files:
            return result
        command = [
            "git",
            "diff",
            "--no-index",
            "--no-color",
            "--no-ext-diff",
            "--no-textconv",
            "--no-prefix",
            "--text",
            "--diff-algorithm=myers",
            "--unified=3",
            "--",
            "old",
            "new",
        ]
        proc = subprocess.run(command, cwd=root, capture_output=True)
        if proc.returncode not in (0, 1):
            proc.check_returncode()
    from .highlight import highlight

    budget = MAX_PATCH_BYTES
    blocks = re.split(rb"(?m)^diff --git old/(\d+) new/\d+\n", proc.stdout)
    if len(blocks) != 1 + 2 * len(files):
        raise ValueError("Unexpected file count in Git source diff")
    for name, part in zip(blocks[1::2], blocks[2::2]):
        path = files[int(name)]
        if len(part) > budget:
            result[path] = {
                "notice": "This report reached the 8 MB code preview limit."
            }
        else:
            budget -= len(part)
            result[path] = parse_patch(
                line + "\n" for line in part.decode().split("\n") if line
            )
    # Reserve space for actual edits across all files before adding context.
    for path in files:
        patch = result[path]
        hunks = patch.get("hunks", [])
        visible = list(hunks)
        if len(hunks) > 1:
            gaps, budget = between_hunks(pairs[path][1], hunks, budget)
            patch["gaps"] = gaps
            visible.extend(gap for gap in gaps if gap is not None)
        if colors := highlight(path, pairs[path], visible):
            patch["colors"] = colors
    return result
