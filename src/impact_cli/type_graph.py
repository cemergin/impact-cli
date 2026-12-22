"""Type references are evidence about source structure, never call edges."""

import ast
from collections import defaultdict
from hashlib import sha256


def declare(unit, name, kind, line, last, content):
    unit.declarations.append(
        dict(
            name=name,
            kind=kind,
            line=line,
            last=last,
            digest=sha256(content).hexdigest(),
        )
    )


def python_types(unit, tree):
    from .python_lang import dotted

    def visit(node, owner="", scope="", parent_node=None):
        if isinstance(node, ast.ClassDef):
            parent = owner
            owner = ".".join(filter(None, [owner, node.name]))
            scope = owner
            bases = [ast.unparse(b) for b in node.bases]
            kind = "class"
            if any(
                b.split(".")[-1] in ("Protocol", "TypedDict", "Enum") for b in bases
            ):
                kind = next(
                    b.split(".")[-1]
                    for b in bases
                    if b.split(".")[-1] in ("Protocol", "TypedDict", "Enum")
                )
            elif any(
                ast.unparse(d).split("(")[0].split(".")[-1] == "dataclass"
                for d in node.decorator_list
            ):
                kind = "dataclass"
            if any(
                isinstance(stmt, ast.Assign)
                and any(
                    isinstance(t, ast.Name) and t.id == "__tablename__"
                    for t in stmt.targets
                )
                for stmt in node.body
            ):
                kind = "entity"
            declare(
                unit, owner, kind, node.lineno, node.end_lineno, ast.dump(node).encode()
            )
            if parent:
                unit.type_uses.append((owner, parent, "nested in", node.lineno))
            for base in node.bases:
                target = base.value if isinstance(base, ast.Subscript) else base
                unit.type_uses.append(
                    (owner, ast.unparse(target), "extends", base.lineno)
                )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not owner:
            scope = node.name
        if isinstance(node, ast.Call) and isinstance(
            node.func, (ast.Name, ast.Attribute)
        ):
            unit.type_uses.append((scope, dotted(node.func), "constructs", node.lineno))
        for field, value in ast.iter_fields(node):
            if field in ("returns", "annotation") and value:
                prop = ""
                if (
                    isinstance(node, ast.AnnAssign)
                    and isinstance(parent_node, ast.ClassDef)
                    and isinstance(node.target, ast.Name)
                ):
                    prop = node.target.id
                relation = "field" if prop else "uses"
                for t in ast.walk(value):
                    if isinstance(t, (ast.Name, ast.Attribute)):
                        unit.type_uses.append(
                            (scope, dotted(t), relation, t.lineno, prop)
                        )
                    elif (
                        isinstance(t, ast.Constant)
                        and isinstance(t.value, str)
                        and t.value.isidentifier()
                    ):
                        unit.type_uses.append(
                            (scope, t.value, relation, t.lineno, prop)
                        )
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, ast.AST):
                    visit(child, owner, scope, node)

    visit(tree)


KINDS = {
    "class_declaration": "class",
    "abstract_class_declaration": "class",
    "object_declaration": "object",
    "interface_declaration": "interface",
    "type_alias": "type alias",
    "type_alias_declaration": "type alias",
    "enum_declaration": "enum",
}


# Read annotation names only from declaration modifiers. A comment, import or
# annotation argument containing "@Entity" is not a mapping.
ASSOCIATIONS = {
    "OneToOne": "one-to-one",
    "ManyToOne": "many-to-one",
    "OneToMany": "one-to-many",
    "ManyToMany": "many-to-many",
}


def annotations(node):
    for child in node.named_children:
        if child.type == "modifiers":
            yield from annotations(child)
        elif child.type in ("annotation", "decorator"):
            name = child.text.split(b"(", 1)[0].split(b":")[-1].lstrip(b"@").strip()
            yield name.split(b".")[-1].decode("utf8", "replace")


