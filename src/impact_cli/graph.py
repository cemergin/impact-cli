"""A conservative source index. Never join a call to a repository-wide name match."""

import posixpath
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
    def __init__(self, units):
        self.units = units
        self.symbols = {}
        self.files = defaultdict(list)
        self.packages = defaultdict(list)
        self.modules = defaultdict(list)
        self.queues = defaultdict(list)
        self.listeners = defaultdict(list)
        for path, u in sorted(units.items()):
            self.modules[
                u.package if u.lang == "python" else posixpath.splitext(path)[0]
            ].append(path)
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
            return self.modules.get(src, [])
        if not src.startswith("."):
            return []
        stem = posixpath.normpath(posixpath.join(posixpath.dirname(u.path), src))
        if stem in self.units:
            return [stem]
        if stem.endswith((".js", ".mjs", ".jsx", ".cjs")):
            stem = posixpath.splitext(stem)[0]
        return self.modules.get(stem, []) or self.modules.get(stem + "/index", [])

    def resolve(self, u, f, target):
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
                    result += self.files.get((path, "", real), [])
                return result, "import"
            if u.lang == "kotlin":
                return self.packages.get(u.package + "." + name, []), "package"
            return [], "unbound"
        ref = ".".join(parts)
        cls = (
            f.types.get(ref)
            or u.types.get((f.owner, ref))
            or u.types.get(("", ref))
            or ref
        )
        if u.lang == "kotlin":
            qualified = u.imports.get(cls, (u.package + "." + cls, ""))[0]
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
                    owners = [self.units[path].default or cls]
                for owner in owners:
                    result += self.files.get((path, owner, name), [])
            return result, "import"
        return self.files.get((u.path, cls, name), []), "receiver"

    def link(self):
        self.adj = defaultdict(list)
        self.back = defaultdict(list)
        self.unknown = Counter()

        def add(a, b, line, kind):
            self.adj[a].append((b, line, kind))
            self.back[b].append((a, line, kind))

        for key, fn in self.symbols.items():
            u = self.units[fn.path]
            for target, line in fn.calls:
                options, kind = self.resolve(u, fn, target)
                if len(options) == 1:
                    add(key, options[0], line, kind)
                else:
                    self.unknown[key] += 1
            for msg, line in fn.publishes:
                matches = self.listeners.get(msg, [])
                if len(matches) == 1:
                    dest, q = matches[0]
                    add(key, dest, line, "SQS " + q)
                else:
                    self.unknown[key] += 1


def describe(units, s):
    return dict(
        label=s.label,
        path=s.path,
        line=s.line,
        last=s.last,
        language=units[s.path].lang,
        module=module(s.path),
        domain=domain(s.path),
        test=units[s.path].test,
    )


def slice_graph(index, seeds, depth):
    # A multi-source search records shortest paths to a change without enumerating all paths.
    seen = {k: 0 for k in sorted(seeds)}
    pending = deque(seen)
    next_step = {}
    cut = set()
    tests = set()
    while pending:
        key = pending.popleft()
        for caller, line, kind in sorted(index.back.get(key, ())):
            if index.units[index.symbols[caller].path].test:
                tests.add(caller)
                continue
            if caller in seen:
                continue
            if seen[key] >= depth:
                cut.add(caller)
                continue
            seen[caller] = seen[key] + 1
            next_step[caller] = key
            pending.append(caller)
    nodes = {}
    origins = []
    for key, d in seen.items():
        f = index.symbols[key]
        nodes[key] = dict(
            **describe(index.units, f),
            depth=d,
            change=seeds.get(key, "context"),
            unresolved=index.unknown[key],
        )
        if index.units[f.path].test:
            continue
        for route, line, kind in f.routes:
            path = [key]
            while path[-1] in next_step:
                path.append(next_step[path[-1]])
            origins.append(dict(name=route, line=line, kind=kind, path=path))
    edges = sorted(
        {
            (a, b, line, kind)
            for a in seen
            for b, line, kind in index.adj.get(a, ())
            if b in seen
        }
    )
    return dict(
        nodes=nodes,
        edges=edges,
        entries=sorted(origins, key=lambda r: (r["kind"], r["name"], r["path"])),
        tests=sorted(tests),
        frontier=len(cut - seen.keys()),
        unresolved=sum(index.unknown[k] for k in seen),
        parse_issues=sorted(p for p, u in index.units.items() if u.bad),
    )


def compare(old, new, changed, depth):
    left, right = Index(old), Index(new)
    left.link()
    right.link()
    a, b = left.symbols, right.symbols
    changes = {}
    for k in sorted(a.keys() | b.keys()):
        if k not in a:
            changes[k] = "added"
        elif k not in b:
            changes[k] = "removed"
        elif a[k].digest != b[k].digest or [x[0] for x in a[k].routes] != [
            x[0] for x in b[k].routes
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
    return dict(
        schema=1,
        changes=changes,
        call_deltas=deltas,
        changed_files=changed,
        unmapped=sorted(set(changed) - mapped),
        indexed_files=len(new),
        languages=dict(sorted(Counter(f.lang for f in new.values()).items())),
        before=slice_graph(left, {k: v for k, v in changes.items() if k in a}, depth),
        after=slice_graph(right, {k: v for k, v in changes.items() if k in b}, depth),
    )
