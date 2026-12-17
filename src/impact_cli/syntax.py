"""Parse application source without loading or executing it."""

import re
from functools import lru_cache
from tree_sitter import Language, Parser, Query, QueryCursor
import tree_sitter_javascript
import tree_sitter_kotlin
import tree_sitter_typescript
from .model import Unit, route
from .python_lang import parse_python


@lru_cache
def grammar(lang):
    language = Language(
        {
            "kotlin": tree_sitter_kotlin.language,
            "typescript": tree_sitter_typescript.language_typescript,
            "tsx": tree_sitter_typescript.language_tsx,
            "javascript": tree_sitter_javascript.language,
        }[lang]()
    )
    queries = ["call_expression", "class_declaration", "function_declaration"]
    if lang == "kotlin":
        queries += [
            "import",
            "package_header",
            "class_parameter",
            "parameter",
            "property_declaration",
            "object_declaration",
        ]
    else:
        queries += [
            "import_statement",
            "method_definition",
            "variable_declarator",
            "function_expression",
            "arrow_function",
            "export_statement",
            "assignment_expression",
        ]
    return Parser(language), Query(
        language, " ".join("(" + q + ") @" + q for q in queries)
    )


def text(n):
    return n.text.decode("utf8", "replace") if n is not None else ""


def field(n, k):
    return n.child_by_field_name(k)


def at(n):
    return n.start_point[0] + 1


def ancestor(n, ids):
    n = n.parent
    while n:
        if n.id in ids:
            return ids[n.id]
        n = n.parent
    return None


def decorators(n):
    mods = [c for c in n.named_children if c.type in ("modifiers", "decorator")]
    prev = n.prev_named_sibling
    while prev and prev.type == "decorator":
        mods.append(prev)
        prev = prev.prev_named_sibling
    return " ".join(map(text, mods))


def quoted(s):
    m = re.search(r"""['"]([^'"]*)['"]""", s)
    return m[1] if m else ""


def annotations(fn, mods, prefix):
    for m in re.finditer(
        r"@(?:\w+\.)*(Get|Post|Put|Patch|Delete|Request|Head|Options)(?:Mapping)?\b(?:\s*\(([^)]*)\))?",
        mods,
    ):
        verb, args = m[1], m[2] or ""
        if verb == "Request":
            method = re.search(r"RequestMethod\.(\w+)", args)
            verb = method[1] if method else "ANY"
        if (
            args
            and not quoted(args)
            and '"' not in args
            and "RequestMethod" not in args
        ):
            continue
        fn.routes.append((route(verb, prefix, quoted(args)), fn.line, "http"))
    if "@Scheduled" in mods or "@Cron" in mods:
        fn.routes.append(("Scheduled " + fn.label, fn.line, "job"))


def js_imports(unit, n):
    src = quoted(text(field(n, "source")))
    for c in n.named_children:
        if c.type != "import_clause":
            continue
        for a in c.named_children:
            if a.type == "identifier":
                unit.imports[text(a)] = (src, "default")
            if a.type == "namespace_import":
                unit.imports[text(a.named_children[-1])] = (src, "*")
            if a.type == "named_imports":
                for item in a.named_children:
                    name = text(field(item, "name"))
                    if name:
                        unit.imports[text(field(item, "alias")) or name] = (src, name)


def js_variables(unit, caps, functions):
    for n in caps.get("variable_declarator", []):
        val = field(n, "value")
        if not val:
            continue
        key = text(field(n, "name"))
        if val.type == "new_expression":
            fn = ancestor(n, functions)
            cls = text(field(val, "constructor"))
            if fn:
                fn.types[key] = cls
            else:
                unit.types["", key] = cls
        elif (
            val.type == "call_expression" and text(field(val, "function")) == "require"
        ):
            src = quoted(text(val))
            if key.startswith("{"):
                for piece in key.strip("{} ").split(","):
                    name, _, alias = piece.strip().partition(":")
                    unit.imports[alias.strip() or name.strip()] = (src, name.strip())
            else:
                unit.imports[key] = (src, "*")


