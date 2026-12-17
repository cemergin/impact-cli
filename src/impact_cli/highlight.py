"""Local-only token colors for the lines present in a Git patch."""

from collections import defaultdict
from io import StringIO
from keyword import iskeyword
import tokenize

from .syntax import grammar

# Use a fixed subset across Python versions for stable soft-keyword colors.
LITERALS = {
    "True",
    "False",
    "None",
    "true",
    "false",
    "null",
    "undefined",
    "this",
    "self",
    "super",
}
STRINGS = {
    "string",
    "template_string",
    "string_literal",
    "character_literal",
    "multiline_string_literal",
    "regex",
}
NUMBERS = {
    "number",
    "number_literal",
    "integer_literal",
    "real_literal",
    "long_literal",
    "hex_literal",
    "bin_literal",
}
MAX_SPANS = 100_000


def python_tokens(raw):
    source = raw.decode()
    lines = source.split("\n")
    offsets = {}

    def point(pos):
        line, col = pos
        text = lines[line - 1]
        if text.isascii():
            return line, col
        if line not in offsets:
            positions = [0]
            for ch in text:
                positions.append(positions[-1] + len(ch.encode()))
            offsets[line] = positions
        return line, offsets[line][col]

    pending = None
    for token in tokenize.generate_tokens(StringIO(source).readline):
        if pending:
            yield (
                point(pending.start),
                point(pending.end),
                "fn"
                if token.string == "("
                else "type"
                if pending.string[:1].isupper()
                else "",
            )
            pending = None
        kind = {
            tokenize.NUMBER: "num",
            tokenize.STRING: "str",
            tokenize.COMMENT: "comment",
        }.get(token.type)
        if token.type == tokenize.NAME:
            if token.string in LITERALS:
                kind = "literal"
            elif iskeyword(token.string):
                kind = "kw"
            else:
                pending = token
        if kind:
            yield point(token.start), point(token.end), kind


def tree_tokens(raw, lang):
    parser, _ = grammar(lang)
    stack = [parser.parse(raw).root_node]
    while stack:
        node = stack.pop()
        t = node.type
        if "comment" in t:
            kind = "comment"
        elif t in STRINGS:
            kind = "str"
        elif t == "predefined_type":
            kind = "type"
        elif t in NUMBERS:
            kind = "num"
        elif node.child_count:
            stack.extend(reversed(node.children))
            continue
        elif t in LITERALS:
            kind = "literal"
        elif not node.is_named and t.isalpha():
            kind = "kw"
        elif (
            t in ("type_identifier", "predefined_type")
            or t.endswith("identifier")
            and raw[node.start_byte : node.start_byte + 1].isupper()
        ):
            kind = "type"
        elif t.endswith("identifier"):
            parent = node.parent
            if (
                parent
                and parent.type in ("member_expression", "navigation_expression")
                and parent.end_byte == node.end_byte
            ):
                parent = parent.parent
            if (
                parent is None
                or parent.type
                not in (
                    "call_expression",
                    "function_declaration",
                    "method_definition",
                    "function_expression",
                )
                or parent.type == "call_expression"
                and parent.named_children[0].end_byte != node.end_byte
            ):
                continue
            kind = "fn"
        else:
            continue
        a, b = node.start_point, node.end_point
        yield (a[0] + 1, a[1]), (b[0] + 1, b[1]), kind


def colors(raw, lang, wanted):
    if not raw or not wanted:
        return {}
    tokens = python_tokens(raw) if lang == "python" else tree_tokens(raw, lang)
    result = defaultdict(list)
    lines = raw.split(b"\n")
    size = 0
    try:
        for (a, start), (b, end), kind in tokens:
            if not kind:
                continue
            for line in range(a, b + 1):
                if line not in wanted:
                    continue
                first = start if line == a else 0
                last = end if line == b else len(lines[line - 1])
                if first < last:
                    result[line].append((first, last, kind))
                    size += 1
                    if size >= MAX_SPANS:
                        return {}
    except (
        IndentationError,
        tokenize.TokenError,
        SyntaxError,
        UnicodeError,
        ValueError,
        IndexError,
    ):
        # Incomplete or malformed edits must still be readable.
        return {}
    return dict(result)


def highlight(path, pair, hunks):
    from .source import LANG

    lang = "tsx" if path.endswith(".tsx") else LANG.get("." + path.rsplit(".", 1)[-1])
    if not lang or not hunks:
        return {}
    removed, current = set(), set()
    for a, b, rows in hunks:
        for row in rows:
            if row.startswith("-"):
                removed.add(a)
            else:
                current.add(b)
                b += 1
            if not row.startswith("+"):
                a += 1
    return {
        "before": colors(pair[0], lang, removed),
        "after": colors(pair[1], lang, current),
    }
