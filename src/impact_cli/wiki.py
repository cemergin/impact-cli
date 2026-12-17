"""A deterministic Markdown map of the impact slice in the saved report."""

from collections import defaultdict
from .render import safe
from .structure import tree_lines


def export(data):
    lines = [
        "# Change impact by module",
        "",
        f"Compared `{safe(data['base'])}` with `{safe(data['head'])}`.",
        "",
        "Paths follow resolved calls from each binding to a nearest change. A static path may be conditional.",
    ]
    for side, title in (("after", "Proposed"), ("before", "Baseline")):
        graph = data[side]
        groups = defaultdict(list)
        for k, n in sorted(graph["nodes"].items()):
            if not n["test"]:
                groups[n["module"]].append(k)
        lines.extend(
            [
                "",
                "## " + title,
                "",
                f"{len(groups)} modules · {len(graph['entries'])} bindings · {graph['frontier']} callers beyond the depth limit",
            ]
        )
        if structure := data.get("structure"):
            lines.extend(
                [
                    "",
                    "### Changed folders",
                    "",
                    "```text",
                    *(safe(row) for row in tree_lines(structure[side])),
                    "```",
                ]
            )
            edges = structure["module_graph"][side]["edges"]
            if edges:
                lines.extend(
                    [
                        "",
                        "### Production dependencies",
                        "",
                        "| From | To | Calls |",
                        "| --- | --- | ---: |",
                    ]
                )
                for e in edges:
                    lines.append(
                        f"| {safe(e['source'])} | {safe(e['target'])} | {e['calls']} |"
                    )
        for module, keys in sorted(groups.items()):
            lines.extend(["", "### `" + safe(module) + "`", ""])
            for entry in graph["entries"]:
                if graph["nodes"][entry["path"][0]]["module"] == module:
                    chain = " → ".join(
                        "`" + safe(graph["nodes"][k]["label"]) + "`"
                        for k in entry["path"]
                    )
                    lines.append("- **" + safe(entry["name"]) + "** → " + chain)
            for k in keys:
                n = graph["nodes"][k]
                if not n["depth"]:
                    lines.append(
                        f"- {n.get('change_kind', n['change'])} · `{safe(n['label'])}` · `{safe(n['path'])}` L{n['line']}"
                    )
            if all(graph["nodes"][k]["depth"] for k in keys):
                lines.append(f"- {len(keys)} caller symbols in this slice")
    return "\n".join(lines) + "\n"
