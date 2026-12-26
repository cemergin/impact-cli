"""Parse application source without loading or executing it."""

import re
from functools import lru_cache
from pathlib import PurePosixPath
from tree_sitter import Language, Parser, Query, QueryCursor
import tree_sitter_javascript
import tree_sitter_kotlin
import tree_sitter_typescript
from .model import Unit, route
from .outline import tree_outline
from .type_graph import tree_types
from .python_lang import parse_python
from .source import LANG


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
            "type_alias",
            "user_type",
            "navigation_expression",
        ]
    else:
        queries += [
            "import_statement",
            "class_heritage",
            "new_expression",
            "method_definition",
            "variable_declarator",
            "function_expression",
            "arrow_function",
            "export_statement",
            "assignment_expression",
            "arguments",
            "pair",
            "shorthand_property_identifier",
        ]
    if lang in ("javascript", "tsx"):
        queries += [
            "jsx_opening_element",
            "jsx_self_closing_element",
            "jsx_attribute",
        ]
    if lang in ("typescript", "tsx"):
        queries += [
            "type_identifier",
            "interface_declaration",
            "abstract_class_declaration",
            "type_alias_declaration",
            "enum_declaration",
        ]
    return Parser(language), Query(
        language, " ".join("(" + q + ") @" + q for q in queries)
    )


def js_grammar(path):
    suffix = PurePosixPath(path).suffix
    return "tsx" if suffix == ".tsx" else LANG[suffix]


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


def mapping_path(args):
    # Spring accepts a positional path, path= or value=. Other attributes
    # (produces, consumes, headers...) can also contain quoted strings.
    named = re.search(r"(?:^|,)\s*(?:path|value)\s*=\s*", args)
    value = args[named.end() :] if named else args
    value = value.lstrip().removeprefix("[").lstrip()
    if value.startswith(('"', "'")):
        return quoted(value)
    if not named and (not value or re.match(r"\w+\s*=", value)):
        return ""
    return None


def annotations(fn, mods, prefix):
    for m in re.finditer(
        r"@(?:\w+\.)*(Get|Post|Put|Patch|Delete|Request|Head|Options)(?:Mapping)?\b(?:\s*\(([^)]*)\))?",
        mods,
    ):
        verb, args = m[1], m[2] or ""
        if verb == "Request":
            method = re.search(r"RequestMethod\.(\w+)", args)
            verb = method[1] if method else "ANY"
        path = mapping_path(args)
        if prefix is not None and path is not None:
            fn.routes.append((route(verb, prefix, path), fn.line, "http"))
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


def js_parameters(unit, fn, n):
    params = field(n, "parameters")
    for param in params.named_children if params else [field(n, "parameter")]:
        if not param:
            continue
        pattern = field(param, "pattern") or field(param, "left") or param
        if pattern.type != "identifier":
            continue
        key = text(pattern)
        annotation = field(param, "type")
        cls = ""
        if annotation and annotation.named_child_count:
            typ = annotation.named_children[0]
            if typ.type == "generic_type":
                typ = field(typ, "name")
            if typ and typ.type in ("type_identifier", "nested_type_identifier"):
                cls = text(typ)
        fn.types[key] = cls
        # TypeScript constructor parameter properties are also instance fields.
        if fn.name == "constructor" and any(
            c.type in ("accessibility_modifier", "readonly") for c in param.children
        ):
            unit.types[fn.owner, key] = cls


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


# Only fold recognized DOM properties. A library's .once or .onSuccess can
# itself be an API, and a top-level handler has no owner to inherit its calls.
DOM_EVENTS = frozenset(
    """abort animationcancel animationend animationiteration animationstart
    auxclick beforeinput beforeunload blur cancel change click close compositionend
    compositionstart compositionupdate contextmenu copy cut dblclick drag dragend
    dragenter dragleave dragover dragstart drop error focus focusin focusout input
    invalid keydown keypress keyup load message mousedown mouseenter mouseleave
    mousemove mouseout mouseover mouseup paste pointercancel pointerdown pointerenter
    pointerleave pointermove pointerout pointerover pointerup reset resize scroll
    scrollend select selectionchange submit toggle beforetoggle touchcancel touchend touchmove touchstart
    transitionend unload wheel loadstart loadedmetadata loadeddata play playing pause
    progress timeupdate volumechange waiting ended online offline popstate hashchange""".split()
)


JS_TEST_CALLS = {
    **dict.fromkeys(("test", "it", "fit", "xit", "xtest", "specify"), "case"),
    **dict.fromkeys(
        ("describe", "fdescribe", "xdescribe", "suite", "context"), "suite"
    ),
    **dict.fromkeys(
        ("before", "after", "beforeEach", "afterEach", "beforeAll", "afterAll"), "hook"
    ),
}
JS_TEST_MODIFIERS = frozenset(
    "only skip todo each for concurrent sequential failing fails fixme skipIf runIf".split()
)