def field_reference(node):
    """Identify a declared field, excluding locals, parameters and initializers."""
    from .syntax import field, text

    parent = node.parent
    while parent and parent.type in (
        "type_annotation",
        "nullable_type",
        "type_arguments",
        "type_projection",
        "user_type",
        "generic_type",
        "array_type",
        "union_type",
        "parenthesized_type",
    ):
        parent = parent.parent
    if not parent:
        return None
    if parent.type in ("public_field_definition", "property_signature"):
        name = field(parent, "name")
    elif parent.type in ("variable_declaration", "class_parameter"):
        name = next((c for c in parent.named_children if c.type == "identifier"), None)
        if parent.type == "variable_declaration":
            parent = parent.parent
            if (
                parent.type != "property_declaration"
                or parent.parent.type != "class_body"
            ):
                return None
        elif not any(c.type in ("val", "var") for c in parent.children):
            return None
    else:
        return None
    if name:
        kind = next(
            (ASSOCIATIONS[a] for a in annotations(parent) if a in ASSOCIATIONS), "field"
        )
        return kind, text(name)
    return None


def tree_types(unit, caps, funcs, data):
    from .syntax import ancestor, at, field, text, tokens

    owners = {}
    names = set()
    for n in sorted(
        (n for kind in KINDS for n in caps.get(kind, ())), key=lambda n: n.start_byte
    ):
        ident = field(n, "name") or field(n, "type")
        if not ident:
            continue
        names.add(ident.id)
        parent = ancestor(n, owners)
        label = ".".join(filter(None, [parent, text(ident)]))
        kind = KINDS[n.type]
        if unit.lang == "kotlin":
            words = (
                data[n.start_byte : ident.start_byte].decode("utf8", "replace").split()
            )
            if "interface" in words:
                kind = "interface"
            elif "enum" in words:
                kind = "enum"
            elif "data" in words:
                kind = "data " + kind
        if "Entity" in annotations(n) or (
            n.parent.type == "export_statement" and "Entity" in annotations(n.parent)
        ):
            kind = "entity"
        owners[n.id] = label
        declare(
            unit, label, kind, at(n), n.end_point[0] + 1, b"\0".join(tokens(n, data))
        )
        if parent:
            unit.type_uses.append((label, parent, "nested in", at(n)))

    def use(n, target, kind):
        if not target:
            return
        owner = ancestor(n, owners)
        if not owner:
            fn = ancestor(n, funcs)
            owner = fn.label if fn else ""
        prop = field_reference(n) if kind == "uses" and ancestor(n, owners) else None
        unit.type_uses.append(
            (owner, target, prop[0] if prop else kind, at(n), prop[1] if prop else "")
        )

    for n in caps.get("user_type", ()):
        target = ".".join(text(c) for c in n.named_children if c.type == "identifier")
        use(
            n,
            target,
            "extends"
            if n.parent.type in ("delegation_specifier", "constructor_invocation")
            else "uses",
        )
    for n in caps.get("type_identifier", ()):
        if n.id in names or n.parent.type == "type_parameter":
            continue
        parent = n.parent.parent if n.parent.type == "generic_type" else n.parent
        kind = {
            "implements_clause": "implements",
            "extends_type_clause": "extends",
        }.get(parent.type, "uses")
        use(n, text(n), kind)
    for n in caps.get("class_heritage", ()):
        if n.named_child_count:
            base = n.named_children[0]
            if base.type != "implements_clause":
                use(n, text(field(base, "value") or base), "extends")
    for n in caps.get("new_expression", ()):
        use(n, text(field(n, "constructor")), "constructs")
    if unit.lang == "kotlin":
        for n in caps.get("navigation_expression", ()):
            if (
                n.parent.type == "navigation_expression"
                or n.end_byte - n.start_byte > 256
            ):
                continue
            parts = text(n).split(".")
            if not parts[0][:1].isupper() or not all(p.isidentifier() for p in parts):
                continue
            if n.parent.type == "call_expression" and parts[-1][:1].isupper():
                continue  # Constructor handled below.
            use(n, ".".join(parts if parts[-1][:1].isupper() else parts[:-1]), "member")
        for n in caps.get("call_expression", ()):
            if n.named_child_count:
                target = text(n.named_children[0])
                if target.rsplit(".", 1)[-1][:1].isupper():
                    use(n, target, "constructs")


