"""A conservative source index. Never join a call to a repository-wide name match."""

import builtins
import posixpath
import sys
from .config import stems, label
from .outline import file_notes
from .kotlin import KotlinTypes
from .overrides import POSSIBLE, link_overrides
from .screens import file_routes
from .type_graph import Types
from collections import defaultdict, deque, Counter
from pathlib import PurePosixPath


def module(path):
    parts = path.split("/")
    if "src" in parts:
        parent = parts[: parts.index("src")]
        return ":" + ":".join(parent[1:] if parent[:1] == ["modules"] else parent)
    return parts[0] if len(parts) > 1 else "."


def domain(path):
    parts = path.split("/")
    if "domains" in parts:
        i = parts.index("domains") + 1
        return "/".join(parts[i:-1][:2]) or "root"
    return PurePosixPath(path).parent.name or "root"


class Index:
    def __init__(self, units, config=None):
        self.config = config or {}
        self.modules_by_path = {
            p: label(self.config, "modules", p, module) for p in units
        }
        self.units = units
        self.symbols = {}
        self.files = defaultdict(list)
        self.packages = defaultdict(list)
        self.modules = defaultdict(list)
        self.python_modules = defaultdict(list)
        self.queues = defaultdict(list)
        self.listeners = defaultdict(list)
        for path, u in sorted(units.items()):
            if u.lang == "python":
                self.python_modules[u.package].append(path)
                for prefix in ["lib", *self.config.get("source_roots", [])]:
                    if path.startswith(prefix.strip("/") + "/") and prefix != "src":
                        self.python_modules[
                            path[len(prefix.strip("/")) + 1 :]
                            .removesuffix(".py")
                            .removesuffix("/__init__")
                            .replace("/", ".")
                        ].append(path)
                if path.startswith("src/"):
                    self.python_modules["src." + u.package].append(path)
            elif u.lang in ("typescript", "javascript"):
                self.modules[posixpath.splitext(path)[0]].append(path)
            for cls, q in sorted(u.queues.items()):
                self.queues[cls].append(q)
            for f in u.functions:
                self.symbols[f.key] = f
                self.files[path, f.owner, f.name].append(f.key)
                if u.lang == "kotlin":
                    self.packages[
                        ".".join(filter(None, [u.package, f.owner, f.name]))
                    ].append(f.key)
        for key, fn in self.symbols.items():
            if fn.listener and len(self.queues[fn.listener]) == 1:
                msg, q = self.queues[fn.listener][0]
                self.listeners[msg].append((key, q))
        self.types = Types(self)
        self.kotlin = KotlinTypes(self)
        located = file_routes(self)
        self.routes = {
            key: fn.routes + located.get(key, []) for key, fn in self.symbols.items()
        }

    def imported(self, u, src):
        if u.lang == "python":
            if src.startswith("."):
                parts = u.package.split(".")
                depth = (
                    len(src)
                    - len(src.lstrip("."))
                    - int(u.path.endswith("__init__.py"))
                )
                src = ".".join(
                    filter(None, parts[: len(parts) - depth] + [src.lstrip(".")])
                )
            return self.python_modules.get(src, [])
        for stem in stems(self.config.get("_projects", {}), u.path, src):
            if stem in self.units and self.units[stem].lang in (
                "typescript",
                "javascript",
            ):
                return [stem]
            if stem.endswith((".js", ".mjs", ".jsx", ".cjs")):
                stem = posixpath.splitext(stem)[0]
            paths = self.modules.get(stem, []) or self.modules.get(stem + "/index", [])
            if paths:
                return paths
        return []

    def exported(self, path, name, owner="", seen=frozenset()):
        if (path, name, owner) in seen or len(seen) >= 24:
            return []
        unit = self.units[path]
        direct = self.files.get((path, owner, name))
        if direct:
            return direct
        seen = seen | {(path, name, owner)}
        if owner:
            links = (
                [unit.exports[owner]]
                if owner in unit.exports
                else [(src, owner) for src in unit.stars]
            )
            return sorted(
                {
                    k
                    for src, remote in links
                    for p in self.imported(unit, src)
                    for k in self.exported(
                        p,
                        name,
                        (self.units[p].default or remote)
                        if remote == "default"
                        else remote,
                        seen,
                    )
                }
            )
        links = (
            [unit.exports[name]]
            if name in unit.exports
            else [(s, name) for s in unit.stars if name != "default"]
        )
        return sorted(
            {
                k
                for src, remote in links
                for p in self.imported(unit, src)
                for k in self.exported(
                    p,
                    self.units[p].default
                    if remote == "default" and self.units[p].default
                    else remote,
                    owner,
                    seen,
                )
            }
        )

    def resolve(self, u, f, target, line=None):
        if f"{line}:{target}" in f.untyped:
            return self.kotlin.resolve(u, f, target, True) or ([], "parameter")
        options, kind = self.resolve_name(u, f, target)
        if not options and u.lang == "kotlin" and kind != "parameter":
            return self.kotlin.resolve(u, f, target) or (options, kind)
        return options, kind

    def resolve_name(self, u, f, target):
        parts = target.split(".")
        name = parts.pop()
        explicit = bool(parts and parts[0] in ("self", "this", "cls"))
        if explicit:
            parts.pop(0)
        if not parts:
            if not explicit and name in f.types:
                return [], "parameter"
            local = self.files.get(
                (u.path, f.owner if explicit or u.lang == "kotlin" else "", name)
            )
            if not local and not explicit:
                local = self.files.get((u.path, "", name))
            if local:
                return local, "local"
            if explicit:
                return [], "unbound"
            if name in u.imports:
                src, remote = u.imports[name]
                if u.lang == "kotlin":
                    return self.packages.get(src, []), "import"
                result = []
                for path in self.imported(u, src):
                    real = (
                        (self.units[path].default or "default")
                        if remote in ("*", "default")
                        else remote
                    )
                    result += self.exported(path, real)
                return result, "import"
            if u.lang == "kotlin":
                return self.packages.get(u.package + "." + name, []), "package"
            return [], "unbound"
        ref = ".".join(parts)
        if explicit:
            cls = u.types.get((f.owner, ref))
            if not cls:
                return [], "receiver"
        elif ref in f.types:
            cls = f.types[ref]
            if not cls:
                return [], "parameter"
        else:
            field_type = u.types.get((f.owner, ref)) if u.lang == "kotlin" else None
            cls = field_type or u.types.get(("", ref)) or ref
        if u.lang == "kotlin":
            root, dot, nested = cls.partition(".")
            if (
                dot
                and cls == ref
                and (
                    root in f.types
                    or (f.owner, root) in u.types
                    or ("", root) in u.types
                )
            ):
                # A value shadows a possible imported type. Its fields need
                # their own resolution before we can choose a method.
                return [], "receiver"
            qualified = (
                u.imports.get(root, (u.package + "." + root, ""))[0] + dot + nested
            )
            return self.packages.get(qualified + "." + name, []), "receiver"
        if cls in u.imports:
            src, remote = u.imports[cls]
            if remote not in ("default", "*") and u.lang == "python":
                children = self.imported(
                    u, src + ("" if src.endswith(".") else ".") + remote
                )
                if children:
                    return [
                        k for p in children for k in self.files.get((p, "", name), [])
                    ], "import"
            owners = [""] if remote == "*" else [remote]
            result = []
            for path in self.imported(u, src):
                if remote == "default":
                    owners = [
                        self.units[path].default
                        or ("default" if "default" in self.units[path].exports else cls)
                    ]
                for owner in owners:
                    result += self.exported(path, name, owner)
            return result, "import"
        return self.files.get((u.path, cls, name), []), "receiver"

    def gap_kind(self, u, f, target, kind):
        """Only label an unresolved call internal/external with supporting evidence."""
        if kind == "parameter":
            return "dynamic"
        if target.startswith(("self.", "cls.", "this.")):
            ref = target.split(".", 1)[1].rpartition(".")[0]
            if not ref:
                return "internal"
            receiver = u.types.get((f.owner, ref))
        else:
            ref = target.rsplit(".", 1)[0]
            receiver = f.types.get(ref) or u.types.get(("", ref)) or ref
        if receiver in u.imports:
            src, _ = u.imports[receiver]
            if src.startswith(".") or (u.lang != "kotlin" and self.imported(u, src)):
                return "internal"
            if u.lang == "python" and src.split(".")[0] in sys.stdlib_module_names:
                return "external_or_builtin"
            if src.startswith(("node:", "java.", "kotlin.")):
                return "external_or_builtin"
        elif u.lang == "python" and target in vars(builtins):
            return "external_or_builtin"
        return "unknown"

    def gaps(self, fn):
        """Revisit only the visible slice to keep full-repository memory bounded."""
        unit = self.units[fn.path]
        for target, line in fn.calls:
            if (fn.key, target, line) in self.compiler_calls:
                continue
            if not target:
                yield "dynamic", line, "<expression>"
                continue
            options, kind = self.resolve(unit, fn, target, line)
            if len(options) > 1:
                yield "ambiguous", line, target
            elif not options and "(" in target:
                yield "dynamic", line, "<expression>"
            elif not options:
                yield self.gap_kind(unit, fn, target, kind), line, target
        for msg, line in (
            fn.publishes if self.config.get("presets", {}).get("queues", True) else []
        ):
            matches = self.listeners.get(msg, [])
            if len(matches) != 1:
                yield "ambiguous" if matches else "unknown", line, msg

    def link(self):
        self.adj = defaultdict(list)
        self.back = defaultdict(list)
        self.unknown = Counter()
        self.compiler_calls = set()

        def add(a, b, line, kind):
            self.adj[a].append((b, line, kind))
            self.back[b].append((a, line, kind))

        for key, fn in self.symbols.items():
            u = self.units[fn.path]
            for target, line in fn.calls:
                if not target:
                    self.unknown[key] += 1
                    continue
                options, kind = self.resolve(u, fn, target, line)
                if len(options) == 1:
                    add(key, options[0], line, kind)
                else:
                    self.unknown[key] += 1
            # Most components and passed names are external, so a miss is no gap.
            for target, line, kind in fn.uses:
                options, _ = self.resolve(u, fn, target)
                if len(options) == 1 and options[0] != key:
                    add(key, options[0], line, kind)
            for msg, line in (
                fn.publishes
                if self.config.get("presets", {}).get("queues", True)
                else []
            ):
                matches = self.listeners.get(msg, [])
                if len(matches) == 1:
                    dest, q = matches[0]
                    add(key, dest, line, "SQS " + q)
                else:
                    self.unknown[key] += 1
        self.bases, self.overrides = link_overrides(self)


