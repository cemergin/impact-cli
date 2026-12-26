"""Compare the checks, calls and exits of changed functions, before and after.

Steps quote source, so they belong in the offline board and never in impact.json.
"""

from collections import defaultdict
from dataclasses import replace
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import PurePosixPath
import re

from . import kotlin_steps, script_steps
from .overrides import POSSIBLE
from .patches import MAX_FILE_BYTES
from .source import LANG, blobs
from .syntax import at, grammar, js_grammar

MAX_TEXT = 600


def language(path):
    """The grammar for a file whose logic can be read, else None."""
    lang = LANG.get(PurePosixPath(path).suffix)
    if lang in (None, "python"):
        return None
    return lang if lang == "kotlin" else js_grammar(path)


@lru_cache(256)
def read_functions(data, lang="kotlin"):
    """Steps of each function by its first and last line. None means unreadable."""
    reader = kotlin_steps if lang == "kotlin" else script_steps
    result = {}
    stack = [grammar(lang)[0].parse(data).root_node]
    while stack:
        node = stack.pop()
        if node.type in reader.FUNCTIONS:
            span = at(node), node.end_point[0] + 1
            result.setdefault(span, reader.read_function(node))
        stack.extend(reversed(node.named_children))
    return result


def steps_of(node, raw):
    """Steps of one report node. None when its source cannot be read."""
    if not raw:
        return None
    found = read_functions(raw, language(node["path"]))
    return found.get((node["line"], node["last"]))


def checks_before(steps, line, name):
    """Checks in one function that decide whether the call to `name` is reached.

    None means the call was not found. An empty list means no check was found.
    """
    called = re.compile(rf"\b{re.escape(name)}\b")
    sites = [
        i
        for i, s in enumerate(steps)
        if s.line <= line <= s.last and called.search(s.text)
    ]
    if not sites:
        return None
    at_step = min(sites, key=lambda i: (steps[i].last - steps[i].line, -i))
    below = defaultdict(list)
    for i, step in enumerate(steps):
        below[step.parent].append(i)
    found = []

    def add(i, line):
        found.append(replace(steps[i], text=line, depth=0, parent=-1))

    def label(i):
        """Name the whole choice, as in `if a → else if b → else`."""
        siblings = below[steps[i].parent]
        parts = [steps[i].text]
        k = siblings.index(i)
        while steps[siblings[k]].text.startswith("else") and k:
            k -= 1
            if steps[siblings[k]].kind == "check":
                parts.insert(0, steps[siblings[k]].text)
        parent = steps[i].parent
        if parent >= 0 and is_when(steps[parent]):
            parts = [steps[parent].text, steps[i].text]
        return " → ".join(parts), siblings[k]

    def passed(i):
        step = steps[i]
        inner = below[i]
        if step.kind == "block" and step.text == "try" or is_when(step):
            for child in inner:
                passed(child)
        elif (
            step.kind == "check" and not inner and re.match("require|check", step.text)
        ):
            add(i, step.text)
        elif step.kind == "check" and inner and steps[inner[-1]].kind == "exit":
            add(i, label(i)[0] + " → " + steps[inner[-1]].text)

    path = [at_step]
    while steps[path[0]].parent >= 0:
        path.insert(0, steps[path[0]].parent)
    for i in path:
        parent = steps[i].parent
        first = i
        if steps[i].kind == "check":
            first = label(i)[1]
        if parent < 0 or not is_when(steps[parent]):
            for sibling in below[parent]:
                if sibling < first:
                    passed(sibling)
        if i == at_step or is_when(steps[i]) or steps[i].text in ("try", "finally"):
            continue
        if steps[i].kind in ("exit", "render", "set"):
            continue
        add(i, label(i)[0] if steps[i].kind == "check" else steps[i].text)
    return found


def is_when(step):
    return step.kind == "check" and re.match(r"(when|switch)\b", step.text) is not None


def compare_steps(old, new):
    """Align two readings as (state, before, after), keeping both in source order."""
    pairs = align(old, new)
    lost = {id(a) for _, a, b in pairs if b is None}
    gained = {id(b) for _, a, b in pairs if a is None}
    spare = {}
    for step in new:
        if id(step) in gained and step.kind in ("call", "set", "check", "render"):
            spare.setdefault((step.kind, step.text), []).append(id(step))
    moved = set()
    for step in old:
        matches = spare.get((step.kind, step.text))
        if id(step) in lost and matches:
            moved |= {id(step), matches.pop(0)}
    return [
        ("moved" if id(a or b) in moved and not (a and b) else state, a, b)
        for state, a, b in pairs
    ]


def align(old, new):
    def keys(steps):
        # `return false` under one check is not the same exit under another.
        return [
            (s.kind, s.text)
            + ((steps[s.parent].text if s.parent >= 0 else "",) * (s.kind == "exit"))
            for s in steps
        ]

    pairs, partner = [], {-1: -1}
    matcher = SequenceMatcher(None, keys(old), keys(new), autojunk=False)
    for kind, i, i2, j, j2 in matcher.get_opcodes():
        if kind == "equal":
            for a, b in zip(range(i, i2), range(j, j2)):
                partner[a] = b
                pairs.append(("same", old[a], new[b]))
            continue
        for a in range(i, i2):
            match = next(
                (b for b in range(j, j2) if similar(old[a], new[b], partner)), None
            )
            if match is None:
                pairs.append(("removed", old[a], None))
                continue
            pairs += [("added", None, step) for step in new[j:match]]
            partner[a] = match
            state = "same" if old[a].text == new[match].text else "edited"
            pairs.append((state, old[a], new[match]))
            j = match + 1
        pairs += [("added", None, step) for step in new[j:j2]]
    return pairs


