"""Deterministic layered call graph for the offline board.

Keep the compact PR projection independent. Every map edge is either a binding
or an observed link in the selected revision. Long wires pass through reserved
slots so they cannot disappear behind intervening cards.
"""

from collections import defaultdict
from statistics import mean

MAX_NODES = 700
MAX_EDGES = 2000
MAX_SLOTS = 18000


def ranks(keys, children):
    # Iterative DFS marks only edges to the active stack as feedback edges.
    # Removing those for ranking lets recursive calls stay visible.
    active, done, feedback, order = set(), set(), set(), []
    for key in keys:
        if key in done:
            continue
        stack = [(key, iter(children[key]))]
        active.add(key)
        while stack:
            parent, exits = stack[-1]
            child = next(exits, None)
            if child is None:
                active.remove(parent)
                done.add(parent)
                order.append(parent)
                stack.pop()
            elif child in active:
                feedback.add((parent, child))
            elif child not in done:
                active.add(child)
                stack.append((child, iter(children[child])))
    rank = dict.fromkeys(keys, 0)
    for a in reversed(order):
        for b in children[a]:
            if (a, b) not in feedback:
                rank[b] = max(rank[b], rank[a] + 1)
    return rank, feedback


def layout(side):
    nodes = side["nodes"]
    visible = {k for k, n in nodes.items() if not n["test"]} or set(nodes)
    bindings = {}
    preferred = {}
    for i, entry in enumerate(side["entries"]):
        marker = f"@{i}"
        bindings[marker] = i
        preferred[marker] = None
        preferred.update(dict.fromkeys(entry["path"]))
    preferred.update(
        dict.fromkeys(sorted(visible, key=lambda k: (nodes[k]["depth"], k)))
    )
    keys = list(preferred)[:MAX_NODES]
    shown = set(keys)
    pairs = {(a, b) for a, b, *_ in side["edges"] if a in visible and b in visible}
    pairs.update(
        (marker, side["entries"][i]["path"][0]) for marker, i in bindings.items()
    )
    edges = sorted((a, b) for a, b in pairs if a in shown and b in shown)[:MAX_EDGES]
    children = defaultdict(list)
    for a, b in edges:
        children[a].append(b)
    rank, feedback = ranks(keys, children)
    columns = [[] for _ in range(max(rank.values(), default=-1) + 1)]
    for k in keys:
        columns[rank[k]].append(k)

    # Split long edges into single-layer segments for crossing minimization.
    previous, following = defaultdict(list), defaultdict(list)
    routes = []
    count = len(keys)
    for a, b in sorted(edges, key=lambda pair: abs(rank[pair[1]] - rank[pair[0]])):
        if (a, b) in feedback:
            routes.append((a, b, None))
            continue
        if count + rank[b] - rank[a] - 1 > MAX_SLOTS:
            continue
        route = [a]
        for step in range(rank[a] + 1, rank[b]):
            count += 1
            columns[step].append(count)
            route.append(count)
        route.append(b)
        routes.append((a, b, route[1:-1]))
        for left, right in zip(route, route[1:]):
            previous[right].append(left)
            following[left].append(right)

    # Each real node occupies a full row, pass-through wires just a narrow gap.
    def position(column):
        y = 0
        for k in column:
            height = 124 if isinstance(k, str) else 16
            centers[k] = y + height // 2
            y += height
        return y

    centers = {}
    for column in columns:
        position(column)
    for _ in range(4):
        for layers, adj in [(columns, previous), (reversed(columns), following)]:
            for column in layers:
                column.sort(
                    key=lambda k: mean(centers[n] for n in adj[k])
                    if adj[k]
                    else centers[k]
                )
                position(column)
    height = max((position(c) for c in columns), default=0)
    for column in columns:
        offset = (height - position(column)) // 2
        for k in column:
            centers[k] += offset
    return {
        "cards": [[k, rank[k], centers[k], bindings.get(k)] for k in keys],
        "links": [
            [a, b, None if route is None else [centers[k] for k in route]]
            for a, b, route in routes
        ],
        "levels": len(columns),
        "height": height,
        "omitted": len(preferred) - len(keys),
        "omitted_links": len(pairs) - len(routes),
    }