class Types:
    def __init__(self, index):
        self.index = index
        self.nodes = {}
        self.packages = defaultdict(set)
        self.local = defaultdict(set)
        for path, u in sorted(index.units.items()):
            for decl in u.declarations:
                name = decl["name"]
                key = path + "#" + name
                self.nodes[key] = dict(decl, path=path, test=u.test)
                self.local[path, name].add(key)
                if u.lang == "kotlin":
                    self.packages[".".join(filter(None, [u.package, name]))].add(key)

    def targets(self, u, owner, target):
        prefix = owner
        while prefix:
            local = self.local.get((u.path, prefix + "." + target))
            if local:
                return local
            prefix = prefix.rpartition(".")[0]
        local = self.local.get((u.path, target))
        if local:
            return local
        root, dot, rest = target.partition(".")
        if root in u.imports:
            src, remote = u.imports[root]
            if u.lang == "kotlin":
                return self.packages.get(src + dot + rest, ())
            paths = self.index.imported(u, src)
            if remote == "*":
                return {p + "#" + rest for p in paths if (p, rest) in self.local}
            return {
                p + "#" + name
                for p in paths
                for name in [
                    (self.index.units[p].default if remote == "default" else remote)
                    + dot
                    + rest
                ]
                if (p, name) in self.local
            }
        if u.lang == "kotlin":
            return self.packages.get(".".join(filter(None, [u.package, target])), ())
        return ()

    def relationships(self):
        for path, u in sorted(self.index.units.items()):
            for owner, target, kind, line, *field in u.type_uses:
                key = path + "#" + owner
                if not target:
                    continue
                choices = self.targets(u, owner, target)
                if not choices and kind == "member" and "." in target:
                    choices = self.targets(u, owner, target.rpartition(".")[0])
                if len(choices) != 1:
                    continue
                dest = next(iter(choices))
                if dest == key and not (field and field[0]):
                    continue
                if key not in self.nodes:
                    key = "usage:" + key
                    self.nodes.setdefault(
                        key,
                        dict(
                            name=owner or path.split("/")[-1],
                            kind="function" if owner else "file",
                            path=path,
                            line=line,
                            last=line,
                            test=u.test,
                        ),
                    )
                if (
                    kind == "extends"
                    and u.lang == "kotlin"
                    and self.nodes[dest]["kind"] == "interface"
                    and self.nodes[key]["kind"] != "interface"
                ):
                    kind = "implements"
                yield key, dest, kind, line, field[0] if field else ""

    def slice(self, changed, collect=None):
        seeds = self.nodes.keys() & changed.keys()
        if not seeds and collect is None:
            return dict(nodes={}, edges=[])

        # Keep two directed hops in either direction. A co-consumer of a
        # dependency is not an upstream user of the changed declaration.
        links = []
        for a, b, kind, line, prop in self.relationships():
            if collect is not None and not a.startswith("usage:"):
                collect(a, b, kind, line, prop)
            if a != b and seeds:
                links.append((a, b, kind, line))
        upstream = seeds | {a for a, b, _, _ in links if b in seeds}
        downstream = seeds | {b for a, b, _, _ in links if a in seeds}
        edges = {edge for edge in links if edge[0] in downstream or edge[1] in upstream}
        nodes = seeds | {key for edge in edges for key in edge[:2]}
        return dict(
            nodes={
                k: {f: v for f, v in self.nodes[k].items() if f != "digest"}
                for k in sorted(nodes)
            },
            edges=sorted(edges),
        )


def compare_types(left, right, diagram=None):
    a, b = Types(left), Types(right)
    changes = {}
    for key in sorted(a.nodes.keys() | b.nodes.keys()):
        if key not in a.nodes:
            changes[key] = "added"
        elif key not in b.nodes:
            changes[key] = "removed"
        elif a.nodes[key]["digest"] != b.nodes[key]["digest"]:
            changes[key] = "edited"
    if diagram is None:
        return dict(changes=changes, before=a.slice(changes), after=b.slice(changes))
    from .class_diagram import ClassDiagram

    full = ClassDiagram(a.nodes, b.nodes)
    before = a.slice(changes, full.before)
    after = b.slice(changes, full.after)
    diagram.update(full.export())
    return dict(changes=changes, before=before, after=after)
