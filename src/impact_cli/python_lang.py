import ast
from .model import route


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
        else ""
    )


def parse_python(unit, data):
    tree = ast.parse(data)
    unit.package = (
        unit.path.removesuffix(".py").replace("/", ".").removesuffix(".__init__")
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
                unit.imports[a.asname or a.name.split(".")[0]] = (
                    a.name if a.asname else a.name.split(".")[0],
                    "*",
                )
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call):
            for kw in n.value.keywords:
                if kw.arg in ("prefix", "url_prefix"):
                    prefixes[dotted(n.targets[0])] = literal(kw.value)

    def visit(body, owner=""):
        for n in body:
            if isinstance(n, ast.ClassDef):
                visit(n.body, n.name)
                continue
            if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            start = min([n.lineno] + [d.lineno for d in n.decorator_list])
            f = unit.add(owner, n.name, start, n.end_lineno, ast.dump(n).encode())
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
                        (literal(k.value) for k in d.keywords if k.arg == "path"), ""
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
                    and path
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
                    if isinstance(c, ast.Assign) and isinstance(c.value, ast.Call):
                        init = dotted(c.value.func)
                        for target in c.targets:
                            key = dotted(target)
                            if key.startswith("self."):
                                unit.types[owner, key[5:]] = f.types.get(
                                    init, init
                                ) or f.types.get(dotted(c.value), "")
                            elif key and init:
                                f.types[key] = init
                    if isinstance(c, ast.Assign) and isinstance(c.value, ast.Name):
                        for target in c.targets:
                            key = dotted(target)
                            if key.startswith("self.") and c.value.id in f.types:
                                unit.types[owner, key[5:]] = f.types[c.value.id]
                    if isinstance(c, ast.Call):
                        target = dotted(c.func)
                        if target:
                            f.calls.append((target, c.lineno))

    visit(tree.body)
