"""Follow declared Kotlin types through call chains, properties and extensions."""

from collections import defaultdict


# Too common on collections and results to match without knowing the receiver type.
STANDARD = set(
    "all any associate contains copy count distinct drop filter find first firstOrNull"
    " flatMap fold forEach get getOrDefault getOrElse getOrNull getOrThrow groupBy"
    " invoke isEmpty isNotEmpty joinToString last lastOrNull map mapNotNull max min"
    " minus none onEach onFailure onSuccess orEmpty partition plus reduce set single"
    " singleOrNull size sorted sum sumOf take toList toMap toSet toString zip".split()
)


class KotlinTypes:
    def __init__(self, index):
        self.index = index
        self.classes = {}
        self.found = {}
        self.extensions = defaultdict(list)
        for path, u in sorted(index.units.items()):
            if u.lang != "kotlin":
                continue
            for decl in u.declarations:
                self.classes.setdefault(
                    self.join(u.package, decl["name"]), (path, decl["name"])
                )
            for fn in u.functions:
                if fn.receiver:
                    self.extensions[fn.name].append(fn)

    @staticmethod
    def join(*parts):
        return ".".join(filter(None, parts))

    def qualify(self, u, name):
        """A declared class becomes package-qualified. Other types keep their name."""
        root, dot, rest = name.partition(".")
        for full in (
            u.imports.get(root, ("",))[0] + dot + rest,
            self.join(u.package, name),
        ):
            if full in self.classes:
                return full
        return name

    def resolve(self, u, f, target, untyped=False):
        *path, name = target.split(".")
        if untyped:
            owner = None
        elif path:
            owner = self.type_of(u, f, path)
        else:
            owner = self.qualify(u, f.receiver) if f.receiver else None
        if owner:
            found = self.members(owner, name)
            if found:
                return found, "receiver"
        if not owner and (not path or name in STANDARD):
            return None
        found = [
            fn.key
            for fn in self.extensions.get(name, ())
            if self.visible(u, f, fn, bool(owner))
            and (
                not owner
                or self.qualify(self.index.units[fn.path], fn.receiver) == owner
            )
        ]
        return (found, "extension") if found else None

    def visible(self, u, f, fn, typed):
        """Without a known receiver type, require the same file or an import."""
        if fn.owner and (fn.path != u.path or fn.owner != f.owner):
            return False
        package = self.index.units[fn.path].package
        return (
            fn.path == u.path
            or u.imports.get(fn.name, ("",))[0] == self.join(package, fn.name)
            or (typed and package == u.package)
        )

    def members(self, owner, name):
        if (owner, name) not in self.found:
            self.found[owner, name] = self.find_members(owner, name)
        return self.found[owner, name]

    def find_members(self, owner, name):
        pending, seen = [owner], set()
        while pending:
            cls = pending.pop(0)
            if cls in seen or cls not in self.classes:
                continue
            seen.add(cls)
            path, local = self.classes[cls]
            found = [
                k
                for k in self.index.files.get((path, local, name), [])
                if not self.index.symbols[k].receiver
            ]
            if found:
                return found
            pending += self.supertypes(cls)
        return []

    def supertypes(self, cls):
        path, local = self.classes[cls]
        u = self.index.units[path]
        return [
            self.qualify(u, target)
            for owner, target, kind, *_ in u.type_uses
            if owner == local and kind == "extends"
        ]

    def property_type(self, owner, name):
        if owner not in self.classes:
            return None
        path, local = self.classes[owner]
        u = self.index.units[path]
        found = u.types.get((local, name))
        return self.qualify(u, found) if found else None

    def returned(self, options):
        if len(options) != 1:
            return None
        fn = self.index.symbols[options[0]]
        if not fn.returns:
            return None
        return self.qualify(self.index.units[fn.path], fn.returns)

    def type_of(self, u, f, path):
        first, *rest = path
        owner = self.first_type(u, f, first)
        for i, part in enumerate(rest):
            if not owner:
                return None
            if part.endswith("()"):
                name = part[:-2]
                found = self.members(owner, name) or [
                    fn.key
                    for fn in self.extensions.get(name, ())
                    if self.visible(u, f, fn, True)
                    and self.qualify(self.index.units[fn.path], fn.receiver) == owner
                ]
                if found or name not in ("apply", "also"):
                    owner = self.returned(found)
            elif owner + "." + part in self.classes:
                owner = owner + "." + part
            else:
                owner = self.property_type(owner, part)
        return owner

    def first_type(self, u, f, part):
        if part == "this":
            name = f.receiver or f.owner
            return self.qualify(u, name) if name else None
        if part.endswith("()"):
            name = part[:-2]
            options, _ = self.index.resolve(u, f, name)
            if options:
                return self.returned(options)
            full = self.qualify(u, name)
            return full if full in self.classes else None
        found = (
            f.types.get(part) or u.types.get((f.owner, part)) or u.types.get(("", part))
        )
        if found:
            return self.qualify(u, found)
        if f.receiver:
            found = self.property_type(self.qualify(u, f.receiver), part)
            if found:
                return found
        full = self.qualify(u, part)
        return full if full in self.classes else None
