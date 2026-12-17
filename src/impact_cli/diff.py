"""Schema 2. Structural differences and architecture checks on independent indexes."""

from collections import defaultdict, Counter
from fnmatch import fnmatchcase


def module_edges(index):
    modules = index.modules_by_path
    owners = {
        key: modules[f.path]
        for key, f in index.symbols.items()
        if not index.units[f.path].test
    }
    edges = defaultdict(list)
    for a, links in index.adj.items():
        if a not in owners:
            continue
        for b, line, kind in links:
            if b in owners and owners[a] != owners[b]:
                edges[owners[a], owners[b]].append((a, b, line, kind))
    return edges


def postorder(keys, adj):
    seen = set()
    for root in keys:
        if root in seen:
            continue
        stack = [(root, False)]
        while stack:
            k, done = stack.pop()
            if done:
                yield k
            elif k not in seen:
                seen.add(k)
                stack.append((k, True))
                stack.extend(
                    (v, False) for v in reversed(adj.get(k, ())) if v not in seen
                )


def cycles(index):
    # Kosaraju on the full production graph, independent of the display depth.
    prods = {k for k, f in index.symbols.items() if not index.units[f.path].test}
    adj = {
        k: [v for v, *_ in edges if v in prods]
        for k, edges in index.adj.items()
        if k in prods
    }
    assigned = set()
    for k in reversed(list(postorder(sorted(adj), adj))):
        if k in assigned:
            continue
        members = set()
        stack = [k]
        while stack:
            v = stack.pop()
            if v in assigned:
                continue
            assigned.add(v)
            members.add(v)
            stack.extend(
                a for a, *_ in index.back.get(v, ()) if a in prods and a not in assigned
            )
        if len(members) > 1:
            yield frozenset(members)


def architecture(data, left, right):
    before = module_edges(left)
    after = module_edges(right)
    data["new_module_edges"] = []
    data["boundary_violations"] = []
    for src, dst in sorted(after):
        sites = after[src, dst]
        row = dict(source=src, target=dst, sites=sorted(sites))
        if (src, dst) not in before:
            data["new_module_edges"].append(row)
        for rule in right.config.get("rules", []):
            if fnmatchcase(src, rule["from"]) and any(
                fnmatchcase(dst, p) for p in rule["forbid"]
            ):
                if (src, dst) not in before or any(
                    a in data["changes"] for a, *_ in sites
                ):
                    data["boundary_violations"].append(row)
                break
    old = set(cycles(left))
    data["new_cycles"] = sorted(
        sorted(c)
        for c in cycles(right)
        if c not in old and c.intersection(data["changes"])
    )


def moves(left, right, changes):
    def unique(index):
        bodies = defaultdict(list)
        for k, f in index.symbols.items():
            if f.body_digest and f.tokens >= 10:
                bodies[index.units[f.path].lang, f.body_digest].append(k)
        return {digest: keys[0] for digest, keys in bodies.items() if len(keys) == 1}

    if "added" not in changes.values() or "removed" not in changes.values():
        return {}
    before, after = unique(left), unique(right)
    result = {}
    for digest, k in after.items():
        old = before.get(digest)
        if changes.get(k) == "added" and changes.get(old) == "removed":
            a, b = left.symbols[old], right.symbols[k]
            if a.name == b.name:
                result[k] = ("moved", old)
            elif (a.path, a.owner) == (b.path, b.owner):
                result[k] = ("renamed", old)
    return result


def classify(a, b):
    if [r[0] for r in a.routes] != [r[0] for r in b.routes]:
        return "route"
    signature = a.sig_digest != b.sig_digest
    body = a.body_digest != b.body_digest
    return (
        "signature+body" if signature and body else "signature" if signature else "body"
    )


def closure(adj, root):
    seen = {root}
    todo = [root]
    while todo:
        for item in adj.get(todo.pop(), ()):
            if item not in seen:
                todo.append(item)
                seen.add(item)
    return seen


def analyze(data, left, right):
    architecture(data, left, right)
    changes = data["changes"]
    pairs = moves(left, right, changes)
    details = data["change_details"] = {}
    for k, kind in changes.items():
        if kind == "edited":
            kind = classify(left.symbols[k], right.symbols[k])
        info = details[k] = {"change_kind": kind}
        if k in pairs:
            info["change_kind"], info["moved_from"] = pairs[k]
        info["contract_changed"] = info["change_kind"] in (
            "route",
            "signature",
            "signature+body",
            "renamed",
            "added",
            "removed",
        )
    ordered = []
    for name, index in [("after", right), ("before", left)]:
        side = data[name]
        nodes = side["nodes"]
        parents, children = defaultdict(set), defaultdict(set)
        for a, b, *_ in side["edges"]:
            parents[b].add(a)
            children[a].add(b)
        entries = Counter(e["path"][0] for e in side["entries"])
        priorities = []
        for k, node in nodes.items():
            node["ambiguous_candidates"] = {}
            gaps = Counter(g[0] for g in node["gaps"])
            node["resolution"] = resolution(gaps)
            for kind, line, target in node["gaps"]:
                if kind == "ambiguous":
                    fn = index.symbols[k]
                    candidates = index.resolve(index.units[fn.path], fn, target)[0]
                    node["ambiguous_candidates"][f"{line}:{target}"] = sorted(
                        candidates
                    )
            if k not in details:
                continue
            info = details[k]
            if "risk" not in info:
                reachable = closure(parents, k)
                count = sum(entries[r] for r in reachable)
                modules = {nodes[r]["module"] for r in reachable}
                tested = any(r in side["test_callers"] for r in reachable)
                score = min(
                    100,
                    10 * min(count, 4)
                    + 10 * min(3, len(modules) - 1)
                    + 20 * info["contract_changed"]
                    + 10 * (not tested),
                )
                info.update(
                    entries_reaching=count,
                    modules_reaching=sorted(modules),
                    candidate_test=tested,
                    risk=0 if node["test"] else score,
                )
            node.update(change_kind=info["change_kind"], risk=info["risk"])
            if not node["test"] and (name == "after" or k not in right.symbols):
                priorities.append(k)

        def priority(k):
            return (-details.get(k, {}).get("risk", 0), k)

        order = postorder(
            sorted(priorities, key=priority),
            {k: sorted(v, key=priority) for k, v in children.items()},
        )
        targets = set(priorities)
        ordered.extend(k for k in order if k in targets)
        counts = side["gap_counts"]
        side["resolution"] = resolution(counts)
    data["risk"] = max((d["risk"] for d in details.values()), default=0)
    data["reading_order"] = ordered
    data["modules"] = sorted(
        {
            n["module"]
            for name in ("before", "after")
            for n in data[name]["nodes"].values()
            if not n["test"]
        }
    )


def resolution(counts):
    return {
        "ambiguous": counts.get("ambiguous", 0),
        "internal_unmatched": counts.get("internal", 0) + counts.get("dynamic", 0),
        "external": counts.get("external_or_builtin", 0),
        "unknown": counts.get("unknown", 0),
    }