def describe(index, s):
    units = index.units
    return dict(
        label=s.label,
        path=s.path,
        line=s.line,
        last=s.last,
        language=units[s.path].lang,
        module=index.modules_by_path[s.path],
        domain=label(index.config, "domains", s.path, domain),
        test=units[s.path].test,
    )


def certain_steps(index, seeds, depth):
    """Next step toward a change for callers that need no possible link."""
    seen = {k: 0 for k in sorted(seeds)}
    next_step = {}
    pending = deque(seen)
    while pending:
        key = pending.popleft()
        if seen[key] >= depth:
            continue
        for caller, *_ in sorted(index.back.get(key, ())):
            if caller in seen or index.units[index.symbols[caller].path].test:
                continue
            seen[caller] = seen[key] + 1
            next_step[caller] = key
            pending.append(caller)
    return next_step


def slice_graph(index, seeds, depth):
    # A multi-source search records shortest paths to a change without enumerating all paths.
    seen = {k: 0 for k in sorted(seeds)}
    pending = deque(seen)
    next_step = {}
    possible = set()
    cut = set()
    tests = set()
    test_callers = defaultdict(set)
    while pending:
        key = pending.popleft()
        for caller, line, kind in sorted([*index.back.get(key, ()), *index.bases[key]]):
            if index.units[index.symbols[caller].path].test:
                tests.add(caller)
                test_callers[key].add(caller)
                continue
            if caller in seen:
                continue
            if seen[key] >= depth:
                cut.add(caller)
                continue
            seen[caller] = seen[key] + 1
            next_step[caller] = key
            if kind == POSSIBLE:
                possible.add(caller)
            pending.append(caller)
    certain = certain_steps(index, seeds, depth)
    nodes = {}
    origins = []
    gap_counts = Counter()
    for key, d in seen.items():
        f = index.symbols[key]
        gaps = list(index.gaps(f)) if index.unknown[key] else []
        gap_counts.update(reason for reason, _, _ in gaps)
        nodes[key] = dict(
            gaps=gaps,
            **describe(index, f),
            depth=d,
            change=seeds.get(key, "context"),
            unresolved=index.unknown[key],
        )
        if index.units[f.path].test:
            continue
        for route, line, kind in index.routes[key]:
            if not index.config.get("presets", {}).get(
                {
                    "http": "routes",
                    "job": "jobs",
                    "worker": "queues",
                    "screen": "screens",
                }[kind],
                True,
            ):
                continue
            steps = certain if key in certain else next_step
            path = [key]
            while path[-1] in steps:
                path.append(steps[path[-1]])
            entry = dict(name=route, line=line, kind=kind, path=path)
            if steps is next_step and possible.intersection(path[:-1]):
                entry["possible"] = True
            origins.append(entry)
    edges = sorted(
        {
            (a, b, line, kind)
            for a in seen
            for b, line, kind in [*index.adj.get(a, ()), *index.overrides[a]]
            if b in seen
        }
    )
    # A reverse slice excludes unchanged callees. Keep direct calls separate
    # so a review can compare both revisions without adding spurious paths.
    direct_calls = {
        k: sorted(set(index.adj.get(k, ())), key=lambda row: (row[1], row[0], row[2]))
        for k in sorted(seeds)
    }
    outside = {
        target
        for calls in direct_calls.values()
        for target, *_ in calls
        if target not in nodes
    }
    return dict(
        nodes=nodes,
        direct_calls=direct_calls,
        call_targets={k: describe(index, index.symbols[k]) for k in sorted(outside)},
        gap_counts=dict(sorted(gap_counts.items())),
        edges=edges,
        edge_sources=["scip" if e[3] == "scip" else "ast" for e in edges],
        entries=sorted(origins, key=lambda r: (r["kind"], r["name"], r["path"])),
        tests=sorted(tests),
        test_nodes={k: describe(index, index.symbols[k]) for k in sorted(tests)},
        test_callers={key: sorted(ids) for key, ids in sorted(test_callers.items())},
        frontier=len(cut - seen.keys()),
        unresolved=sum(index.unknown[k] for k in seen),
        parse_issues=sorted(p for p, u in index.units.items() if u.bad),
    )


