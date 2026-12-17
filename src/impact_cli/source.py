"""Read Git snapshots without changing the checked-out branch or running project builds."""

import hashlib
import subprocess
from pathlib import PurePosixPath

LANG = {
    ".py": "python",
    ".kt": "kotlin",
    ".kts": "kotlin",
    **{"." + x: "javascript" for x in ("js", "mjs", "cjs", "jsx")},
    **{"." + x: "typescript" for x in ("ts", "tsx", "cts", "mts")},
}
IGNORE = {
    ".impact",
    "node_modules",
    "dist",
    "vendor",
    ".venv",
    "venv",
    ".next",
    "__pycache__",
    "coverage",
    ".gradle",
    "build",
    "target",
}


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], stderr=subprocess.PIPE)


def rev(repo, ref):
    return (
        git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}")
        .decode()
        .strip()
    )


def tracked(repo, sha):
    result = {}
    for item in git(repo, "ls-tree", "-rz", sha).split(b"\0"):
        if not item:
            continue
        meta, path = item.split(b"\t", 1)
        mode, _, oid = meta.split()
        if mode.startswith(b"100"):
            result[path.decode()] = oid.decode()
    return result


def working(repo, head, out):
    index = tracked(repo, head)
    modified = git(
        repo, "diff", "--no-ext-diff", "--no-renames", "--name-only", "-z", head, "--"
    )
    untracked = git(repo, "ls-files", "--others", "--exclude-standard", "-z")
    content = {}
    for raw in set((modified + untracked).split(b"\0")) - {b""}:
        path = raw.decode()
        src = repo / path
        if ".impact" in PurePosixPath(path).parts or (
            out
            and src.parent == out
            and src.name
            in {
                "before.png",
                "after.png",
                "before.mmd",
                "after.mmd",
                "comment.md",
                "board.html",
                "impact.json",
            }
        ):
            continue
        if (
            not src.is_file()
            or src.is_symlink()
            or not src.resolve().is_relative_to(repo)
        ):
            index.pop(path, None)
        elif supported(path):
            content[path] = src.read_bytes()
            index[path] = "local-" + hashlib.sha256(content[path]).hexdigest()
        else:
            index[path] = "local"
    return index, content


def supported(path):
    p = PurePosixPath(path)
    return (
        p.suffix in LANG
        and not IGNORE.intersection(p.parts[:-1])
        and not path.endswith((".min.js", ".d.ts"))
    )


def blobs(repo, oids):
    if not oids:
        return
    with subprocess.Popen(
        ["git", "-C", repo, "cat-file", "--batch"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as proc:
        for oid in oids:
            proc.stdin.write(oid.encode() + b"\n")
            proc.stdin.flush()
            header = proc.stdout.readline().split()
            if len(header) != 3 or header[1] != b"blob":
                raise ValueError("Missing Git blob " + oid)
            data = proc.stdout.read(int(header[2]))
            if proc.stdout.read(1) != b"\n":
                raise ValueError("Incomplete Git blob")
            yield oid, data
        proc.stdin.close()


def snapshots(repo, base, head, parse, out=None):
    before = tracked(repo, base)
    after, local = (
        (tracked(repo, head), {}) if head else working(repo, rev(repo, "HEAD"), out)
    )
    changed = sorted(
        p for p in before.keys() | after.keys() if before.get(p) != after.get(p)
    )
    old, new = {}, {}
    requests = {}
    for side, index in [(old, before), (new, after)]:
        for path, oid in sorted(index.items()):
            if not supported(path):
                continue
            if oid.startswith("local-"):
                side[path] = parse(path, local[path])
            else:
                requests.setdefault(oid, {}).setdefault(path, []).append(side)
    for oid, data in blobs(repo, sorted(requests)):
        for path, sides in requests[oid].items():
            parsed = parse(path, data)
            for side in sides:
                side[path] = parsed
    return old, new, changed
