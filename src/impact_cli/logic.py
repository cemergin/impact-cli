"""Read the checks, calls and exits of changed Kotlin functions, before and after.

Steps quote source, so they belong in the offline board and never in impact.json.
"""

from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from functools import lru_cache
import re

from .kotlin import STANDARD
from .overrides import POSSIBLE
from .patches import MAX_FILE_BYTES
from .source import blobs
from .syntax import SCOPE_FUNCTIONS, at, grammar, kotlin_chain, text

HELPERS = STANDARD | SCOPE_FUNCTIONS
ASSERTIONS = {"require", "check", "requireNotNull", "checkNotNull"}
DECLARATIONS = {
    "class_declaration",
    "object_declaration",
    "object_literal",
    "function_declaration",
    "anonymous_function",
}
MAX_TEXT = 600


@dataclass(slots=True)
class Step:
    kind: str
    text: str
    line: int
    last: int
    depth: int
    parent: int


def words(node, fold=False):
    """One line of source without comments. `fold` shortens multi-line lambdas."""
    raw, start, parts = node.text, node.start_byte, []
    done = 0
    stack = [node]
    while stack:
        n = stack.pop()
        comment = "comment" in n.type
        folded = fold and n.type == "lambda_literal" and b"\n" in n.text
        if comment or folded:
            parts += [
                raw[done : n.start_byte - start],
                b" " if comment else b"{ \xe2\x80\xa6 }",
            ]
            done = n.end_byte - start
        else:
            stack.extend(reversed(n.children))
    line = b"".join([*parts, raw[done:]]).decode("utf8", "replace")
    line = re.sub(r"\s+", " ", line).strip()
    line = re.sub(r" (?=\??\.\w)", "", line)
    line = re.sub(r"(?<=[(\[]) | (?=[)\]])|,(?= ?[)\]])", "", line)
    return line


def children(node, *skip):
    return [
        c for c in node.named_children if "comment" not in c.type and c.type not in skip
    ]