def diff_calls(index, changed_files, changes):
    """Locate changed destinations by exact UTF-8 offsets in each revision."""
    spans = defaultdict(lambda: defaultdict(set))
    for key, fn in index.symbols.items():
        if fn.path not in changed_files:
            continue
        for target, call_line, line, end in fn.call_spans:
            name = target.rsplit(".", 1)[-1]
            if (key, target, call_line) in index.compiler_calls:
                options = [
                    dest
                    for dest, at, via in index.adj[key]
                    if via == "scip"
                    and at == call_line
                    and index.symbols[dest].name == name
                ]
            else:
                options, _ = index.resolve(index.units[fn.path], fn, target, call_line)
            if len(options) == 1 and options[0] in changes:
                spans[fn.path][line].add(
                    (end - len(name.encode()), end, name, options[0])
                )
    return {
        p: {line: sorted(items) for line, items in lines.items()}
        for p, lines in spans.items()
    }


def indirect_calls(deltas, index):
    """A removed direct edge can still exist through an intermediate method."""
    bridges = {}
    for caller, delta in deltas.items():
        if not delta["removed"]:
            continue
        direct = {k for k, *_ in index.adj.get(caller, ())}
        lost = {k for k, _ in delta["removed"]} - direct
        if not lost:
            continue
        for middle in sorted(direct - {caller}):
            for target, *_ in index.adj.get(middle, ()):
                if target in lost and target != caller:
                    bridges.setdefault(caller, {}).setdefault(target, middle)
    return bridges


