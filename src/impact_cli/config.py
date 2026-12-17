"""Pure, snapshot-local project settings. Never import a target configuration."""

from fnmatch import fnmatchcase
import json
import posixpath
import re
import tomllib


def config_path(path):
    return path == ".impact.toml" or posixpath.basename(path) in (
        "tsconfig.json",
        "jsconfig.json",
    )


def settings(files):
    cfg = tomllib.loads(files.get(".impact.toml", b"").decode())
    for name in ("modules", "domains", "presets", "queue"):
        if not isinstance(cfg.get(name, {}), dict):
            raise ValueError(f"Expected a [{name}] table")
    for name in ("ignore", "source_roots", "rules"):
        if not isinstance(cfg.get(name, []), list):
            raise ValueError(f"Expected an array for {name}")

    def strings(values):
        return isinstance(values, list) and all(
            isinstance(v, str) and v for v in values
        )

    for name in ("ignore", "source_roots"):
        if not strings(cfg.get(name, [])):
            raise ValueError(f"{name} must be a list of path patterns")
    for name in ("modules", "domains"):
        if not all(
            isinstance(val, str) or strings(val) for val in cfg.get(name, {}).values()
        ):
            raise ValueError(f"Expected path patterns in [{name}]")
    if not all(isinstance(v, bool) for v in cfg.get("presets", {}).values()):
        raise ValueError("Expected true or false in [presets]")
    for key, val in cfg.get("queue", {}).items():
        vals = val if key == "send_methods" else [val]
        if (
            key
            not in ("base", "constant", "listener", "send_methods", "message_suffix")
            or not strings(vals)
            or not all(v.isidentifier() for v in vals)
        ):
            raise ValueError(f"Invalid queue preset {key}")
    for rule in cfg.get("rules", []):
        if (
            not isinstance(rule, dict)
            or not isinstance(rule.get("from"), str)
            or not strings(rule.get("forbid"))
        ):
            raise ValueError("Each [[rules]] block requires from and forbid")
    projects = {}
    for path, raw in sorted(files.items()):
        if path == ".impact.toml":
            continue
        try:
            text = raw.decode("utf-8-sig")
            text = re.sub(
                r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/',
                lambda m: m[0] if m[0].startswith('"') else "",
                text,
                flags=re.S,
            )
            options = json.loads(re.sub(r",\s*([}\]])", r"\1", text)).get(
                "compilerOptions", {}
            )
            if isinstance(options, dict):
                projects[posixpath.dirname(path)] = options
        except (ValueError, AttributeError):
            continue
    cfg["_projects"] = projects
    return cfg


def label(cfg, kind, path, default):
    for name, values in cfg.get(kind, {}).items():
        for pat in [values] if isinstance(values, str) else values:
            if fnmatchcase(path, pat):
                return name
    return default(path)


def stems(projects, path, src):
    folder = posixpath.dirname(path)
    if src.startswith("."):
        yield posixpath.normpath(posixpath.join(folder, src))
        return
    while folder and folder not in projects:
        folder = posixpath.dirname(folder)
    options = projects.get(folder, {})
    base = options.get("baseUrl", "")
    if not isinstance(base, str):
        return
    base = posixpath.join(folder, base)
    paths = options.get("paths", {})
    if isinstance(paths, dict):
        for pattern in sorted(
            paths, key=lambda p: (p != src, -len(p.partition("*")[0]), p)
        ):
            left, star, right = pattern.partition("*")
            if not star and src != pattern:
                continue
            if not src.startswith(left) or not src.endswith(right):
                continue
            sub = src[len(left) : len(src) - len(right)]
            if not isinstance(paths[pattern], list):
                continue
            for target in paths[pattern]:
                if isinstance(target, str):
                    yield posixpath.normpath(
                        posixpath.join(base, target.replace("*", sub))
                    )
            break
    if "baseUrl" in options:
        yield posixpath.normpath(posixpath.join(base, src))