def js_test_call(call):
    """Classify calls such as it(), test.only() and describe.each(rows)()."""
    callee = field(call, "function")
    words = []
    while callee and callee.type in ("call_expression", "member_expression"):
        if callee.type == "member_expression":
            words.append(text(field(callee, "property")))
            callee = field(callee, "object")
        else:
            callee = field(callee, "function")
    if not callee or callee.type != "identifier":
        return "", ""
    words = [w for w in words if w not in JS_TEST_MODIFIERS] + [text(callee)]
    if any(w not in JS_TEST_CALLS for w in words):
        return "", ""
    return JS_TEST_CALLS[words[0]], words[0]


def js_test_title(call):
    first = next(iter(field(call, "arguments").named_children), None)
    if first is None or first.type in ("arrow_function", "function_expression"):
        return ""
    title = text(first)
    if first.type in ("string", "template_string"):
        title = title[1:-1]
    # Symbol keys split on # and labels split on dots.
    return re.sub(r"[\s#.`]+", " ", title).strip()[:120]


def js_test_name(call):
    kind, word = js_test_call(call)
    if kind not in ("case", "hook"):
        return ""
    parts = [word if kind == "hook" else js_test_title(call) or word]
    while call := call.parent:
        if call.type == "call_expression" and js_test_call(call)[0] == "suite":
            parts.append(js_test_title(call))
    return " > ".join(filter(None, reversed(parts)))


def declares_js_tests(path, data):
    parser, query = grammar(js_grammar(path))
    calls = QueryCursor(query).captures(parser.parse(data).root_node)
    return any(
        js_test_call(n)[0] in ("case", "suite")
        for n in calls.get("call_expression", [])
    )


def js_handler(n, functions, test=False):
    p = n.parent
    if p.type == "pair" and ancestor(n, functions):
        return ""
    if p.type in (
        "variable_declarator",
        "pair",
        "public_field_definition",
        "field_definition",
    ):
        return text(field(p, "name") or field(p, "key") or field(p, "property"))
    if p.type == "assignment_expression":
        left = field(p, "left")
        prop = text(field(left, "property")) if left else ""
        if (
            n.type == "arrow_function"
            and prop.startswith("on")
            and prop[2:] in DOM_EVENTS
            and ancestor(n, functions)
        ):
            return ""
        target = text(left)
        return "default" if target == "module.exports" else target.split(".")[-1]
    if p.type == "export_statement":
        return "default"
    if p.type == "arguments" and p.parent.type == "call_expression":
        target = text(field(p.parent, "function"))
        if re.search(r"\.(get|post|put|delete|patch|all|head|options)$", target):
            return target + " " + quoted(text(p.named_children[0]))
        if test:
            return js_test_name(p.parent)
    return ""


def js_bindings(pattern):
    """Names introduced by a parameter or destructuring pattern."""
    stack = [pattern]
    while stack:
        n = stack.pop()
        if n is None:
            continue
        if n.type in ("identifier", "shorthand_property_identifier_pattern"):
            yield text(n)
        elif n.type == "pair_pattern":
            stack.append(field(n, "value"))
        elif n.type in ("assignment_pattern", "object_assignment_pattern"):
            stack.append(field(n, "left"))
        elif n.type in ("required_parameter", "optional_parameter"):
            stack.append(field(n, "pattern"))
        elif n.type.endswith("_pattern") or n.type == "formal_parameters":
            stack.extend(n.named_children)


def js_shadowed(n, name, functions):
    """Whether a local value hides the function that this name would resolve to."""
    while n := n.parent:
        if n.type == "statement_block":
            for stmt in n.named_children:
                if stmt.type == "function_declaration" and name == text(
                    field(stmt, "name")
                ):
                    return False
                if stmt.type not in ("lexical_declaration", "variable_declaration"):
                    continue
                for item in stmt.named_children:
                    if name in js_bindings(field(item, "name")):
                        value = field(item, "value")
                        return value is None or value.id not in functions
        elif n.type == "for_in_statement":
            if name in js_bindings(field(n, "left")):
                return True
        elif name in js_bindings(field(n, "parameters") or field(n, "parameter")):
            return True
    return False


