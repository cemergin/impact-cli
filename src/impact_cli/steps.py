"""Shared parts of reading a function as a list of steps. Each language has a reader."""

from contextlib import contextmanager
from dataclasses import dataclass
import re

from .syntax import at


@dataclass(slots=True)
class Step:
    kind: str
    text: str
    line: int
    last: int
    depth: int
    parent: int


def words(node, fold=None):
    """One line of source without comments. `fold` may shorten a node inside it."""
    raw, start, parts = node.text, node.start_byte, []
    done = 0
    stack = [node]
    while stack:
        n = stack.pop()
        short = b" " if "comment" in n.type else fold(n) if fold else None
        if short is None:
            stack.extend(reversed(n.children))
            continue
        parts += [raw[done : n.start_byte - start], short]
        done = n.end_byte - start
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
        handler = getattr(self, "read_" + node.type, None)
        if handler:
            handler(node)
            return
        for child in children(node):
            self.read(child)

    def unread(self, node):
        head = re.split(r"[{=]", words(node))[0].strip()
        self.add("unread", node, head + " { … }")

    read_ERROR = unread

    def loop(self, node, body, tail=None):
        for child in children(node):
            if child not in body:
                self.condition(child)
        head = node.text[: body[0].start_byte - node.start_byte]
        line = re.sub(r"\s+", " ", head.decode("utf8", "replace")).strip()
        self.nest("loop", node, tail or line, *body)
