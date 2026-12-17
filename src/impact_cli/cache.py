"""Validate the last report in place. Only hashes live in the user's cache."""

import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

# comment.md can change on publication. Reconstruct that small preview from
# verified data instead of treating remote image URLs as an analysis input.
OUTPUTS = (
    "impact.json",
    "board.html",
    "before.mmd",
    "after.mmd",
    "before.png",
    "after.png",
)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def manifest_path(out):
    default = Path.home() / ("Library/Caches" if sys.platform == "darwin" else ".cache")
    root = Path(os.environ.get("XDG_CACHE_HOME") or default)
    if not root.is_absolute():
        root = default
    return root / "impact-cli" / (digest(os.fsencode(out)) + ".json")


def fingerprint(repo, base, tip, depth, scope, updates):
    package = Path(__file__).parent
    # Hash local edits as well as release versions for editable installs.
    sources = {
        str(p.relative_to(package)): digest(p.read_bytes())
        for p in [
            *package.rglob("*.py"),
            *package.glob("*.js"),
            *package.glob("*.css"),
            package / "board.html",
        ]
    }
    versions = {
        name: version(name)
        for name in (
            "impact-cli",
            "tree-sitter",
            "tree-sitter-javascript",
            "tree-sitter-typescript",
            "tree-sitter-kotlin",
            "resvg-py",
        )
    }
    inputs = [
        str(repo),
        base,
        tip,
        depth,
        scope,
        updates,
        sys.version,
        sys.platform,
        versions,
        sources,
    ]
    return digest(json.dumps(inputs, sort_keys=True).encode())


def load(manifest, key, out):
    try:
        record = json.loads(manifest.read_bytes())
        if not isinstance(record, dict) or record.get("key") != key:
            return None
        files = {}
        for name in OUTPUTS:
            path = out / name
            if path.is_symlink() or not path.is_file():
                return None
            raw = path.read_bytes()
            if digest(raw) != record[name]:
                return None
            files[name] = raw
        return files
    except (OSError, ValueError, KeyError, RecursionError):
        return None


def replace(path, raw):
    # A failed write must never leave a half-written report or manifest.
    tmp = NamedTemporaryFile(dir=path.parent, delete=False)
    temp = Path(tmp.name)
    try:
        with tmp:
            tmp.write(raw)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def save(manifest, key, out, files):
    out.mkdir(exist_ok=True, parents=True)
    record = {"key": key}
    for name in OUTPUTS:
        replace(out / name, files[name])
        record[name] = digest(files[name])
    try:
        manifest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        replace(manifest, json.dumps(record, sort_keys=True).encode())
    except OSError as exc:
        print(f"Cache unavailable ({exc}). Report saved.", file=sys.stderr)
