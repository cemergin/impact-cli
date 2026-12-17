"""Read Git snapshots without changing the checked-out branch or running project builds."""

import hashlib
import json
import subprocess
from pathlib import PurePosixPath
from fnmatch import fnmatchcase
from .config import settings, config_path
from .patches import MAX_FILE_BYTES, patches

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
    # Capture the delta once. A cache hit never needs a full Git tree listing.
    index = {}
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
            index[path] = None
        elif (
            supported(path)
            or config_path(path)
            or src.name
            in {
                "package.json",
                "gradlew",
                "pyproject.toml",
                "build.gradle",
                "build.gradle.kts",
                "pytest.ini",
                "setup.cfg",
            }
        ):
            content[path] = src.read_bytes()
            index[path] = "local-" + hashlib.sha256(content[path]).hexdigest()
        else:
            # Track non-source edits for the review checklist without retaining their contents.
            with src.open("rb") as stream:
                index[path] = (
                    "unparsed-" + hashlib.file_digest(stream, "sha256").hexdigest()
                )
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


def snapshots(repo, base, tip, parse, updates, local, store=None):
    before = tracked(repo, base)
    after = before.copy() if tip == base else tracked(repo, tip)
    for path, oid in updates.items():
        if oid is None:
            after.pop(path, None)
        else:
            after[path] = oid
    changed = sorted(
        p for p in before.keys() | after.keys() if before.get(p) != after.get(p)
    )
    old, new = {}, {}

    def config(index):
        paths = {
            p: v
            for p, v in index.items()
            if config_path(p) and not IGNORE.intersection(PurePosixPath(p).parts[:-1])
        }
        bodies = dict(
            blobs(
                repo, sorted({v for v in paths.values() if not v.startswith("local-")})
            )
        )
        return settings(
            {
                p: local[p] if p in local and v.startswith("local-") else bodies[v]
                for p, v in paths.items()
            }
        )

    configs = (config(before), config(after))
    pairs = {}
    changed_set = set(changed)
    fmt = "sha256" if len(tip) == 64 else "sha1"

    def blob_id(raw):
        return hashlib.new(
            fmt, b"blob " + str(len(raw)).encode() + b"\0" + raw
        ).hexdigest()

    hashes = {
        p: (blob_id(local[p]) if p in local else after.get(p))
        for p in changed
        if not after.get(p, "").startswith("unparsed-")
    }
    requests = {}
    queues = [c.get("queue", {}) for c in configs]
    tags = [
        hashlib.sha256(json.dumps(q, sort_keys=True).encode()).hexdigest() if q else ""
        for q in queues
    ]

    def read_unit(path, raw, i):
        return (
            parse(path, raw, queues[i])
            if queues[i] and path.endswith((".kt", ".kts"))
            else parse(path, raw)
        )

    for i, (side, index) in enumerate([(old, before), (new, after)]):
        ignore = configs[i].get("ignore", [])
        for path, oid in sorted(index.items()):
            if not supported(path) or any(fnmatchcase(path, pat) for pat in ignore):
                continue
            if path in changed_set:
                pairs.setdefault(path, [b"", b""])
            tag = tags[i] if path.endswith((".kt", ".kts")) else ""
            if oid.startswith("local-"):
                raw = local[path]
                pairs[path][i] = raw if len(raw) <= MAX_FILE_BYTES else None
                cached = store.get(path, hashes[path], tag) if store else None
                side[path] = cached or read_unit(path, raw, i)
                if store and not cached:
                    store.put(path, hashes[path], side[path], tag)
            else:
                requests.setdefault(oid, {}).setdefault((path, tag), []).append(
                    (i, side)
                )
    missing = {}
    for oid, paths in requests.items():
        for (path, tag), sides in paths.items():
            cached = store.get(path, oid, tag) if store else None
            if cached:
                for i, side in sides:
                    side[path] = cached
            if not cached or path in pairs:
                missing.setdefault(oid, {})[path, tag] = sides
    for oid, raw in blobs(repo, sorted(missing)):
        for (path, tag), sides in missing[oid].items():
            parsed = sides[0][1].get(path)
            if parsed is None:
                parsed = read_unit(path, raw, sides[0][0])
                if store:
                    store.put(path, oid, parsed, tag)
            for i, side in sides:
                if path in pairs:
                    pairs[path][i] = raw if len(raw) <= MAX_FILE_BYTES else None
                side[path] = parsed
    return (
        old,
        new,
        changed,
        patches(pairs),
        configs,
        hashes,
        (before, after),
    )
