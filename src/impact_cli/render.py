"""Small review projections. Full paths and all extracted edges stay local in the JSON."""

from collections import Counter, defaultdict
from html import escape
from pathlib import Path
import hashlib
import json
import re
from urllib.parse import quote
import resvg_py
from .layout import layout
from . import prompt

COLORS = {
    "entry": ("#e4efff", "#85a9dd"),
    "context": ("#fff", "#bccbd9"),
    "added": ("#dff6ed", "#64b798"),
    "edited": ("#ffedd0", "#df9d40"),
    "removed": ("#ffe3e1", "#c87572"),
    "relinked": ("#ede7ff", "#9884d6"),
}


def safe(s, limit=110):
    value = re.sub(r"[^a-zA-Z0-9_ .:/{}(),?+$-]", " ", s)
    if len(value) > limit:
        return value[: limit // 2] + "…" + value[-limit // 2 :]
    return value


def overview(side):
    nodes = side["nodes"]
    origins = sorted(
        side["entries"],
        key=lambda e: (e["path"][-1], e["path"][-2:-1], e["kind"], e["name"]),
    )
    cols = [{}, {}, {}]
    links = set()

    def put(c, key, label, subtitle, kind, ref):
        cols[c].setdefault(key, (label, subtitle, kind, ref))

    if origins:
        for i, e in enumerate(origins[:10]):
            path = e["path"]
            a = "origin" + str(i)
            put(
                0,
                a,
                e["name"],
                e["kind"]
                + (" · possible · " if e.get("possible") else " · ")
                + nodes[path[0]]["domain"],
                "entry",
                path[0],
            )
            mid = path[-2] if len(path) > 1 else None
            dest = path[-1]
            if mid:
                put(1, mid, nodes[mid]["label"], nodes[mid]["domain"], "context", mid)
                links.add((a, mid, len(path) - 2))
                links.add((mid, dest, 0))
            else:
                links.add((a, dest, 0))
            put(
                2,
                dest,
                nodes[dest]["label"],
                nodes[dest]["domain"],
                nodes[dest]["change"],
                dest,
            )
        omitted = len(origins) - len(cols[0])
    else:
        changed = sorted(
            (k for k, n in nodes.items() if n["depth"] == 0),
            key=lambda k: (nodes[k]["test"], k),
        )
        selected = set(changed[:10])
        for k in changed[:10]:
            n = nodes[k]
            group = "file:" + n["path"]
            put(
                0,
                group,
                Path(n["path"]).name,
                n["module"] + " · " + n["domain"],
                "context",
                k,
            )
            put(1, k, n["label"], n["domain"], n["change"], k)
            links.add((group, k, -1))
        omitted = len(changed) - len(selected)
    return [c for c in cols if c], sorted(links), omitted


def title_lines(label):
    lines = []
    while len(label) > 31:
        if len(lines) == 2:
            return lines + [label[:29] + "…"]
        ends = [
            m.end()
            for m in re.finditer(r"[./ -]|(?<=[a-z])(?=[A-Z])", label)
            if 8 <= m.end() <= 31
        ]
        cut = ends[-1] if ends else 31
        lines.append(label[:cut].strip())
        label = label[cut:].strip()
    return lines + [label]


def render(side, name, ref):
    cols, links, omitted = overview(side)
    rows = max([len(c) for c in cols] or [1])
    w, h = 1160, 164 + rows * 134
    buf = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" font-family="Arial, Helvetica, DejaVu Sans, sans-serif">',
        '<defs><pattern id="dots" width="18" height="18" patternUnits="userSpaceOnUse"><circle cx="3" cy="3" r=".9" fill="#d9dfe5"/></pattern><marker id="tip" markerWidth="7" markerHeight="7" refX="6" refY="3" orient="auto"><path fill="#71889f" d="M0 0L6 3L0 6Z"/></marker></defs>',
        '<rect width="100%" height="100%" fill="#f8fafc"/><rect width="100%" height="100%" fill="url(#dots)"/>',
        '<rect width="100%" height="85" fill="#223951"/>',
    ]

    def label(x, y, value, size=15, color="#20344a", weight=500):
        value = re.sub(r"[\x00-\x1f]", " ", value)
        buf.append(
            f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" font-weight="{weight}">{escape(value)}</text>'
        )

    label(28, 36, "Change impact  /  " + name, 24, "white", 700)
    label(
        28,
        63,
        "Static candidates   ·   "
        + ref[:12]
        + "   ·   "
        + str(len(side["entries"]))
        + " entry bindings   ·   "
        + str(len(side["nodes"]))
        + " symbols",
        15,
        "#d1e5f6",
    )
    captions = (
        ["ENTRY POINTS", "NEAREST CALLER", "CHANGED METHOD"]
        if side["entries"]
        else ["SOURCE FILE", "CHANGED SYMBOL"]
    )
    if len(cols) == 2 and side["entries"]:
        captions.pop(1)
    # Entry rows are sorted by destination and nearest caller. Use their
    # centers to reserve a clear horizontal lane for directly edited handlers.
    lanes = defaultdict(list)
    if len(cols) == 3:
        first, middle, last = cols
        row_for = {key: row for row, key in enumerate(first)}
        for a, b, _ in links:
            if a in first:
                lanes[b].append(row_for[a])
        direct = set(lanes).intersection(last)
        for a, b, _ in links:
            if a in middle and b not in direct:
                lanes[b].extend(lanes[a])
    positions = {}
    for col, members in enumerate(cols):
        x = 28 + col * (790 if len(cols) == 2 else 395)
        label(x, 115, captions[col], 13, "#5b7085", 700)
        for row, k in enumerate(members):
            center = (rows / len(members)) * (row + 0.5) - 0.5
            if k in lanes:
                center = (min(lanes[k]) + max(lanes[k])) / 2
            positions[k] = (x, 129 + center * 134)
    mermaid = ["flowchart TD"]
    ids = {k: "n" + str(i) for i, k in enumerate(positions)}
    for a, b, hops in links:
        x, y = positions[a]
        u, v = positions[b]
        x += 314
        y += 54
        v += 54
        mid = (x + u) / 2
        dash = ' stroke-dasharray="5 4"' if hops > 0 else ""
        buf.append(
            f'<path d="M{x} {y} C{mid} {y} {mid} {v} {u - 2} {v}" stroke="#71889f" stroke-width="2" fill="none" marker-end="url(#tip)"{dash}/>'
        )
    for members in cols:
        for k, (text, sub, kind, node) in members.items():
            x, y = positions[k]
            fill, stroke = COLORS[kind]
            buf.append(
                f'<g data-id="{escape(node)}"><rect x="{x}" y="{y}" width="314" height="108" rx="12" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>'
            )
            label(x + 14, y + 22, (kind + " · " + sub).upper()[:37], 12, "#465e75", 600)
            for j, line in enumerate(title_lines(text)):
                label(x + 14, y + 48 + 21 * j, line, 15, "#1d3045", 600)
            buf.append("</g>")
            mermaid.extend(
                [
                    f'    {ids[k]}["{safe(text)}"]',
                    f"    style {ids[k]} fill:{fill},stroke:{stroke},color:#21364a",
                ]
            )
    for a, b, hops in links:
        op = "-.->" if hops > 0 else ("---" if hops < 0 else "-->")
        mermaid.append(f"    {ids[a]} {op} {ids[b]}")
    if not positions:
        label(32, 178, "No mapped symbols in this snapshot.", 20)
        mermaid.append('    empty["No mapped symbols in this snapshot"]')
    note = (
        "Dashed lines compress intermediate calls."
        if side["entries"]
        else "File membership only. No entry path found in this slice."
    )
    if omitted:
        note += f"  +{omitted} omitted from preview."
    label(28, h - 20, note, 14, "#4d6176")
    return "".join(buf) + "</svg>", "\n".join(mermaid) + "\n"