class Reader:
    def __init__(self):
        self.steps = []
        self.depth = 0
        self.parent = -1

    def add(self, kind, node, line, end=None):
        last = (end or node).end_point[0] + 1
        self.steps.append(Step(kind, line, at(node), last, self.depth, self.parent))
        return len(self.steps) - 1

    @contextmanager
    def inside(self, index):
        outer = self.depth, self.parent
        self.depth, self.parent = self.depth + 1, index
        yield
        self.depth, self.parent = outer

    def nest(self, kind, node, line, *body, end=None):
        with self.inside(self.add(kind, node, line, end)):
            for n in body:
                self.read(n)

    def quoted(self, node, keep):
        """Read a part whose text is already quoted by its step."""
        first = len(self.steps)
        self.read(node)
        if not any(s.kind in keep or s.depth > self.depth for s in self.steps[first:]):
            del self.steps[first:]

    def condition(self, node):
        first = len(self.steps)
        self.read(node)
        if not any(s.kind == "exit" for s in self.steps[first:]):
            del self.steps[first:]

    def read(self, node):
        if node.type in DECLARATIONS or node.type == "ERROR":
            head = re.split(r"[{=]", words(node))[0].strip()
            self.add("unread", node, head + " { … }")
            return
        handler = getattr(self, "read_" + node.type, None)
        if handler:
            handler(node)
            return
        for child in children(node):
            self.read(child)

    def read_identifier(self, node):
        # The grammar has no node for `break` and `continue`.
        if text(node) in ("break", "continue"):
            self.add("exit", node, text(node))

    def leave(self, node):
        for child in children(node):
            self.quoted(child, {"check", "exit", "unread"})
        self.add("exit", node, words(node, fold=True))

    read_return_expression = read_throw_expression = leave

    def read_assignment(self, node):
        for child in children(node)[1:]:
            self.quoted(child, {"check", "exit", "unread"})
        self.add("set", node, words(node, fold=True))

    def read_if_expression(self, node, prefix=""):
        part, parts = "", {}
        for child in node.children:
            if not child.is_named:
                part = {"(": "if", ")": "then", "else": "else"}.get(child.type, part)
            elif "comment" not in child.type:
                parts.setdefault(part, child)
        self.condition(parts["if"])
        body = [parts["then"]] if "then" in parts else []
        line = f"{prefix}if {words(parts['if'])}"
        self.nest("check", node, line, *body, end=parts["if"])
        other = parts.get("else")
        if other is None:
            return
        if other.type == "if_expression":
            self.read_if_expression(other, "else ")
        else:
            self.nest("check", other, "else", other)

    def read_when_expression(self, node):
        subject = next((c for c in children(node) if c.type == "when_subject"), None)
        line = "when"
        if subject:
            self.condition(subject)
            line += " " + words(subject)[1:-1].strip()
        with self.inside(self.add("check", node, line)):
            for entry in children(node):
                if entry.type == "when_entry":
                    self.when_entry(entry)

    def when_entry(self, entry):
        arrow = next(i for i, c in enumerate(entry.children) if c.type == "->")
        tests = [words(c) for c in entry.children[:arrow] if c.is_named]
        body = [c for c in entry.children[arrow + 1 :] if c.is_named]
        self.nest("check", entry, ", ".join(tests) or "else", *body)

    def read_try_expression(self, node):
        blocks = {"block": "try", "catch_block": "", "finally_block": "finally"}
        for child in children(node):
            if child.type not in blocks:
                continue
            line = blocks[child.type] or words(child).split("{")[0].strip()
            body = [child] if child.type == "block" else children(child)[-1:]
            self.nest("block", child, line, *body)

    def loop(self, node):
        body = [c for c in children(node) if c.type == "block"] or children(node)[-1:]
        for child in children(node):
            if child not in body:
                self.condition(child)
        head = node.text[: body[0].start_byte - node.start_byte].decode(
            "utf8", "replace"
        )
        if node.type == "do_while_statement":
            head = "do while " + words(children(node)[-1])
        self.nest("loop", node, re.sub(r"\s+", " ", head).strip(), *body)

    read_for_statement = read_while_statement = read_do_while_statement = loop

    def read_binary_expression(self, node):
        parts = children(node)
        if not any(c.type == "?:" for c in node.children):
            for part in parts:
                self.read(part)
            return
        first = len(self.steps)
        with self.inside(
            self.add("check", node, f"if {words(parts[0], True)} is null")
        ):
            self.read(parts[-1])
        fallback = self.steps[first:]
        del self.steps[first:]
        if len(fallback) == 1:
            self.read(parts[0])
            return
        self.quoted(parts[0], {"check", "exit", "unread"})
        moved = len(self.steps) - first
        for step in fallback[1:]:
            step.parent += moved
        self.steps += fallback

    def read_call_expression(self, node):
        links = list(chain(node))
        origin = links[0][0]
        if origin is not None:
            self.quoted(origin, {"check", "exit", "unread"})
        name = links[-1][1]
        for _, _, values, _ in links:
            for value in values:
                self.quoted(value, {"check", "exit", "unread"})
        line = words(node, fold=True)
        if kotlin_chain(node.named_children[0]):
            line = line.lstrip("!-")
        kind = "check" if len(links) == 1 and name in ASSERTIONS else "call"
        if kind == "check":
            line = f"{name}({words(links[0][2][0])})" if links[0][2] else line
        elif len(links) == 1 and name == "error":
            kind = "exit"
        index = self.add(kind, node, line)
        with self.inside(index):
            for _, _, _, lambdas in links:
                for block in lambdas if kind == "call" else ():
                    for child in children(block, "lambda_parameters"):
                        self.read(child)
        quiet = all(is_helper(called, values) for _, called, values, _ in links)
        if kind == "call" and quiet and len(self.steps) == index + 1:
            self.steps.pop()


def is_helper(name, values):
    """Collection helpers and constructors say little. `repo.find(id)` still counts."""
    return name[:1].isupper() or name in HELPERS and not values


