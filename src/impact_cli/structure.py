"""Snapshot-local display groups. Inferred names never change CI rules or resolution."""

from bisect import insort
from collections import Counter, defaultdict
from fnmatch import fnmatchcase
from posixpath import basename, dirname

from .config import label
from .source import IGNORE, supported

MANIFESTS = {
    "package.json",
    "pyproject.toml",
    "build.gradle",
    "build.gradle.kts",
    "pom.xml",
    "go.mod",
    "Cargo.toml",
}
MAX_EDGE_SITES = 20
MAX_TREE_NODES = 120
MAX_MANIFEST_ROOTS = 40


def parents(path):
    while path:
        path = dirname(path)
        yield path


def ownership(paths, cfg):
    """Use explicit names first, then nearest build roots and source packages."""
    manifests = {}
    code_dirs = set()
    for path in paths:
        if basename(path) in MANIFESTS:
            manifests.setdefault(dirname(path), basename(path))
        if supported(path):
            code_dirs.add(dirname(path))
    owners, groups = {}, {}
    for path in paths:
        explicit = label(cfg, "modules", path, lambda _: None)
        root = next((p for p in parents(path) if p in manifests), "")
        manifest = manifests.get(root)
        parts = path.split("/")
        if explicit:
            name, folder, kind = explicit, "", "configured"
        elif root or manifest in ("build.gradle", "build.gradle.kts", "pom.xml"):
            name, folder, kind = root or "root", root, "manifest"
        elif parts[0] in ("src", "lib", "app", "pkg") and len(parts) > 2:
            folder = "/".join(parts[:2])
            # Java package prefixes and Gradle source sets are folders, not builds.
            if parts[1] in ("main", "test") and parts[2] in ("java", "kotlin"):
                name, folder, kind = "root", "", "source"
            else:
                name, kind = parts[1], "package"
                sub = "/".join(parts[:3])
                if len(parts) > 3 and sub in code_dirs:
                    name, folder, kind = "/".join(parts[1:3]), sub, "subpackage"
        elif len(parts) > 1:
            name = folder = parts[0]
            kind = "folder"
        else:
            name, folder, kind = "root", "", "manifest" if manifest else "folder"
        owners[path] = name
        groups.setdefault(
            name,
            dict(
                id=name,
                path=folder,
                kind=kind,
                manifest=manifest if kind in ("manifest", "package") else None,
            ),
        )
    return owners, groups


def folder_tree(paths, changed, unmapped, nodes, roots, peer, status):
    children = defaultdict(set)
    totals, edits, gaps, symbols, direct = (Counter() for _ in range(5))
    context = set()
    for path in paths:
        direct[dirname(path)] += 1
        child = None
        for folder in parents(path):
            if child is not None:
                children[folder].add(child)
            child = folder
            totals[folder] += 1
            edits[folder] += path in changed
            gaps[folder] += path in unmapped
    for n in nodes.values():
        for folder in parents(n["path"]):
            context.add(folder)
            symbols[folder] += n["depth"] == 0
    keep = {d for d in edits if edits[d]}
    keep.update(context)
    for root in sorted(roots, key=lambda d: (not edits[d], d))[:MAX_MANIFEST_ROOTS]:
        keep.update(parents(root))
        keep.add(root)

    def priority(d):
        return not edits[d], d not in context, d

    def node(d):
        state = (
            status
            if d and d not in peer
            else "modified"
            if edits[d]
            else "context"
            if d in context
            else "unchanged"
        )
        return dict(
            path=d,
            status=state,
            files_total=totals[d],
            files_changed=edits[d],
            symbols_changed=symbols[d],
            unmapped_changed=gaps[d],
            children=[],
            omitted_children=len(children[d]),
        )

    tree = node("")
    pending = [tree]
    size = 1
    while pending and size < MAX_TREE_NODES:
        current = pending.pop()
        names = sorted(children[current["path"]] & keep, key=priority)
        for d in names[: MAX_TREE_NODES - size]:
            while not direct[d] and len(children[d]) == 1:
                d = next(iter(children[d]))
            child = node(d)
            current["children"].append(child)
            current["omitted_children"] -= 1
            size += 1
        pending.extend(reversed(current["children"]))
    return tree


