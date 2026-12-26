"""Schema 2. Structural differences and architecture checks on independent indexes."""

from collections import defaultdict, Counter
from fnmatch import fnmatchcase
from .overrides import POSSIBLE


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


def classify(left, right, key):
    if [r[0] for r in left.routes[key]] != [r[0] for r in right.routes[key]]:
        return "route"
    a, b = left.symbols[key], right.symbols[key]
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


def call_impact(data, index, key):
    callers = {
        caller
        for caller, *_ in index.back.get(key, ())
        if caller != key and not index.units[index.symbols[caller].path].test
    }
    if data["changes"][key] in ("added", "removed"):
        # All outgoing links appeared or disappeared with this function.
        delta = len({(dest, via) for dest, _, via in index.adj.get(key, ())})
    else:
        delta = sum(map(len, data["call_deltas"].get(key, {}).values()))
    return len(callers), delta


ENTRY_WORDS = {"http": "route", "screen": "screen", "job": "job", "worker": "queue"}


def plural(count, word):
    return f"{count} {word}" + ("" if count == 1 else "s")


def reasons(info, kinds, certain=True):
    """Say in words what the risk score counts, strongest signal first."""
    found = []
    if info["contract_changed"]:
        added = info["change_kind"] == "added"
        found.append("new entry point" if added else "contract changed")
    if kinds:
        found.append(
            ("reaches " if certain else "may reach ")
            + ", ".join(
                plural(kinds[k], word) for k, word in ENTRY_WORDS.items() if kinds[k]
            )
        )
    if len(info["modules_reaching"]) > 1:
        found.append("spans " + plural(len(info["modules_reaching"]), "module"))
    if info["fan_in"]:
        found.append(plural(info["fan_in"], "direct caller"))
    if info["called_through"]:
        found.append("called through " + ", ".join(info["called_through"][:2]))
    if info["call_delta_count"] and info["change_kind"] not in ("added", "removed"):
        found.append(plural(info["call_delta_count"], "changed call"))
    if not info["candidate_test"]:
        found.append(
            "possible test found" if info["possible_test"] else "no test found"
        )
    return found


def analyze(data, left, right):
    architecture(data, left, right)
    changes = data["changes"]
    pairs = moves(left, right, changes)
    details = data["change_details"] = {}
    for k, kind in changes.items():
        if kind == "edited":
            kind = classify(left, right, k)
        info = details[k] = {"change_kind": kind}
        if k in pairs:
            info["change_kind"], info["moved_from"] = pairs[k]
        info["contract_changed"] = info["change_kind"] in (
            "route",
            "signature",
            "signature+body",
            "renamed",
            "removed",
        ) or (info["change_kind"] == "added" and bool(right.routes[k]))
    ordered = []
    for name, index in [("after", right), ("before", left)]:
        side = data[name]
        nodes = side["nodes"]
        parents, callers = defaultdict(set), defaultdict(set)
        for a, b, _, via in side["edges"]:
            parents[b].add(a)
            if via != POSSIBLE:
                callers[b].add(a)
        entries = defaultdict(Counter)
        for e in side["entries"]:
            entries[e["path"][0]][e["kind"]] += 1
        for k, node in nodes.items():
            node["ambiguous_candidates"] = {}
            gaps = Counter(g[0] for g in node["gaps"])
            node["resolution"] = resolution(gaps)
            for kind, line, target in node["gaps"]:
                if kind == "ambiguous":
                    fn = index.symbols[k]
                    candidates = index.resolve(index.units[fn.path], fn, target, line)[
                        0
                    ]
                    node["ambiguous_candidates"][f"{line}:{target}"] = sorted(
                        candidates
                    )
            if k not in details:
                continue
            info = details[k]
            if "risk" not in info:
                reachable = closure(callers, k)
                possible = closure(parents, k)

                def bindings(keys):
                    return sum((entries[r] for r in keys if r in entries), Counter())

                direct = bindings(reachable)
                kinds = direct or bindings(possible)
                count = sum(kinds.values())
                modules = {nodes[r]["module"] for r in reachable}
                tested = any(r in side["test_callers"] for r in reachable)
                maybe_tested = any(r in side["test_callers"] for r in possible)
                fan_in, delta = call_impact(data, index, k)
                through = {
                    caller
                    for base, *_ in index.bases[k]
                    for caller, *_ in index.back.get(base, ())
                    if not index.units[index.symbols[caller].path].test
                }
                score = min(
                    100,
                    (10 if direct else 5) * min(count, 4)
                    + 10 * min(3, len(modules) - 1)
                    + 20 * info["contract_changed"]
                    + (0 if tested else 5 if maybe_tested else 10)
                    + 2 * min(fan_in + len(through), 5)
                    + min(delta * (1 if changes[k] in ("added", "removed") else 2), 10),
                )
                info.update(
                    entries_reaching=count,
                    modules_reaching=sorted(modules),
                    candidate_test=tested,
                    possible_test=maybe_tested and not tested,
                    called_through=sorted(
                        {index.symbols[b].owner for b, *_ in index.bases[k]}
                    ),
                    fan_in=fan_in,
                    call_delta_count=delta,
                    risk=0 if node["test"] else score,
                )
                info["reasons"] = (
                    [] if node["test"] else reasons(info, kinds, bool(direct))
                )
            node.update(change_kind=info["change_kind"], risk=info["risk"])
            if not node["test"] and (name == "after" or k not in right.symbols):
                ordered.append(k)
        counts = side["gap_counts"]
        side["resolution"] = resolution(counts)
    data["risk"] = max((d["risk"] for d in details.values()), default=0)

    def priority(k):
        d = details[k]
        return (
            changes[k] == "removed",
            -d["risk"],
            -d["call_delta_count"],
            -d["fan_in"],
            k,
        )

    data["reading_order"] = sorted(ordered, key=priority)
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