def references(index, paths, side):
    definitions = defaultdict(lambda: defaultdict(list))
    sites = {}
    for key, fn in sorted(index.symbols.items()):
        if fn.path not in paths or not fn.definition:
            continue
        line, start, end, name = fn.definition
        definitions[fn.path][line].append((start, end, name, key))
        sites[key] = [
            dict(
                caller=a,
                path=index.symbols[a].path,
                label=index.symbols[a].label,
                line=at,
                via=kind,
                test=index.units[index.symbols[a].path].test,
            )
            for a, at, kind in sorted(
                set(index.back.get(key, ()))
                | {
                    (caller, at, POSSIBLE)
                    for base, *_ in index.bases[key]
                    for caller, at, _ in index.back.get(base, ())
                }
            )
        ]
    side["definitions"] = {path: dict(lines) for path, lines in definitions.items()}
    side["references"] = sites


def compare(
    old,
    new,
    changed,
    depth,
    configs=(None, None),
    scip=None,
    trees=None,
    *,
    diagram=None,
    base_scip=None,
):
    left, right = Index(old, configs[0]), Index(new, configs[1])
    left.link()
    right.link()
    if scip is not None:
        from .scip_backend import enrich

        if base_scip is not None:
            enrich(left, base_scip)
        enrich(right, scip)
    a, b = left.symbols, right.symbols
    changes = {}
    for k in sorted(a.keys() | b.keys()):
        if k not in a:
            changes[k] = "added"
        elif k not in b:
            changes[k] = "removed"
        elif a[k].digest != b[k].digest or [x[0] for x in left.routes[k]] != [
            x[0] for x in right.routes[k]
        ]:
            changes[k] = "edited"
        elif {(t, kind) for t, _, kind in left.adj.get(k, ())} != {
            (t, kind) for t, _, kind in right.adj.get(k, ())
        }:
            changes[k] = "relinked"
    # Compare complete outgoing sets before slicing. A previous target can be
    # unchanged and therefore absent from the reverse-reachable subgraph.
    deltas = {}
    for k, change in changes.items():
        if change not in ("edited", "relinked"):
            continue
        old_calls = {(t, kind) for t, _, kind in left.adj.get(k, ())}
        new_calls = {(t, kind) for t, _, kind in right.adj.get(k, ())}
        if old_calls != new_calls:
            deltas[k] = dict(
                removed=sorted(old_calls - new_calls),
                added=sorted(new_calls - old_calls),
            )
    mapped = {(b.get(k) or a[k]).path for k in changes}
    result = dict(
        schema=2,
        changes=changes,
        call_deltas=deltas,
        indirect_calls=indirect_calls(deltas, right),
        changed_files=changed,
        unmapped=sorted(set(changed) - mapped),
        file_notes=file_notes(old, new, changed, mapped),
        indexed_files=len(new),
        languages=dict(sorted(Counter(f.lang for f in new.values()).items())),
        before=slice_graph(left, {k: v for k, v in changes.items() if k in a}, depth),
        after=slice_graph(right, {k: v for k, v in changes.items() if k in b}, depth),
    )
    from .diff import analyze
    from .type_graph import compare_types

    result["type_graph"] = compare_types(left, right, diagram)
    if scip is not None:
        result["scip_calls"] = {
            "before": len(left.compiler_calls) if base_scip is not None else None,
            "after": len(right.compiler_calls),
        }

    from .structure import summarize

    for side, index in (("before", left), ("after", right)):
        references(index, set(changed), result[side])
        result[side]["diff_calls"] = diff_calls(index, set(changed), changes)
    analyze(result, left, right)
    result["structure"] = summarize(result, left, right, trees or (old, new))
    return result
