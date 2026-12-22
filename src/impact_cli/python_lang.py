import ast
import re
from .type_graph import python_types
from .model import route
from .outline import python_outline


def dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = dotted(node.value)
        return base + "." + node.attr if base else ""
    return ""


def literal(node):
    return (
        node.value
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
        else None
    )


def bind(unit, stmt, owner="", fn=None):
    """Record simple, explicitly typed variables and direct constructor assignments."""
    if isinstance(stmt, ast.AnnAssign):
        targets = [stmt.target]
        cls = dotted(stmt.annotation) or literal(stmt.annotation)
    elif isinstance(stmt, ast.Assign):
        targets = stmt.targets
        cls = None
    else:
        return
    if not cls and isinstance(stmt.value, ast.Call):
        cls = dotted(stmt.value.func)
    if not cls and fn and isinstance(stmt.value, ast.Name):
        cls = fn.types.get(stmt.value.id)
    if not cls:
        return
    for target in targets:
        key = dotted(target)
        if key.startswith(("self.", "cls.")) and owner:
            unit.types[owner, key.split(".", 1)[1]] = cls
        elif isinstance(target, ast.Name):
            if fn:
                fn.types[key] = cls
            else:
                unit.types[owner, key] = cls


def parse_python(unit, data):
    tree = ast.parse(data)
    lines = data.split(b"\n")
    python_types(unit, tree)
    unit.outline = python_outline(tree)
    unit.package = (
        unit.path.removeprefix("src/")
        .removesuffix(".py")
        .replace("/", ".")
        .removesuffix(".__init__")
    )
    prefixes = {}
    for n in tree.body:
        if isinstance(n, ast.ImportFrom):
            for a in n.names:
                unit.imports[a.asname or a.name] = (
                    "." * n.level + (n.module or ""),
                    a.name,
                )
        if isinstance(n, ast.Import):
            for a in n.names:
                unit.imports[a.asname or a.name] = (
                    a.name,
                    "*",
                )
        if isinstance(n, (ast.Assign, ast.AnnAssign)) and isinstance(n.value, ast.Call):
            for kw in n.value.keywords:
                if kw.arg in ("prefix", "url_prefix"):
                    prefixes[
                        dotted(
                            n.target if isinstance(n, ast.AnnAssign) else n.targets[0]
                        )
                    ] = literal(kw.value)

    def visit(body, owner=""):
        for n in body:
            bind(unit, n, owner)
            if isinstance(n, ast.ClassDef):
                visit(n.body, n.name)
                continue
            if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            start = min([n.lineno] + [d.lineno for d in n.decorator_list])
            f = unit.add(owner, n.name, start, n.end_lineno, ast.dump(n).encode())
            decl = lines[n.lineno - 1]
            if match := re.search(rb"\bdef\s+([^\s(\[]+)", decl[n.col_offset :]):
                f.definition = (
                    n.lineno,
                    n.col_offset + match.start(1),
                    n.col_offset + match.end(1),
                    match[1].decode(),
                )
            signature = (
                type(n).__name__,
                ast.dump(n.args),
                ast.dump(n.returns) if n.returns else "",
                [ast.dump(d) for d in n.decorator_list],
            )
            f.fingerprint(
                repr(signature).encode(),
                repr([ast.dump(stmt) for stmt in n.body]).encode(),
                sum(1 for stmt in n.body for _ in ast.walk(stmt)),
            )
            for a in n.args.args + n.args.kwonlyargs + n.args.posonlyargs:
                f.types[a.arg] = dotted(a.annotation)
            for d in n.decorator_list:
                if not isinstance(d, ast.Call):
                    continue
                obj, _, verb = dotted(d.func).rpartition(".")
                path = (
                    literal(d.args[0])
                    if d.args
                    else next(
                        (literal(k.value) for k in d.keywords if k.arg == "path"), None
                    )
                )
                if (
                    verb
                    in (
                        "get",
                        "post",
                        "put",
                        "patch",
                        "delete",
                        "route",
                        "api_route",
                        "head",
                        "options",
                    )
                    and path is not None
                    and prefixes.get(obj, "") is not None
                ):
                    verbs = [verb] if verb not in ("route", "api_route") else ["get"]
                    for kw in d.keywords:
                        if kw.arg == "methods":
                            verbs = [
                                literal(x)
                                for x in getattr(kw.value, "elts", [])
                                if literal(x)
                            ]
                    for v in verbs:
                        f.routes.append(
                            (route(v, prefixes.get(obj, ""), path), d.lineno, "http")
                        )
            for stmt in n.body:
                for c in ast.walk(stmt):
                    bind(unit, c, owner, f)
                    if isinstance(c, ast.Call):
                        target = dotted(c.func)
                        f.calls.append((target, c.lineno))
                        if target:
                            f.call_spans.append(
                                (
                                    target,
                                    c.lineno,
                                    c.func.end_lineno,
                                    c.func.end_col_offset,
                                )
                            )

    visit(tree.body)
