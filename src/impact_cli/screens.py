"""Find entry points that Expo Router and Next.js define by file location."""

from pathlib import PurePosixPath
import re

VERBS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")


def url(parts):
    # Route groups and parallel slots organize files without changing the URL.
    kept = [p for p in parts if not re.fullmatch(r"\(.*\)|@.*", p) and p != "index"]
    return "/" + "/".join(kept)


def app_root(path):
    parts = path.split("/")[:-1]
    return tuple(parts[: parts.index("app") + 1]) if "app" in parts else None


def locate(path, expo, next_roots):
    """Return an entry kind and label, or None for an ordinary file."""
    *parts, name = path.split("/")
    stem = re.sub(r"\.(web|native|ios|android)$", "", PurePosixPath(name).stem)
    root = app_root(path)
    if root in expo:
        inside = parts[len(root) :]
        if stem == "_layout":
            return "screen", "LAYOUT " + url(inside)
        if stem.startswith(("+", "_")):
            return None
        return "screen", "SCREEN " + url([*inside, stem])
    if root and stem in ("page", "layout"):
        label = "SCREEN " if stem == "page" else "LAYOUT "
        return "screen", label + url(parts[len(root) :])
    if root and stem == "route":
        return "http", url(parts[len(root) :])
    for base in next_roots:
        for pages in ((*base, "pages"), (*base, "src", "pages")):
            if tuple(parts[: len(pages)]) != pages:
                continue
            inside = parts[len(pages) :]
            if stem.startswith("_"):
                return ("screen", "LAYOUT /") if stem == "_app" else None
            if inside[:1] == ["api"]:
                return "http", "ANY " + url([*inside, stem])
            return "screen", "SCREEN " + url([*inside, stem])
    return None


def file_routes(index):
    paths = [
        p
        for p, u in index.units.items()
        if u.lang in ("javascript", "typescript") and not u.test
    ]
    names = {p: PurePosixPath(p).name for p in paths}
    expo = {app_root(p) for p in paths if names[p].startswith("_layout.")} - {None}
    next_roots = [
        tuple(p.split("/")[:-1]) for p in paths if names[p].startswith("next.config.")
    ]
    found = {}
    for path in sorted(paths):
        entry = locate(path, expo, next_roots)
        if not entry:
            continue
        kind, label = entry
        if label.startswith("/"):
            targets = [(v + " " + label, v) for v in VERBS]
        else:
            targets = [(label, index.units[path].default or "default")]
        for name, export in targets:
            keys = index.exported(path, export)
            if len(keys) == 1:
                line = index.symbols[keys[0]].line
                found.setdefault(keys[0], []).append((name, line, kind))
    return found