def visible_sides(data, charts):
    sides = [side for side in ("after", "before") if data[side]["nodes"]]
    if len(sides) == 2 and charts["after"] == charts["before"]:
        return ["after"]
    return sides


def certificate(data):
    details = data.get("change_details", {})
    order = data.get("reading_order", [])
    lines = [
        "### Where to start",
        f"Peak risk {data.get('risk', 0)}/100 · {sum(details[k]['contract_changed'] for k in order)} contract changes · {sum(not (details[k]['candidate_test'] or details[k].get('possible_test')) for k in order)} without a mapped test caller",
    ]
    if data.get("since"):
        since = data["since"]
        lines.append(
            f"Since `{since['revision'][:12]}` · {len(since['symbols'])} newly changed symbols · {len(since['entries'])} newly impacted bindings"
        )
    for k in order[:5]:
        d = details[k]
        node = data["after"]["nodes"].get(k) or data["before"]["nodes"][k]
        lines.append(
            f"- [ ] `{safe(node['label'])}` · {d['change_kind']}"
            + prompt.review_signals(d)
        )
    structure = data.get("structure")
    if structure and len(data["changed_files"]) >= 2:
        from .structure import tree_lines

        scope = structure["containment"]
        lines.extend(
            [
                "",
                "### Affected structure",
                f"{scope['scope']} · {len(scope['touched_modules'])} production modules",
            ]
        )
        folders = tree_lines(structure["after"])
        if folders:
            lines.extend(["```text", *(safe(row) for row in folders), "```"])
        deleted = sorted(
            set(structure["files"]["before"]) - set(structure["files"]["after"])
        )
        for path in deleted[:3]:
            lines.append(f"- Removed `{safe(path)}`")
    for field, title in [
        ("boundary_violations", "Boundary violations"),
        ("new_module_edges", "New dependencies"),
        ("new_cycles", "New cycles"),
    ]:
        rows = data.get(field, [])
        if rows:
            lines.append(f"**{title} · {len(rows)}**")
            for r in rows[:5]:
                if field == "new_cycles":
                    lines.append("- " + ", ".join("`" + safe(k) + "`" for k in r[:5]))
                else:
                    a, b, line, _ = r["sites"][0]
                    lines.append(
                        f"- `{safe(r['source'])}` → `{safe(r['target'])}` · `{safe(a)}` L{line}"
                    )
    history = data.get("history", {})
    for row in history.get("missing_cochanges", [])[:4]:
        lines.append(
            f"- Check `{safe(row['peer'])}` · changed with `{safe(row['path'])}` in {row['ratio']:.0%} of its recent commits"
        )
    for row in history.get("hotspots", [])[:3]:
        lines.append(
            f"- Hotspot · `{safe(row['path'])}` in {row['commits']} recent commits"
        )
    if history.get("shallow"):
        lines.append("Shallow checkout. Co-change history unavailable.")
    receipts = data.get("receipts", [])
    if receipts:
        lines.append(
            "**Local verification** · "
            + ", ".join(
                f"{n} {safe(k)}"
                for k, n in sorted(
                    Counter(
                        "stale" if r.get("stale") else r["status"] for r in receipts
                    ).items()
                )
            )
        )
    else:
        lines.append("No local verification receipts for this comparison.")
    return "\n".join(lines[:-1]) + "\n\n" + lines[-1] + "\n"


