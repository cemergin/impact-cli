"""Join explicit, local events to one report without persisting source or raw logs."""

from collections import defaultdict
from contextlib import closing
import hashlib
import json
import re
import sqlite3

from .redact import sanitize


def hunk_summary(patches):
    result = {}
    for path, patch in sorted(patches.items()):
        hunks = []
        for old, start, rows in patch.get("hunks", []):
            changed = [r[1:] for r in rows if r.startswith(("+", "-"))]
            hunks.append(
                dict(
                    line=start,
                    last=start + max(0, sum(not r.startswith("-") for r in rows) - 1),
                    old_line=old,
                    old_last=old + max(0, sum(not r.startswith("+") for r in rows) - 1),
                    conditional=any(
                        re.search(
                            r"\b(if|else|elif|when|switch|case|unless|except|catch)\b|\?|&&|\|\|",
                            row,
                        )
                        for row in changed
                    ),
                    digest=hashlib.sha256("".join(rows).encode()).hexdigest(),
                )
            )
        if hunks:
            result[path] = hunks
    return result


def _key(data):
    fields = (
        "base",
        "head",
        "changed_files",
        "changes",
        "hunks",
        "blobs",
        "depth",
        "project",
    )
    return hashlib.sha256(
        json.dumps([data.get(k) for k in fields], sort_keys=True).encode()
    ).hexdigest()


def _later(edit, run, positions):
    if edit.get("time") is not None and run.get("time") is not None:
        if edit["time"] != run["time"]:
            return edit["time"] > run["time"]
    return (
        edit["session"] == run["session"]
        and positions[edit["id"]] > positions[run["id"]]
    )