def js_handler(n):
    p = n.parent
    if p.type in (
        "variable_declarator",
        "pair",
        "public_field_definition",
        "field_definition",
    ):
        return text(field(p, "name") or field(p, "key") or field(p, "property"))
    if p.type == "assignment_expression":
        target = text(field(p, "left"))
        return "default" if target == "module.exports" else target.split(".")[-1]
    if p.type == "export_statement":
        return "default"
    if p.type == "arguments" and p.parent.type == "call_expression":
        target = text(field(p.parent, "function"))
        if re.search(r"\.(get|post|put|delete|patch|all|head|options)$", target):
            return target + " " + quoted(text(p.named_children[0]))
    return ""


def register_js_route(n, functions, unit):
    target = text(field(n, "function"))
    match = re.fullmatch(
        r"[\w$.]+\.(get|post|put|delete|patch|all|head|options)", target
    )
    if not match:
        return
    if target.split(".")[0].lower() in (
        "axios",
        "http",
        "https",
        "client",
        "fetch",
        "request",
        "apiclient",
    ):
        return
    args = field(n, "arguments")
    if not args or args.named_child_count < 2:
        return
    first, *rest = args.named_children
    if first.type != "string":
        return
    path = quoted(text(first))
    if not path.startswith("/"):
        return
    handler = rest[-1]
    fn = functions.get(handler.id)
    if fn is None and handler.type in ("identifier", "member_expression"):
        fn = unit.add("", target + " " + path, at(n), n.end_point[0] + 1, n.text)
        fn.calls.append((text(handler), at(handler)))
    if fn:
        fn.routes.append((route(match[1], "", path), at(n), "http"))


def kotlin_bindings(unit, caps, classes, functions):
    for kind in ["class_parameter", "parameter", "property_declaration"]:
        for n in caps.get(kind, []):
            if kind == "property_declaration":
                var = next(
                    (c for c in n.named_children if c.type == "variable_declaration"),
                    None,
                )
                if not var:
                    continue
                decl = text(var)
                if ":" not in decl:
                    val = n.named_children[-1]
                    if val.type != "call_expression":
                        continue
                    init = text(val.named_children[0])
                    if not re.fullmatch(r"[A-Z]\w*", init):
                        continue
                    decl += ": " + init
            else:
                decl = text(n)
            m = re.search(r"(\w+)\s*:\s*([\w.]+)", decl)
            if not m:
                continue
            fn = ancestor(n, functions)
            if fn:
                fn.types[m[1]] = m[2]
            else:
                unit.types[ancestor(n, classes) or "", m[1]] = m[2]