def similar(a, b, partner):
    if a.kind != b.kind:
        return False
    if a.kind == "exit":
        return partner.get(a.parent) == b.parent
    if a.kind in ("call", "set"):
        return re.split(r"[({=]", a.text)[0] == re.split(r"[({=]", b.text)[0]
    if a.kind == "render":
        return re.match(r"<[\w.]*", a.text)[0] == re.match(r"<[\w.]*", b.text)[0]
    return SequenceMatcher(None, a.text, b.text).ratio() > 0.5


def short(step):
    if step is None:
        return None
    line = step.text
    if len(line) > MAX_TEXT:
        line = line[:MAX_TEXT] + "…"
    return {"kind": step.kind, "text": line, "line": step.line, "depth": step.depth}


def replacements(data, sources):
    """Added functions that took the place of a removed one, by symbol key.

    Same file, class and closing line, with a rewritten first line.
    """
    spots = defaultdict(lambda: ([], []))
    for key, kind in data["changes"].items():
        i = {"removed": 0, "added": 1}.get(kind)
        if i is None or "moved_from" in data["change_details"][key]:
            continue
        node = data[("before", "after")[i]]["nodes"].get(key)
        if node and not node["test"] and node["path"] in sources:
            owner = node["label"].rpartition(".")[0]
            spots[node["path"], owner][i].append((key, node))
    result = {}
    for (path, _), (gone, come) in spots.items():
        if not gone or not come:
            continue
        lines = [raw.split(b"\n") for raw in sources[path]]
        kept = {}
        for a, b, size in SequenceMatcher(None, *lines).get_matching_blocks():
            kept.update((a + n + 1, b + n + 1) for n in range(size))
        ends = {node["last"]: key for key, node in come}
        for key, node in gone:
            match = ends.get(kept.get(node["last"]))
            if match and node["line"] not in kept:
                result[match] = key
    return result


def logic(data, sources):
    """Rows for every changed production function in `sources`, by symbol key."""
    replaced = replacements(data, sources)
    result = {}
    for key, kind in data["changes"].items():
        if kind == "relinked":
            continue
        origin = data["change_details"][key].get("moved_from", replaced.get(key, key))
        nodes = data["before"]["nodes"].get(origin), data["after"]["nodes"].get(key)
        known = [n for n in nodes if n]
        if any(
            n["test"] or n["path"] not in sources or not language(n["path"])
            for n in known
        ):
            continue
        sides = [
            steps_of(n, sources[n["path"]][i]) if n else [] for i, n in enumerate(nodes)
        ]
        if None in sides:
            result[key] = {"unread": True}
            continue
        result[key] = {
            "rows": [[s, short(a), short(b)] for s, a, b in compare_steps(*sides)]
        }
        if key in replaced:
            result[key]["was"] = nodes[0]["label"].rsplit(".", 1)[-1]
    return result


def hop_checks(data, sources):
    """For each call on a path to a change, the checks in front of it, compared."""
    sides = {}
    for i, side in enumerate(("before", "after")):
        nodes, calls = data[side]["nodes"], sides.setdefault(side, {})
        for caller, target, line, via in data[side]["edges"]:
            a, b = nodes.get(caller), nodes.get(target)
            if not a or not b or a["test"] or a["path"] not in sources:
                continue
            # A possible link joins a method to its override. It is not a call.
            if via == POSSIBLE or (caller, target) in calls:
                continue
            steps = steps_of(a, sources[a["path"]][i])
            name = b["label"].rsplit(".", 1)[-1]
            calls[caller, target] = (
                None if steps is None else checks_before(steps, line, name)
            )
    result = {}
    for caller, target in sorted(sides["before"].keys() | sides["after"].keys()):
        versions = [sides[s].get((caller, target), ()) for s in ("before", "after")]
        hop = result.setdefault(caller, {})[target] = {}
        if None in versions:
            hop["unread"] = True
            continue
        alone = [s for s in ("before", "after") if (caller, target) not in sides[s]]
        rows = compare_steps(*map(list, versions))
        if alone:
            hop["only"] = "after" if alone == ["before"] else "before"
            rows = [("same", a or b, a or b) for _, a, b in rows]
        hop["rows"] = [[s, short(a), short(b)] for s, a, b in rows]
    return result


def readable_sources(repo, trees, local, data):
    """Both versions of each file in the review whose logic can be read."""
    paths = {
        n["path"]
        for side in ("before", "after")
        for n in data[side]["nodes"].values()
        if not n["test"] and language(n["path"])
    }
    oids = {tree[p] for tree in trees for p in paths if p in tree}
    stored = dict(blobs(repo, sorted(o for o in oids if not o.startswith("local-"))))

    def source(tree, path):
        oid = tree.get(path, "")
        raw = local.get(path, b"") if oid.startswith("local-") else stored.get(oid, b"")
        return raw if len(raw) <= MAX_FILE_BYTES else b""

    return {p: tuple(source(tree, p) for tree in trees) for p in sorted(paths)}