def build(data, events):
    """Shell logs establish chronology. Only validated check receipts attest to blobs."""
    targets = defaultdict(set)
    symbols = {}
    edges = set()
    for key in data["changes"]:
        for side in ("after", "before"):
            node = data[side]["nodes"].get(key)
            if node:
                targets[node["path"]].add(key)
                symbols[key] = node, side
                break
    for path in data.get("changed_files", []):
        if not targets[path]:
            targets[path].add(path)
    for side in ("before", "after"):
        for entry in data[side].get("entries", []):
            for key in entry.get("path", []):
                if key in symbols:
                    edges.add((key, "impacts", f"{side}:{entry['name']}"))
    hunks = defaultdict(list)
    for path, rows in data.get("hunks", {}).items():
        for n, row in enumerate(rows):
            hid = f"{path}@@{row['line']}:{n}"
            for key in targets[path]:
                if key in symbols:
                    node, side = symbols[key]
                    prefix = "old_" if side == "before" else ""
                    if (
                        node["line"] > row[prefix + "last"]
                        or node["last"] < row[prefix + "line"]
                    ):
                        continue
                edges.add((hid, "in", key))
            hunks[path].append((hid, row))
    active = set()
    pending = defaultdict(list)
    edits = defaultdict(list)
    by_session = defaultdict(set)
    positions = {e["id"]: i for i, e in enumerate(events)}
    for e in events:
        session, kind = e["session"], e["kind"]
        if kind in ("request", "plan", "decision"):
            if kind == "request":
                pending[session] = []
            pending[session].append(e)
        elif kind == "edit":
            for path in set(e["files"]) & targets.keys():
                by_session[session].add(path)
                edits[path].append(e)
                active.add(e["id"])
                for message in pending[session]:
                    active.add(message["id"])
                    edges.add((message["id"], "motivates", e["id"]))
                for hid, row in hunks[path]:
                    if "line" not in e or row["line"] <= e["line"] <= row["last"]:
                        edges.add((e["id"], "edits", hid))
                for key in targets[path]:
                    if "line" in e and key in symbols:
                        node, _ = symbols[key]
                        if not node["line"] <= e["line"] <= node["last"]:
                            continue
                    edges.add((e["id"], "edits", key))
    runs, stale, verified = [], {}, set()
    failed = set()
    latest = {
        r["command"]: r
        for r in sorted(data.get("receipts", []), key=lambda r: r.get("timestamp", 0))
    }
    receipts = [
        dict(
            id=r["id"],
            session="receipt",
            kind="run",
            time=r["timestamp"],
            files=r.get("covers", list(r["blobs"])),
            command=r["command"],
            status=r["status"],
            stale=r["stale"],
        )
        for r in latest.values()
    ]
    for e in [*events, *receipts]:
        if e["kind"] not in ("run", "command"):
            continue
        scope = (
            set(e["files"]) & targets.keys()
            if e["files"] or e["session"] == "receipt"
            else by_session[e["session"]]
        )
        if not scope:
            continue
        active.add(e["id"])
        if e["kind"] == "command":
            for path in scope:
                edges.add((e["id"], "associated", path))
            continue
        later = set()
        for path in scope:
            for key in targets[path]:
                edges.add(
                    (
                        e["id"],
                        "checks" if e["session"] == "receipt" else "associated",
                        key,
                    )
                )
            for hid, _ in hunks[path]:
                edges.add(
                    (
                        e["id"],
                        "covers" if e["session"] == "receipt" else "associated",
                        hid,
                    )
                )
            for edit in edits[path]:
                if _later(edit, e, positions):
                    later.update(targets[path])
                    edges.add((e["id"], "edited_after", edit["id"]))
            if e.get("stale"):
                later.update(targets[path])
                edges.add((e["id"], "edited_after", path))
        if later:
            stale[e["id"]] = sorted(later)
        if e["session"] == "receipt" and e["status"] == "passed":
            verified.update(set().union(*(targets[path] for path in scope)) - later)
        elif e["session"] == "receipt" and e["status"] == "failed":
            failed.update(set().union(*(targets[path] for path in scope)) - later)
        runs.append(
            dict(
                id=e["id"],
                status=e["status"],
                command=e["command"],
                stale=bool(later),
                source=e["session"],
            )
        )
    kept = [
        {**e, "files": sorted(set(e["files"]) & targets.keys())}
        for e in events
        if e["id"] in active
    ]
    return sanitize(
        dict(
            events=kept,
            edges=sorted(edges),
            runs=runs,
            stale=stale,
            unverified=sorted(set().union(*targets.values()) - (verified - failed)),
        )
    )


def save(state, data, graph):
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = state / "graph.sqlite3"
    if db.is_symlink():
        raise ValueError("Refusing a symlinked graph database.")
    key = _key(data)
    with closing(sqlite3.connect(db)) as con, con:
        con.execute("PRAGMA trusted_schema=OFF")
        con.execute(
            "CREATE TABLE IF NOT EXISTS evidence (report TEXT PRIMARY KEY, events TEXT NOT NULL)"
        )
        con.execute(
            "CREATE TABLE IF NOT EXISTS evidence_edges (report TEXT, src TEXT, relation TEXT, dst TEXT, PRIMARY KEY(report,src,relation,dst))"
        )
        con.execute(
            "INSERT OR REPLACE INTO evidence VALUES (?,?)",
            (key, json.dumps(graph["events"], sort_keys=True)),
        )
        con.execute("DELETE FROM evidence_edges WHERE report = ?", (key,))
        con.executemany(
            "INSERT OR IGNORE INTO evidence_edges VALUES (?,?,?,?)",
            ((key, *edge) for edge in graph["edges"]),
        )


def load(state, data):
    """Replay scoped events against current receipts, including newly stale ones."""
    db = state / "graph.sqlite3"
    events = []
    if db.is_file() and not db.is_symlink():
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as con:
            con.execute("PRAGMA trusted_schema=OFF")
            if con.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='evidence'"
            ).fetchone():
                row = con.execute(
                    "SELECT events FROM evidence WHERE report=?", (_key(data),)
                ).fetchone()
                if row:
                    events = json.loads(row[0])
    if events or data.get("receipts"):
        return build(data, events)
    return None
