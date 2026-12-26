"""Read a Kotlin function as steps."""

from .kotlin import STANDARD
from .steps import Reader, children, words
from .syntax import SCOPE_FUNCTIONS, kotlin_chain, text

FUNCTIONS = {"function_declaration"}
HELPERS = STANDARD | SCOPE_FUNCTIONS
ASSERTIONS = {"require", "check", "requireNotNull", "checkNotNull"}


def folded(node):
    if node.type == "lambda_literal" and b"\n" in node.text:
        return "{ … }".encode()


class KotlinReader(Reader):
    read_class_declaration = read_object_declaration = Reader.unread
    read_object_literal = read_anonymous_function = Reader.unread

    def read_function_declaration(self, node):
        self.add("function", node, words(node).split("{")[0].strip())

    def read_identifier(self, node):
        # The grammar has no node for `break` and `continue`.
        if text(node) in ("break", "continue"):
            self.add("exit", node, text(node))

    def leave(self, node):
        for child in children(node):
            self.quoted(child, {"check", "exit", "unread"})
        self.add("exit", node, words(node, folded))

    read_return_expression = read_throw_expression = leave

    def read_assignment(self, node):
        for child in children(node)[1:]:
            self.quoted(child, {"check", "exit", "unread"})
        self.add("set", node, words(node, folded))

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

    def read_loop(self, node):
        body = [c for c in children(node) if c.type == "block"] or children(node)[-1:]
        tail = None
        if node.type == "do_while_statement":
            tail = "do while " + words(children(node)[-1])
        self.loop(node, body, tail)

    read_for_statement = read_while_statement = read_do_while_statement = read_loop

    def read_binary_expression(self, node):
        parts = children(node)
        if not any(c.type == "?:" for c in node.children):
            for part in parts:
                self.read(part)
            return
        first = len(self.steps)
        with self.inside(
            self.add("check", node, f"if {words(parts[0], folded)} is null")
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
        line = words(node, folded)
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
    reader = KotlinReader()
    body = next((c for c in children(node) if c.type == "function_body"), None)
    if body is None:
        return []
    value = children(body)[0]
    try:
        if value.type == "block" or value.type == "throw_expression":
            reader.read(value)
        else:
            reader.quoted(value, {"check", "exit", "unread"})
            reader.add("exit", value, "return " + words(value, folded))
    except RecursionError:
        return None
    return reader.steps