def chain(node):
    """Each call in `a.b(x).c { }`, first to last, as origin, name, arguments, lambdas."""
    links = []
    while node is not None and node.type == "call_expression":
        callee, *rest = children(node)
        if callee.type == "call_expression" and not any(
            c.type == "value_arguments" for c in rest
        ):
            # `f(x) { }` parses as a call of `f(x)`.
            callee, *inner = children(callee)
            rest = inner + rest
        values, lambdas = [], []
        for part in rest:
            for value in children(part) if part.type == "value_arguments" else [part]:
                blocks = [c for c in children(value) if c.type == "lambda_literal"]
                lambdas += blocks
                if not blocks:
                    values.append(value)
        origin, name = None, text(callee)
        if callee.type == "navigation_expression":
            origin, name = callee.named_children[0], text(callee.named_children[-1])
        while origin is not None and origin.type == "navigation_expression":
            origin = origin.named_children[0]
        links.append((origin, name, values, lambdas))
        node = origin
    return reversed(links)


def read_function(node):
    if node.has_error:
        return None
    reader = Reader()
    body = next((c for c in children(node) if c.type == "function_body"), None)
    if body is None:
        return []
    value = children(body)[0]
    try:
        if value.type == "block" or value.type == "throw_expression":
            reader.read(value)
        else:
            reader.quoted(value, {"check", "exit", "unread"})
            reader.add("exit", value, "return " + words(value, fold=True))
    except RecursionError:
        return None
    return reader.steps


@lru_cache(256)
def read_functions(data):
    """Steps of each function by the line it starts on. None means it cannot be read."""
    result = {}
    stack = [grammar("kotlin")[0].parse(data).root_node]
    while stack:
        node = stack.pop()
        if node.type == "function_declaration":
            result[at(node)] = read_function(node)
        stack.extend(reversed(node.named_children))
    return result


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
        add(i, label(i)[0] if steps[i].kind == "check" else steps[i].text)
    return found


def is_when(step):
    return step.kind == "check" and re.match(r"when\b", step.text) is not None


def compare_steps(old, new):
    """Align two readings as (state, before, after), keeping both in source order."""
    pairs = align(old, new)
    lost = {id(a) for _, a, b in pairs if b is None}
    gained = {id(b) for _, a, b in pairs if a is None}
    spare = {}
    for step in new:
        if id(step) in gained and step.kind in ("call", "set", "check"):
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
    parsed = {
        path: [read_functions(raw) if raw else {} for raw in pair]
        for path, pair in sources.items()
        if path.endswith((".kt", ".kts"))
    }
    replaced = replacements(data, sources)
    result = {}
    for key, kind in data["changes"].items():
        if kind == "relinked":
            continue
        origin = data["change_details"][key].get("moved_from", replaced.get(key, key))
        nodes = data["before"]["nodes"].get(origin), data["after"]["nodes"].get(key)
        known = [n for n in nodes if n]
        if any(n["test"] or n["path"] not in parsed for n in known):
            continue
        sides = [
            parsed[n["path"]][i].get(n["line"]) if n else []
            for i, n in enumerate(nodes)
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
            steps = read_functions(sources[a["path"]][i]).get(a["line"])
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


def kotlin_sources(repo, trees, local, data):
    """Both versions of each Kotlin file in the review."""
    paths = {
        n["path"]
        for side in ("before", "after")
        for n in data[side]["nodes"].values()
        if not n["test"] and n["path"].endswith((".kt", ".kts"))
    }
    oids = {tree[p] for tree in trees for p in paths if p in tree}
    stored = dict(blobs(repo, sorted(o for o in oids if not o.startswith("local-"))))

    def source(tree, path):
        oid = tree.get(path, "")
        raw = local.get(path, b"") if oid.startswith("local-") else stored.get(oid, b"")
        return raw if len(raw) <= MAX_FILE_BYTES else b""

    return {p: tuple(source(tree, p) for tree in trees) for p in sorted(paths)}
