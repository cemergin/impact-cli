"""Link a method to the ones that override it. Which one runs is decided at runtime."""

from collections import defaultdict

POSSIBLE = "possible"
CONSTRUCTORS = {"constructor", "__init__", "__new__", "__post_init__"}


def link_overrides(index):
    methods = defaultdict(lambda: defaultdict(list))
    for key, fn in index.symbols.items():
        if fn.owner and fn.name not in CONSTRUCTORS:
            methods[fn.path + "#" + fn.owner][fn.name].append(key)
    parents = defaultdict(set)
    for path, u in index.units.items():
        if u.test:
            continue
        for owner, target, kind, *_ in u.type_uses:
            if kind in ("extends", "implements") and path + "#" + owner in methods:
                found = index.types.targets(u, owner, target)
                if len(found) == 1:
                    parents[path + "#" + owner].update(found)
    bases, overrides = defaultdict(list), defaultdict(list)
    for child in sorted(parents):
        for name, keys in methods[child].items():
            for base in nearest(parents, methods, child, name):
                for key in keys:
                    match = signature_match(index, key, keys, methods[base][name])
                    if match:
                        line = index.symbols[match].line
                        bases[key].append((match, line, POSSIBLE))
                        overrides[match].append((key, line, POSSIBLE))
    return bases, overrides


def nearest(parents, methods, child, name):
    """Closest ancestors declaring the method. Farther ones link through them."""
    seen, pending = {child}, sorted(parents[child])
    while pending:
        base = pending.pop()
        if base in seen:
            continue
        seen.add(base)
        if base in methods and name in methods[base]:
            yield base
        elif base in parents:
            pending.extend(sorted(parents[base]))


def signature_match(index, key, siblings, candidates):
    if len(siblings) == len(candidates) == 1:
        return candidates[0]
    signature = index.symbols[key].signature
    return next(
        (c for c in candidates if index.symbols[c].signature == signature), None
    )