def parse_tree(unit, data):
    kt = unit.lang == "kotlin"
    parser, query = grammar("tsx" if unit.path.endswith(".tsx") else unit.lang)
    root = parser.parse(data).root_node
    unit.bad = root.has_error
    caps = {
        key: sorted(nodes, key=lambda n: (n.start_byte, n.end_byte))
        for key, nodes in QueryCursor(query).captures(root).items()
    }
    for n in caps.get("package_header", []):
        unit.package = text(n).split()[-1]
    for n in caps.get("import", []):
        if not n.named_child_count:
            continue
        name = text(n.named_children[0])
        unit.imports[
            text(n.named_children[-1])
            if n.named_child_count > 1
            else name.split(".")[-1]
        ] = (name, "")
    for n in caps.get("import_statement", []):
        js_imports(unit, n)
    for n in caps.get("export_statement", []):
        value = field(n, "value")
        if (
            value
            and value.type == "identifier"
            and re.match(r"export\s+default\b", text(n))
        ):
            unit.default = text(value)
    for n in caps.get("assignment_expression", []):
        if (
            text(field(n, "left")) == "module.exports"
            and field(n, "right")
            and field(n, "right").type == "identifier"
        ):
            unit.default = text(field(n, "right"))
    classes = {}
    prefix = {}
    for n in sorted(
        caps.get("class_declaration", []) + caps.get("object_declaration", []),
        key=lambda a: a.start_byte,
    ):
        name = text(field(n, "name"))
        if not name:
            continue
        outer = ancestor(n, classes)
        owner = outer + "." + name if outer else name
        classes[n.id] = owner
        if (
            not kt
            and n.parent.type == "export_statement"
            and re.match(r"export\s+default\b", text(n.parent))
        ):
            unit.default = name
        m = re.search(r"@(?:RequestMapping|Controller)\s*\(([^)]*)\)", decorators(n))
        if m:
            prefix[owner] = quoted(m[1])
        if kt and b"TaskQueue<" in n.text:
            q = re.search(r"TaskQueue<([\w.]+)>", text(n))
            value = re.search(r'const val QUEUE_NAME\s*=\s*"([^"]+)"', text(n))
            if q and value:
                unit.queues[name] = (q[1], value[1])
    funcs = {}
    decls = [
        n
        for kind in [
            "function_declaration",
            "method_definition",
            "arrow_function",
            "function_expression",
        ]
        for n in caps.get(kind, [])
    ]
    for n in sorted(decls, key=lambda a: a.start_byte):
        name = (
            js_handler(n)
            if n.type in ("arrow_function", "function_expression")
            else text(field(n, "name"))
        )
        if not name:
            continue
        owner = ancestor(n, classes) or ""
        mods = decorators(n)
        sig = ""
        if kt:
            params = next(
                (c for c in n.named_children if c.type == "function_value_parameters"),
                None,
            )
            if params:
                types = [
                    text(c).partition(":")[2].strip()
                    for c in params.named_children
                    if c.type == "parameter"
                ]
                sig = "(" + ",".join(types) + ")"
        fn = unit.add(
            owner, name, at(n), n.end_point[0] + 1, mods.encode() + n.text, sig
        )
        funcs[n.id] = fn
        if mods:
            annotations(fn, mods, prefix.get(owner, ""))
        if kt and "@SqsListener" in mods:
            queue = re.search(r"(\w+)\.QUEUE_NAME", mods)
            if queue:
                fn.listener = queue[1]
            fn.routes.append(("SQS " + (fn.listener or name), fn.line, "worker"))
        if not kt:
            if n.parent.type == "export_statement" and b"default" in n.parent.text[:30]:
                unit.default = name
            params = text(field(n, "parameters") or field(n, "parameter"))
            for param in params.strip("()").split(","):
                match = re.fullmatch(r"\s*([\w$]+)\s*", param)
                if match:
                    fn.types[match[1]] = ""
            for k, v in re.findall(r"(\w+)\s*:\s*([\w.]+)", params):
                if name == "constructor":
                    unit.types[owner, k] = v
                else:
                    fn.types[k] = v
    if kt:
        kotlin_bindings(unit, caps, classes, funcs)
    else:
        js_variables(unit, caps, funcs)
    for n in sorted(caps.get("call_expression", []), key=lambda a: a.start_byte):
        if not kt:
            register_js_route(n, funcs, unit)
        fn = ancestor(n, funcs)
        if not fn or not n.named_child_count:
            continue
        callee = n.named_children[0] if kt else field(n, "function")
        if not callee or callee.type == "call_expression":
            continue
        target = text(callee).replace("?.", ".").strip()
        if re.fullmatch(r"[\w$]+(?:\.[\w$]+)*", target):
            fn.calls.append((target, at(n)))
            if kt and target.endswith(
                (".send", ".sendAfterCommit", ".sendWithDeduplicationId")
            ):
                msg = re.search(r"\(\s*(?:message\s*=\s*)?(\w+Message)\s*\(", text(n))
                if msg:
                    fn.publishes.append((msg[1], at(n)))


def parse(path, data):
    unit = Unit(path, data)
    try:
        if unit.lang == "python":
            parse_python(unit, data)
        else:
            parse_tree(unit, data)
    except (SyntaxError, UnicodeError, ValueError, RecursionError):
        unit.bad = True
    unit.finish()
    return unit