def snapshot(data, side, index, tree):
    cfg = index.config
    paths = sorted(
        p
        for p in tree
        if not IGNORE.intersection(p.split("/")[:-1])
        and not any(fnmatchcase(p, g) for g in cfg.get("ignore", []))
    )
    owners, groups = ownership(paths, cfg)
    changed = set(data["changed_files"]).intersection(owners)
    gaps = set(data["unmapped"])
    graph = data[side]
    counts = Counter(owners.values())
    files = {p: owners[p] for p in sorted(changed)}
    edits = Counter(files.values())
    unmapped = Counter(owners[p] for p in changed & gaps)
    prod = {p for p in changed if p in index.units and not index.units[p].test}
    context = set()
    symbols, tests, risks, entries = Counter(), Counter(), Counter(), Counter()
    for field in ("nodes", "call_targets", "test_nodes"):
        for n in graph[field].values():
            owner = owners.get(n["path"], n["module"])
            n["structure_module"] = owner
            context.add(owner)
            if field == "nodes" and not n["depth"]:
                symbols[owner] += 1
                tests[owner] += n["test"]
                risks[owner] = max(risks[owner], n.get("risk", 0))
    for e in graph["entries"]:
        entries[graph["nodes"][e["path"][0]]["structure_module"]] += 1
    code_groups = {
        owners[p] for p in owners if p in index.units and not index.units[p].test
    }
    test_groups = {
        owners[p] for p in owners if p in index.units and index.units[p].test
    }
    coverage = test_coverage(graph)
    for name, g in groups.items():
        g.update(
            role="code"
            if name in code_groups
            else "tests"
            if name in test_groups
            else "support",
            covered_by_tests=coverage.get(name, 0),
            files_total=counts[name],
            files_changed=edits[name],
            unmapped_changed=unmapped[name],
            symbols_changed=symbols[name],
            test_count=tests[name],
            risk_max=risks[name],
            entries_count=entries[name],
            status="modified"
            if edits[name]
            else "context"
            if name in context
            else "unchanged",
        )
    violations = data["boundary_violations"] if side == "after" else []
    edges, test_edges = dependencies(index, owners, graph, violations, data["changes"])
    # Boundary endpoints outside the reverse slice still need a review destination.
    from .graph import describe

    endpoints = {key for e in edges.values() for site in e["sites"] for key in site[:2]}
    site_nodes = {
        k: dict(
            **describe(index, index.symbols[k]),
            structure_module=owners[index.symbols[k].path],
        )
        for k in sorted(
            endpoints - graph["nodes"].keys() - graph["call_targets"].keys()
        )
    }
    return dict(
        paths=paths,
        owners=owners,
        groups=groups,
        files=files,
        prod=prod,
        dirs={d for p in paths for d in parents(p)},
        edges=edges,
        test_edges=test_edges,
        site_nodes=site_nodes,
    )


def test_coverage(graph):
    """Count distinct candidate tests reaching changed production symbols per group."""
    back = defaultdict(set)
    seeds = defaultdict(set)
    for caller, target, *_ in graph["edges"]:
        back[target].add(caller)
    for key, node in graph["nodes"].items():
        if not node["depth"] and not node["test"]:
            seeds[node["structure_module"]].add(key)
    counts = {}
    for name, seen in seeds.items():
        pending = list(seen)
        tests = set()
        for key in pending:
            tests.update(graph["test_callers"].get(key, ()))
            for parent in back[key] - seen:
                seen.add(parent)
                pending.append(parent)
        counts[name] = len(tests)
    return counts


