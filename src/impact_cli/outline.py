"""Describe edits that fall outside methods, such as constants and config."""

import ast
import hashlib
from pathlib import PurePosixPath

from .model import LANG

IMPORTS = "imports"
SETUP = "setup code"
COMMENTS = "Comments or formatting only"
OTHER = "Other edits outside methods"
WHOLE = ""
CONTAINERS = {
    "export_statement",
    "lexical_declaration",
    "variable_declaration",
    "class_body",
    "enum_class_body",
    "companion_object",
    "import_list",
}
TYPES = {
    "class_declaration",
    "abstract_class_declaration",
    "interface_declaration",
    "enum_declaration",
    "object_declaration",
}
KINDS = {
    "Documentation": {".md", ".mdx", ".rst", ".txt", ".adoc"},
    "Configuration": {
        ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".properties",
        ".xml", ".env", ".lock", ".gradle", ".kts",
    },
    "Database": {".sql", ".prisma"},
    "Styles or markup": {".css", ".scss", ".less", ".html", ".svg"},
    "Image or font": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".ttf", ".woff", ".woff2"},
}  # fmt: skip


def seal(parts):
    return {
        name: hashlib.sha256(b"\x00".join(found)).hexdigest()
        for name, found in parts.items()
    }


def leaves(root, data, skip):
    stack = [root]
    while stack:
        n = stack.pop()
        if n.id in skip or "comment" in n.type:
            continue
        if n.child_count:
            stack.extend(reversed(n.children))
        elif n.end_byte > n.start_byte:
            yield data[n.start_byte : n.end_byte]


def tree_name(n):
    named = n.child_by_field_name("name")
    if named is None:
        holder = next(
            (c for c in n.named_children if c.type == "variable_declaration"), n
        )
        named = next(
            (c for c in holder.named_children if c.type.endswith("identifier")), None
        )
    name = named.text.decode(errors="replace") if named else ""
    return name if name.replace("$", "_").removeprefix("#").isidentifier() else ""


def tree_outline(root, data, functions):
    parts = {WHOLE: list(leaves(root, data, ()))}

    def add(name, n, skip=()):
        parts.setdefault(name, []).extend(leaves(n, data, {*functions, *skip}))

    def visit(node, owner):
        for n in node.named_children:
            value = n.child_by_field_name("value")
            if "comment" in n.type or n.id in functions:
                continue
            if value is not None and value.id in functions:
                continue
            if n.type.startswith("import") and n.type != "import_list":
                add(IMPORTS, n)
            elif n.type in CONTAINERS and (n.type != "export_statement" or nested(n)):
                visit(n, owner)
            elif n.type in TYPES:
                body = next((c for c in n.named_children if c.type in CONTAINERS), None)
                name = owner + tree_name(n)
                add(name, n, [body.id] if body else [])
                if body:
                    visit(body, name + ".")
            elif n.type.startswith(("export", "package")):
                add("exports" if n.type.startswith("export") else "package", n)
            else:
                named = n.type.endswith(
                    ("_declaration", "_declarator", "_definition", "_entry")
                )
                label = tree_name(n) if named else ""
                add(owner + label if label else SETUP, n)

    def nested(n):
        return n.child_by_field_name("declaration") is not None

    visit(root, "")
    return seal(parts)


def python_outline(tree):
    parts = {WHOLE: [ast.dump(tree).encode()]}

    def visit(body, owner):
        for i, n in enumerate(body):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if isinstance(n, ast.ClassDef):
                header = [*n.bases, *n.keywords, *n.decorator_list]
                names = [owner + n.name]
                content = "".join(map(ast.dump, header))
                visit(n.body, owner + n.name + ".")
            elif isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant):
                continue
            else:
                targets = getattr(n, "targets", None) or [getattr(n, "target", None)]
                names = [owner + t.id for t in targets if isinstance(t, ast.Name)]
                if isinstance(n, (ast.Import, ast.ImportFrom)):
                    names = [IMPORTS]
                content = ast.dump(n)
            for name in names or [SETUP]:
                parts.setdefault(name, []).append(content.encode())

    visit(tree.body, "")
    return seal(parts)


def file_kind(path):
    name = PurePosixPath(path)
    suffix = name.suffix.lower()
    if suffix in LANG:
        return "Source file skipped by Impact"
    for label, suffixes in KINDS.items():
        if suffix in suffixes:
            return label
    if name.name.startswith((".", "Dockerfile", "Makefile")):
        return "Configuration"
    return "Not analyzed"


def file_note(path, before, after, mapped):
    if before is None and after is None:
        return file_kind(path)
    if any(unit and unit.bad for unit in (before, after)):
        return "" if mapped else "Parse issue"
    a = before.outline if before else {}
    b = after.outline if after else {}
    names = sorted(k for k in (a.keys() | b.keys()) - {WHOLE} if a.get(k) != b.get(k))
    if mapped or (len(names) > 1 and IMPORTS in names):
        names = [n for n in names if n != IMPORTS]
    if not names:
        if mapped or not (before and after):
            return ""
        return COMMENTS if a.get(WHOLE) == b.get(WHOLE) else OTHER
    more = len(names) - 3
    return "Changes " + ", ".join(names[:3]) + (f" and {more} more" if more > 0 else "")


def file_notes(old, new, changed, mapped):
    notes = {
        p: file_note(p, old.get(p), new.get(p), p in mapped) for p in sorted(changed)
    }
    return {p: note for p, note in notes.items() if note}
