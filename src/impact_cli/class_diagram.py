"""Compact repository-wide declaration graph for the offline HTML board."""

from collections import defaultdict


class ClassDiagram:
    def __init__(self, before, after):
        self.nodes = []
        self.ids = {}
        self.edges = defaultdict(lambda: (set(), set()))
        for key in sorted(before.keys() | after.keys()):
            node = after.get(key) or before[key]
            self.ids[key] = len(self.nodes)
            self.nodes.append(
                [
                    node["path"],
                    node["name"],
                    node["test"],
                    *[
                        (side[key]["kind"], side[key]["line"]) if key in side else None
                        for side in (before, after)
                    ],
                ]
            )

    def before(self, source, target, kind, line, prop):
        self.edges[self.ids[source], self.ids[target], kind, prop][0].add(line)

    def after(self, source, target, kind, line, prop):
        self.edges[self.ids[source], self.ids[target], kind, prop][1].add(line)

    def export(self):
        return dict(
            nodes=self.nodes,
            edges=[
                [*key, sorted(old), sorted(new)]
                for key, (old, new) in sorted(self.edges.items())
            ],
        )