def summary(data, charts, images=None):
    a, b = data["before"], data["after"]
    counts = Counter(data["changes"].values())

    def routes(side):
        return {(x["kind"], x["name"]) for x in side["entries"]}

    old, new = routes(a), routes(b)
    lines = [
        "<!-- impact-cli:report:v1 -->",
        "## Change impact",
        f"`{data['base'][:12]}` → `{data['head'][:12]}` · {len(data['changed_files'])} changed files · {len(data['changes'])} changed symbols",
        " · ".join(
            f"{counts[t]} {t}" for t in ("added", "edited", "removed", "relinked")
        ),
        certificate(data),
        "### Entry points with a path to a change",
        "| Binding | Before | After |\\n|---|---:|---:|".replace("\\n", "\n")
        + "".join(
            f"\n| {title} | {sum(k == kind for k, _ in old)} | {sum(k == kind for k, _ in new)} |"
            for kind, title in [
                ("http", "HTTP routes"),
                ("screen", "Screens"),
                ("job", "Scheduled jobs"),
                ("worker", "Queue listeners"),
            ]
        ),
    ]
    for label, items in [
        ("Only in the new slice", new - old),
        ("Only in the old slice", old - new),
        ("In both slices", old & new),
    ]:
        if items:
            names = [f"- `{safe(n)}`" for _, n in sorted(items)[:10]]
            if len(items) > 10:
                names.append(f"- +{len(items) - 10} more")
            lines.append("**" + label + "**\n\n" + "\n".join(names))
    if data["changes"]:
        groups = defaultdict(list)
        for k, v in data["changes"].items():
            n = b["nodes"].get(k) or a["nodes"][k]
            groups[n["path"]].append(
                (n["line"], n.get("last", n["line"]), n["label"], v)
            )
        rows = []

        def link(path, line, last, name, change):
            label = "`" + safe(name) + "`"
            if data.get("project") and len(quote(path)) <= 360:
                ref = data["base" if change == "removed" else "head"]
                label = f"[{label}](https://github.com/{data['project']}/blob/{ref}/{quote(path)}#L{line}-L{last})"
            return f"{label} ({change})"

        for path, items in sorted(groups.items())[:14]:
            title = "`" + safe(path) + "`"
            if (
                data.get("project")
                and data.get("pr_number")
                and path in data["changed_files"]
            ):
                anchor = hashlib.sha256(path.encode()).hexdigest()
                title = f"[{title}](https://github.com/{data['project']}/pull/{data['pr_number']}/files#diff-{anchor})"
            row = (
                "- "
                + title
                + " · "
                + ", ".join(link(path, *item) for item in sorted(items)[:3])
            )
            if len(items) > 3:
                row += f" +{len(items) - 3} more"
            rows.append(row)
        if len(groups) > 14:
            rows.append(f"- +{len(groups) - 14} more files")
        lines.append("### Changed symbols\n\n" + "\n".join(rows))

        def targets(items):
            names = [
                f"`{safe(target.split('/')[-1].replace('#', ' / '), 220)}`"
                for target, _ in items[:2]
            ]
            if len(items) > 2:
                names.append(f"+{len(items) - 2} more")
            return ", ".join(names) or "—"

        deltas = [
            (b["nodes"][k], v)
            for k, v in data["call_deltas"].items()
            if not b["nodes"][k]["test"]
        ]
        if deltas:
            rows = ["| Caller | Lost target | Gained target |", "|---|---|---|"]
            for node, delta in deltas[:8]:
                rows.append(
                    f"| `{safe(node['label'])}` L{node['line']} | {targets(delta['removed'])} | {targets(delta['added'])} |"
                )
            lines.append(
                f"### Call changes in {len(deltas)} existing production symbols"
                + (" (first 8)" if len(deltas) > 8 else "")
                + "\n\n"
                + "\n".join(rows)
            )
        sides = visible_sides(data, charts)
        if len(sides) == 1 and a["nodes"] and b["nodes"]:
            lines.append(
                "Both revisions have the same overview. Calls inside those paths can still differ."
            )
        for side in sides:
            title = "Proposed" if side == "after" else "Baseline"
            if images:
                lines.append(f"![{title} impact]({images[side]})")
            if images or side == "before":
                lines.append(
                    f"<details><summary>{title} graph · Mermaid</summary>\n\n```mermaid\n{charts[side]}```\n\n</details>"
                )
            else:
                lines.append("```mermaid\n" + charts[side] + "```")
    lines.append(
        f"**Review scope** · {len(b['nodes']) - counts['added'] - counts['edited'] - counts['relinked']} additional caller symbols · {len(b['tests'])} candidate test callers in the proposed graph. Relinked symbols have different resolved targets."
    )
    lines.append(
        "**Analysis limits**  \nStatic source paths include conditional calls. These counts do not prove execution or an outcome change. Disappearing paths can reflect deleted helpers or resolution gaps."
    )
    for key, title in [("before", "Base"), ("after", "Head")]:
        side = data[key]
        failed = set(data["changed_files"]) & set(side["parse_issues"])
        gaps = ", ".join(
            f"{count} {reason.replace('_', ' ')}"
            for reason, count in side["gap_counts"].items()
        )
        gap_summary = f" ({gaps})" if gaps else ""
        lines.append(
            f"{title} · {len(side['parse_issues'])} files with parse issues ({len(failed)} changed) · {side['unresolved']} unresolved calls in view{gap_summary} · {side['frontier']} callers beyond the depth limit."
        )
    commands = [
        cmd
        for cmd in data.get("test_commands", [])
        if len(cmd) <= 500 and "\n" not in cmd and "```" not in cmd
    ]
    if commands:
        extra = (
            f"\n\nFirst 12 of {len(commands)} commands." if len(commands) > 12 else ""
        )
        lines.append(
            "<details><summary>Suggested test commands</summary>\n\nReview before running in a trusted checkout.\n\n```sh\n"
            + "\n".join(commands[:12])
            + "\n```"
            + extra
            + "\n\n</details>"
        )
    notes = data.get("file_notes", {})
    if data["unmapped"]:
        lines.append(
            f"{len(data['unmapped'])} files without mapped symbol changes, including "
            + ", ".join(
                "`" + safe(p) + "`" + (f" ({safe(notes[p])})" if p in notes else "")
                for p in data["unmapped"][:4]
            )
            + "."
        )
    from .github import defuse_mentions

    if data.get("quality"):
        from .quality import markdown

        lines.append(
            "<details><summary>Quality drift and mutation tests</summary>\n\n"
            + markdown(data["quality"])
            + "\n\n</details>"
        )
    # Only metadata goes to GitHub. Leave room for managed-comment markers.
    brief = prompt.overview(data)
    if len(brief) > 5500:
        brief = (
            brief.split("## Architecture and gaps")[0][:4700]
            + "\n… See the local report for remaining details."
        )
    block = (
        "<details><summary>Ask an AI agent about this PR</summary>\n\n"
        + prompt.fenced(brief, "markdown", 4)
        + "\n\n</details>"
    )
    body = defuse_mentions("\n\n".join(lines))
    if len(body) + len(block) < 64000:
        body += "\n\n" + block
    return body + "\n"


