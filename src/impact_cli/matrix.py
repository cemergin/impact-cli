"""Project saved evidence into a compact production review, independently per side."""

from collections import defaultdict
import json
from pathlib import Path
from .overrides import POSSIBLE


def _walk(graph, parents, key, *, allow_overrides):
    following = {key: None}
    pending = [key]
    tests = set()
    for dest in pending:
        tests.update(graph.get("test_callers", {}).get(dest, ()))
        for caller, (_, via) in parents[dest].items():
            if via == POSSIBLE and not allow_overrides:
                continue
            if caller not in following:
                following[caller] = dest
                pending.append(caller)
    return following, tests


def evidence(data, side, *, witnesses=True):
    graph = data[side]
    nodes = graph["nodes"]
    parents = defaultdict(dict)
    for caller, callee, line, via, *_ in sorted(graph["edges"]):
        if not nodes[caller].get("test"):
            if caller not in parents[callee] or parents[callee][caller][1] == POSSIBLE:
                parents[callee][caller] = (line, via)

    types = data.get("type_graph", {})
    links = types.get(side, {})
    declarations = links.get("nodes", {})
    refs = defaultdict(list)
    for src, dst, kind, line, *_ in links.get("edges", []):
        origin = declarations[src]
        if not origin["test"]:
            refs[dst].append([origin["name"], origin["path"], line, kind])

    # One shortest witness per binding. Crossing another changed method is valid.
    order = data.get("reading_order", [])
    for key in [*order, *sorted(data["changes"].keys() - set(order))]:
        node = nodes.get(key)
        if not node or node.get("test"):
            continue
        direct, linked_tests = _walk(graph, parents, key, allow_overrides=False)
        full, tests = _walk(graph, parents, key, allow_overrides=True)
        paths = []
        possible = []
        for i, entry in enumerate(graph["entries"]):
            cursor = entry["path"][0]
            if cursor not in full:
                continue
            following = direct if cursor in direct else full
            if cursor not in direct:
                possible.append(i)
            steps = []
            while witnesses and cursor != key:
                target = following[cursor]
                line, via = parents[target][cursor]
                steps.append([nodes[cursor]["label"], nodes[cursor]["path"], line, via])
                cursor = target
            paths.append([i, steps])
        owner = node["path"] + "#" + node["label"].rpartition(".")[0]
        yield dict(
            key=key,
            label=node["label"],
            path=node["path"],
            line=node["line"],
            change=data["changes"][key],
            paths=paths,
            possible=possible,
            tests=sorted(linked_tests),
            possible_tests=sorted(tests - linked_tests),
            gaps=node.get("gaps", []),
            owner=declarations.get(owner, {}).get("name"),
            refs=refs.get(owner, []),
        )

    missing = set(data.get("unmapped", []))
    for key, change in sorted(types.get("changes", {}).items()):
        decl = declarations.get(key)
        if decl and decl["path"] in missing:
            yield dict(
                key=key,
                label=decl["name"],
                path=decl["path"],
                line=decl["line"],
                change=change,
                type=decl["kind"],
                test=decl["test"],
                refs=refs[key],
            )


def unmapped_files(data):
    types = data.get("type_graph", {})
    mapped = {
        types[side]["nodes"][key]["path"]
        for key in types.get("changes", {})
        for side in ("before", "after")
        if key in types[side]["nodes"]
    }
    return sorted(set(data.get("unmapped", [])) - mapped)


def rows(data, side):
    entries = data[side]["entries"]
    yield dict(side=side, bindings=len(entries), frontier=data[side].get("frontier", 0))
    for path in unmapped_files(data):
        yield {"unmapped": path}
    for row in evidence(data, side, witnesses=False):
        if "type" in row:
            yield dict(
                type_only=row["key"],
                change=row["change"],
                test=row["test"],
                references=len(row["refs"]),
            )
            continue
        yield dict(
            symbol=row["key"],
            bindings=[i for i, _ in row["paths"]],
            possible_bindings=row["possible"],
            tests=len(row["tests"]),
            possible_tests=len(row["possible_tests"]),
            gaps=len(row["gaps"]),
            owner_references=len(row["refs"]),
        )
    for i, entry in enumerate(entries):
        yield dict(
            binding=i,
            kind=entry.get("kind"),
            name=entry["name"],
            handler=entry["path"][0],
        )


def html(data):
    model = dict(
        title=data.get("pr_title") or "Change review",
        base=data["base"],
        head=data["head"],
        files=unmapped_files(data),
    )
    for side in ("before", "after"):
        graph = data[side]
        model[side] = dict(
            entries=[[e.get("kind"), e["name"]] for e in graph["entries"]],
            rows=list(evidence(data, side)),
            frontier=graph.get("frontier", 0),
            issues=sorted(
                set(graph.get("parse_issues", [])) & set(data["changed_files"])
            ),
        )
    payload = json.dumps(model, separators=(",", ":"), sort_keys=True).replace(
        "<", "\\u003c"
    )
    return (
        Path(__file__)
        .with_name("matrix.html")
        .read_text(encoding="utf8")
        .replace("/*DATA*/", payload)
        .encode()
    )
