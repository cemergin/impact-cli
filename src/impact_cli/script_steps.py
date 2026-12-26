"""Read a TypeScript or JavaScript function as steps, including the JSX it renders."""

import re

from .steps import Reader, children, words
from .syntax import field, text

FUNCTIONS = {
    "function_declaration",
    "method_definition",
    "arrow_function",
    "function_expression",
}
INLINE = {"arrow_function", "function_expression"}
ELEMENTS = {"jsx_element", "jsx_self_closing_element"}
HELPERS = set(
    "map filter flatMap reduce find findIndex some every sort forEach flat join trim"
    " toString toLowerCase toUpperCase keys values entries".split()
)


def folded(node):
    if b"\n" not in node.text:
        return None
    if node.type == "statement_block" and node.parent.type in FUNCTIONS:
        return "{ … }".encode()
    if node.type == "jsx_element":
        name = field(field(node, "open_tag") or node.named_children[0], "name")
        return f"<{text(name)}>…</{text(name)}>".encode()


def line_of(node):
    return re.sub(r" >$", ">", words(node, folded).rstrip("; "))


def bare(node):
    while node.type == "parenthesized_expression":
        node = children(node)[0]
    return node


class ScriptReader(Reader):
    read_class_declaration = Reader.unread

    def within(self, index, *nodes):
        """Nest the callbacks and multi-line JSX quoted by a step."""
        with self.inside(index):
            for node in nodes:
                self.embedded(node)

    def embedded(self, node):
        if node.type in INLINE:
            self.read_body(node)
        elif node.type in ELEMENTS:
            if b"\n" in node.text:
                self.read(node)
        elif node.type == "ternary_expression" or is_choice(node):
            self.read(node)
        else:
            for child in children(node):
                self.embedded(child)

    def read_body(self, function):
        body = field(function, "body")
        if body.type == "statement_block":
            for child in children(body):
                self.read(child)
        else:
            self.read(body)

    def read_function_declaration(self, node):
        self.add("function", node, line_of(node))

    def read_arrow_function(self, node):
        self.read_body(node)

    read_function_expression = read_arrow_function

    def read_variable_declarator(self, node):
        value = field(node, "value")
        if value is None:
            return
        if value.type in INLINE:
            self.add("function", node, line_of(node))
        else:
            self.read(value)

    def leave(self, node):
        self.within(self.add("exit", node, line_of(node)), node)

    read_return_statement = read_throw_statement = leave
    read_break_statement = read_continue_statement = leave

    def assign(self, node):
        self.within(self.add("set", node, line_of(node)), node)

    read_assignment_expression = read_augmented_assignment_expression = assign
    read_update_expression = assign

    def read_if_statement(self, node, prefix=""):
        test = bare(field(node, "condition"))
        self.nest(
            "check",
            node,
            f"{prefix}if {words(test)}",
            field(node, "consequence"),
            end=test,
        )
        other = field(node, "alternative")
        if other is None:
            return
        body = children(other)[0]
        if body.type == "if_statement":
            self.read_if_statement(body, "else ")
        else:
            self.nest("check", other, "else", body)

    def read_switch_statement(self, node):
        subject = words(bare(field(node, "value")))
        with self.inside(self.add("check", node, "switch " + subject)):
            labels = []
            for case in children(field(node, "body")):
                value = field(case, "value")
                body = [c for c in children(case) if c != value]
                labels.append("case " + words(value) if value else "default")
                if not body:
                    continue
                stops = body[-1]
                if stops.type == "statement_block" and children(stops):
                    stops = children(stops)[-1]
                self.case(case, ", ".join(labels), body)
                if stops.type in (
                    "break_statement",
                    "return_statement",
                    "throw_statement",
                    "continue_statement",
                ):
                    labels = []

    def case(self, node, line, body):
        first = len(self.steps)
        self.nest("check", node, line, *body)
        # The closing `break` ends the case. It skips nothing.
        last = self.steps[-1]
        if last.text == "break" and last.parent == first:
            self.steps.pop()

    def read_try_statement(self, node):
        self.nest("block", node, "try", field(node, "body"))
        for name in ("handler", "finalizer"):
            part = field(node, name)
            if part:
                line = words(part).split("{")[0].strip()
                self.nest("block", part, line, field(part, "body"))

    def read_loop(self, node):
        body = field(node, "body")
        tail = None
        if node.type == "do_statement":
            tail = "do while " + words(field(node, "condition"))
        self.loop(node, [body], tail)

    read_for_statement = read_for_in_statement = read_loop
    read_while_statement = read_do_statement = read_loop

    def choose(self, node, *arms):
        """Emit checks for a value only when one of its arms does something."""
        first = len(self.steps)
        for line, arm in arms:
            self.nest("check", node, line, arm)
        if len(self.steps) == first + len(arms):
            del self.steps[first:]
        elif self.steps[-1].text == "else":
            self.steps.pop()

    def read_ternary_expression(self, node):
        test = words(bare(field(node, "condition")))
        self.choose(
            node,
            ("if " + test, field(node, "consequence")),
            ("else", field(node, "alternative")),
        )

    def read_binary_expression(self, node):
        left, right = field(node, "left"), field(node, "right")
        test = words(bare(left), folded)
        line = {
            "&&": f"if {test}",
            "||": f"if !({test})",
            "??": f"if {test} == null",
        }.get(text(field(node, "operator")))
        if line is None:
            self.read(left)
            self.read(right)
            return
        first = len(self.steps)
        self.choose(node, (line, right))
        if len(self.steps) == first:
            self.read(left)

    def read_call_expression(self, node):
        index = self.add("call", node, line_of(node))
        self.within(index, node)
        if len(self.steps) == index + 1 and is_helper(node):
            self.steps.pop()

    def read_new_expression(self, node):
        for child in children(node):
            self.embedded(child)

    def read_jsx_element(self, node):
        first = len(self.steps)
        tag = node if node.type == "jsx_self_closing_element" else children(node)[0]
        inner = [c for c in children(node) if c.type in ELEMENTS | {"jsx_expression"}]
        line = line_of(tag if inner and tag is not node else node)
        fragment = tag.type == "jsx_opening_element" and field(tag, "name") is None
        if not fragment:
            self.add("render", node, line, end=tag)
            self.within(first, *children(tag))
        with self.inside(first) if not fragment else self.inside(self.parent):
            if fragment:
                self.depth -= 1
            for child in inner if tag is not node else ():
                self.read(child)

    read_jsx_self_closing_element = read_jsx_element


def is_choice(node):
    return node.type == "binary_expression" and text(field(node, "operator")) in (
        "&&",
        "||",
        "??",
    )


def is_helper(node):
    """True when every call in a chain is a collection helper given only callbacks."""
    while node.type == "call_expression":
        callee = field(node, "function")
        if callee.type != "member_expression":
            return False
        if text(field(callee, "property")) not in HELPERS:
            return False
        if any(c.type not in INLINE for c in children(field(node, "arguments"))):
            return False
        node = field(callee, "object")
        while node.type in ("member_expression", "non_null_expression"):
            node = field(node, "object") or node.named_children[0]
    return True


def read_function(node):
    if node.has_error:
        return None
    body = field(node, "body")
    if body is None:
        return []
    reader = ScriptReader()
    try:
        if body.type == "statement_block":
            reader.read(body)
        else:
            value = bare(body)
            index = reader.add("exit", value, "return " + line_of(value))
            reader.within(index, value)
    except RecursionError:
        return None
    return reader.steps