def dependencies(index, owners, graph, violations, changes):
    names = {k: owners[s.path] for k, s in index.symbols.items() if s.path in owners}
    tests = {k for k in names if index.units[index.symbols[k].path].test}
    coverage = defaultdict(lambda: [0, set()])
    flagged = {(a, b) for v in violations for a, b, *_ in v["sites"]}
    edges = {}
    for a, links in index.adj.items():
        if a not in names:
            continue
        for b, line, kind in links:
            if b not in names or b in tests:
                continue
            pair = names[a], names[b]
            if a in tests:
                coverage[pair][0] += 1
                coverage[pair][1].add(a)
                continue
            if names[a] == names[b]:
                continue
            if pair not in edges:
                edges[pair] = dict(
                    source=pair[0],
                    target=pair[1],
                    calls=0,
                    changed_calls=0,
                    sites=[],
                    symbols=set(),
                    in_slice=False,
                    is_violation=False,
                )
            edge = edges[pair]
            edge["calls"] += 1
            edge["symbols"].add(a)
            edge["in_slice"] |= a in graph["nodes"] or b in graph["nodes"]
            violation = (a, b) in flagged
            changed = a in changes or b in changes
            edge["is_violation"] |= violation
            edge["changed_calls"] += changed
            sites = edge["sites"]
            insort(sites, (not violation, not changed, a, b, line, kind))
            if len(sites) > MAX_EDGE_SITES:
                sites.pop()
    for e in edges.values():
        e["symbols"] = len(e["symbols"])
        e["sites"] = [list(site[2:]) for site in e["sites"]]
    return edges, [
        dict(source=a, target=b, calls=n, tests=len(keys))
        for (a, b), (n, keys) in sorted(coverage.items())
    ]


def summarize(data, left, right, trees):
    before, after = (
        snapshot(data, s, i, t)
        for s, i, t in zip(("before", "after"), (left, right), trees)
    )
    touched = {v["owners"][p] for v in (before, after) for p in v["prod"]}
    folders = {dirname(p) for p in before["prod"] | after["prod"]}
    scope = (
        "cross-module"
        if len(touched) > 1
        else "multi-folder"
        if len(folders) > 1
        else "contained"
        if touched
        else "no-production-code"
    )
    containment = dict(
        scope=scope,
        touched_modules=sorted(touched),
        touched_dirs=sorted({dirname(p) for p in data["changed_files"]}),
        unmapped_dirs=sorted({dirname(p) for p in data["unmapped"]}),
    )
    result = dict(containment=containment, module_graph={}, files={})
    for side, v, peer, status in (
        ("after", after, before, "added"),
        ("before", before, after, "removed"),
    ):
        groups = v["groups"]
        delta = sorted(groups.keys() - peer["groups"].keys())
        containment[status + "_modules"] = delta
        for name in delta:
            groups[name]["status"] = status
        paths = v["paths"]
        roots = {dirname(p) for p in paths if basename(p) in MANIFESTS}
        result[side] = folder_tree(
            paths,
            set(v["files"]),
            set(data["unmapped"]),
            data[side]["nodes"],
            roots,
            peer["dirs"],
            status,
        )
        result["files"][side] = v["files"]
        edges = []
        for pair, e in sorted(v["edges"].items()):
            different = pair not in peer["edges"]
            e.update(
                is_new=different and side == "after",
                is_removed=different and side == "before",
            )
            edges.append(e)
        active = {name for name, g in groups.items() if g["status"] != "unchanged"}
        active.update(n for n, g in groups.items() if g["role"] == "code")
        active.update(e["source"] for e in v["test_edges"])
        active.update(name for pair in v["edges"] for name in pair)
        active.update(
            sorted(
                n
                for n, g in groups.items()
                if g["kind"] == "manifest" and n not in active
            )[:MAX_MANIFEST_ROOTS]
        )
        result["module_graph"][side] = dict(
            nodes=[groups[n] for n in sorted(active)],
            edges=edges,
            test_edges=v["test_edges"],
            site_nodes=v["site_nodes"],
        )
    return result


def tree_lines(tree, limit=14):
    lines = []

    def walk(node, depth):
        for child in node["children"]:
            if not child["files_changed"]:
                continue
            name = child["path"].removeprefix(node["path"] + "/")
            extra = (
                f" · {child['unmapped_changed']} unmapped"
                if child["unmapped_changed"]
                else ""
            )
            count = child["files_changed"]
            noun = "file" if count == 1 else "files"
            lines.append("  " * depth + f"{name}/  {count} {noun}{extra}")
            walk(child, depth + 1)

    walk(tree, 0)
    if len(lines) > limit:
        return lines[: limit - 1] + [f"… {len(lines) - limit + 1} more folders"]
    return lines