def js_uses(unit, caps, functions):
    """Record rendered components and functions handed over without a call."""
    known = {f.name for f in unit.functions if not f.owner} | unit.imports.keys()
    found = []
    for kind in ("jsx_opening_element", "jsx_self_closing_element"):
        for n in caps.get(kind, []):
            tag = field(n, "name")
            if tag and (text(tag)[:1].isupper() or tag.type == "member_expression"):
                found.append((tag, "component"))
    for n in caps.get("arguments", []):
        found.extend((c, "reference") for c in n.named_children)
    for n in caps.get("pair", []):
        found.append((field(n, "value"), "reference"))
    for n in caps.get("jsx_attribute", []):
        for value in n.named_children:
            if value.type == "jsx_expression":
                found.extend((c, "reference") for c in value.named_children)
    for n in caps.get("shorthand_property_identifier", []):
        found.append((n, "reference"))
    for n, kind in sorted(found, key=lambda item: item[0].start_byte):
        if kind == "reference" and n.type not in (
            "identifier",
            "shorthand_property_identifier",
        ):
            continue
        target = text(n)
        root = target.split(".")[0]
        fn = ancestor(n, functions)
        if not fn or root not in known or js_shadowed(n, root, functions):
            continue
        fn.uses.append((target, at(n), kind))
        row, column = n.end_point
        fn.call_spans.append((target, at(n), row + 1, column))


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


SCOPE_FUNCTIONS = {"also", "apply", "let", "run", "takeIf", "takeUnless", "use"}


def scope_call(call, target):
    """`x.apply { }` runs the standard library's function, not a member `apply(a)`."""
    return target.rsplit(".", 1)[-1] in SCOPE_FUNCTIONS and not any(
        c.type == "value_arguments" for c in call.named_children
    )


def kotlin_type(n):
    if n is not None and n.type == "nullable_type" and n.named_child_count:
        n = n.named_children[0]
    if n is None or n.type != "user_type":
        return ""
    return ".".join(text(c) for c in n.named_children if c.type == "identifier")


def kotlin_chain(n):
    """Write a callee as `a.b().c`, dropping arguments. Empty if it is not a chain."""
    parts = []
    while len(parts) < 24:
        called = ""
        # The grammar reads `!a.b()` as `(!a).b()`.
        while n.type == "unary_expression" and (
            not n.children[0].is_named or n.text.endswith(b"!!")
        ):
            n = n.named_children[0]
        if n.type == "call_expression" and n.named_child_count:
            called = "()"
            n = n.named_children[0]
        if n.type in ("identifier", "this_expression"):
            return ".".join([text(n) + called, *reversed(parts)])
        if n.type != "navigation_expression" or n.named_child_count != 2:
            return ""
        n, name = n.named_children
        if name.type != "identifier":
            return ""
        parts.append(text(name) + called)
    return ""


def constructed(n):
    """The class a property without a declared type is created from."""
    val = n.named_children[-1]
    if val.type != "call_expression":
        return ""
    name = text(val.named_children[0])
    return name if re.fullmatch(r"[A-Z]\w*", name) else ""


def bound_names(n):
    if n.type == "variable_declaration":
        return [n]
    if n.type in (
        "property_declaration",
        "multi_variable_declaration",
        "lambda_parameters",
        "when_subject",
    ):
        return [name for c in n.named_children for name in bound_names(c)]
    return []


def untyped_local(n, name):
    """Whether the closest binding of `name` above this call has no known type."""
    while n.parent and n.parent.type != "class_body":
        # `val a = a.b()` and `for (a in a.b())` read the outer `a`.
        outer = n.parent.type in ("property_declaration", "when_subject") or (
            n.parent.type == "for_statement" and n.next_named_sibling
        )
        prev = None if outer else n.prev_named_sibling
        while prev:
            for bound in bound_names(prev):
                declared, typed, _ = text(bound).partition(":")
                if declared.strip() == name:
                    return not typed and not (
                        prev.type == "property_declaration" and constructed(prev)
                    )
            prev = prev.prev_named_sibling
        n = n.parent
    return False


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
                    decl += ": " + constructed(n)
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


def tokens(root, data, skip=None):
    stack = [root]
    while stack:
        node = stack.pop()
        if node == skip or "comment" in node.type:
            continue
        if node.child_count:
            stack.extend(reversed(node.children))
        elif node.end_byte > node.start_byte:
            yield data[node.start_byte : node.end_byte]


def fingerprint(fn, n, data):
    body = field(n, "body") or next(
        (c for c in n.named_children if c.type == "function_body"), None
    )
    if body is None:
        return
    content = list(tokens(body, data))
    sig = list(tokens(n, data, body))
    parent = n.parent
    if parent.type == "variable_declarator":
        sig[:0] = list(tokens(parent.parent, data, n))
        parent = parent.parent.parent
    if parent and parent.type == "export_statement":
        sig.insert(
            0,
            b"export default"
            if re.match(rb"export\s+default\b", parent.text)
            else b"export",
        )
    prev = n.prev_named_sibling
    while prev and prev.type == "decorator":
        sig.extend(tokens(prev, data))
        prev = prev.prev_named_sibling
    fn.fingerprint(b"\x00".join(sig), b"\x00".join(content), len(content))