def review_ids(data, trees):
    # A mark covers exactly one path and both versions of the file, even for deletions.
    before, after = trees if trees is not None else ({}, {})
    result = []
    for path in data["changed_files"]:
        pair = (
            (before.get(path), after.get(path))
            if trees is not None
            else (data["base"], data["head"])
        )
        raw = json.dumps([path, *pair], ensure_ascii=True).encode()
        result.append(hashlib.sha256(raw).hexdigest())
    return result


def report_files(
    data, patches=None, *, trees=None, snippets=None, diagram=None, logic=None
):
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    files = {"impact.json": (raw + "\n").encode("utf8")}
    charts = {}
    svgs = {}
    for key, title in [("before", "Baseline"), ("after", "Proposed")]:
        svg, mmd = render(data[key], title, data["base" if key == "before" else "head"])
        charts[key] = mmd
        svgs[key] = svg
        files[key + ".mmd"] = mmd.encode("utf8")
        files[key + ".png"] = resvg_py.svg_to_bytes(svg_string=svg, zoom=2)
    tpl = Path(__file__).with_name("board.html").read_text(encoding="utf8")
    tpl = tpl.replace(
        "/*walkthrough.css*/",
        "\n".join(
            Path(__file__).with_name(name).read_text(encoding="utf8")
            for name in (
                "walkthrough.css",
                "navigation.css",
                "class_diagram.css",
                "logic.css",
            )
        ),
    )
    tpl = tpl.replace("/*REVIEW_IDS*/", json.dumps(review_ids(data, trees)))
    for asset in (
        "map",
        "diff",
        "review",
        "walkthrough",
        "structure",
        "progress",
        "prompt",
        "navigation",
        "types",
        "class_layout",
        "class_diagram",
        "logic",
    ):
        tpl = tpl.replace(
            f"/*{asset}*/",
            Path(__file__).with_name(asset + ".js").read_text(encoding="utf8"),
        )
    template = dict(
        overview=prompt.overview_body(data),
        intents=prompt.INTENTS,
        guidance=prompt.GUIDANCE,
        questions=prompt.QUESTIONS,
    )
    tpl = tpl.replace(
        "/*PROMPT_TEMPLATE*/",
        json.dumps(template).replace("<", r"\u003c").replace("/", r"\/"),
    )
    tpl = tpl.replace(
        "/*SITE_PREVIEWS*/",
        json.dumps(snippets or {}).replace("<", r"\u003c").replace("/", r"\/"),
    )
    tpl = tpl.replace(
        "/*CLASS_DATA*/",
        json.dumps(diagram or {}, separators=(",", ":"))
        .replace("<", r"\u003c")
        .replace("/", r"\/"),
    )
    tpl = tpl.replace(
        "/*LOGIC_DATA*/",
        json.dumps(logic or {}, separators=(",", ":"))
        .replace("<", r"\u003c")
        .replace("/", r"\/"),
    )
    maps = {key: layout(data[key]) for key in svgs}
    payload = json.dumps(
        [data, svgs, charts, maps, patches or {}], ensure_ascii=True
    ).replace("<", r"\u003c")
    files["board.html"] = tpl.replace("/*PAYLOAD*/", payload).encode("utf8")
    return files