def parse_tree(unit, data, queue):
    base = queue.get("base", "TaskQueue")
    constant = queue.get("constant", "QUEUE_NAME")
    listener = queue.get("listener", "SqsListener")
    methods = tuple(
        "." + m
        for m in queue.get(
            "send_methods", ["send", "sendAfterCommit", "sendWithDeduplicationId"]
        )
    )
    suffix = queue.get("message_suffix", "Message")
    kt = unit.lang == "kotlin"
    parser, query = grammar(unit.lang if kt else js_grammar(unit.path))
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
        src = quoted(text(field(n, "source")))
        if src:
            for clause in n.named_children:
                if clause.type == "export_clause":
                    for spec in clause.named_children:
                        remote = text(field(spec, "name"))
                        if remote:
                            unit.exports[text(field(spec, "alias")) or remote] = (
                                src,
                                remote,
                            )
            if any(c.type == "*" for c in n.children):
                unit.stars.append(src)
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
            prefix[owner] = mapping_path(m[1])
        if kt and base.encode() in n.text:
            q = re.search(rf"\b{base}\s*<([\w.]+)>", text(n))
            value = re.search(rf'const val {constant}\s*=\s*"([^"]+)"', text(n))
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
            js_handler(n, funcs, unit.test)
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
            named = field(n, "name")
            typed = [
                c for c in n.named_children if c.type in ("user_type", "nullable_type")
            ]
        fn = unit.add(
            owner, name, at(n), n.end_point[0] + 1, mods.encode() + n.text, sig
        )
        if kt:
            for c in typed:
                if c.start_byte < named.start_byte:
                    fn.receiver = kotlin_type(c)
                else:
                    fn.returns = kotlin_type(c)
        ident = field(n, "name")
        if n.type in ("arrow_function", "function_expression"):
            p = n.parent
            ident = field(p, "name") or field(p, "key") or field(p, "property")
            if p.type == "assignment_expression":
                left = field(p, "left")
                ident = (field(left, "property") or left) if left else None
        if ident and text(ident) == name:
            fn.definition = (at(ident), ident.start_point[1], ident.end_point[1], name)
        fingerprint(fn, n, data)
        funcs[n.id] = fn
        if mods:
            annotations(fn, mods, prefix.get(owner, ""))
        if kt and "@" + listener in mods:
            binding = re.search(rf"(\w+)\.{constant}\b", mods)
            if binding:
                fn.listener = binding[1]
            fn.routes.append(("SQS " + (fn.listener or name), fn.line, "worker"))
        if not kt:
            if n.parent.type == "export_statement" and re.match(
                r"export\s+default\b", text(n.parent)
            ):
                unit.default = name
            js_parameters(unit, fn, n)
    tree_types(unit, caps, funcs, data)
    unit.outline = tree_outline(root, data, funcs)
    if kt:
        kotlin_bindings(unit, caps, classes, funcs)
    else:
        js_variables(unit, caps, funcs)
        js_uses(unit, caps, funcs)
    for n in sorted(caps.get("call_expression", []), key=lambda a: a.start_byte):
        if not kt:
            register_js_route(n, funcs, unit)
        fn = ancestor(n, funcs)
        if not fn or not n.named_child_count:
            continue
        callee = n.named_children[0] if kt else field(n, "function")
        if not callee or callee.type == "call_expression":
            fn.calls.append(("", at(n)))
            continue
        target = kotlin_chain(callee) if kt else text(callee).replace("?.", ".").strip()
        if kt and scope_call(n, target):
            target = ""
        if re.fullmatch(r"[\w$]+(?:\(\))?(?:\.[\w$]+(?:\(\))?)*", target):
            fn.calls.append((target, at(n)))
            root, chained, _ = target.partition(".")
            if kt and chained and untyped_local(n, root):
                fn.untyped.append(f"{at(n)}:{target}")
            row, column = callee.end_point
            fn.call_spans.append((target, at(n), row + 1, column))
            if kt and target.endswith(methods):
                msg = re.search(rf"\(\s*(?:message\s*=\s*)?(\w+{suffix})\s*\(", text(n))
                if msg:
                    fn.publishes.append((msg[1], at(n)))
        else:
            fn.calls.append(("", at(n)))


def parse(path, data, queue=None):
    unit = Unit(path, data)
    try:
        if unit.lang == "python":
            parse_python(unit, data)
        else:
            parse_tree(unit, data, queue or {})
    except (SyntaxError, UnicodeError, ValueError, RecursionError):
        unit.bad = True
    unit.finish()
    return unit
