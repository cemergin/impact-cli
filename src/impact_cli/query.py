"""Bounded, read-only queries over a single saved impact report."""

from collections import defaultdict, deque
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3

VERBS = {
    "brief": 0,
    "matrix": 0,
    "structure": 0,
    "outline": 0,
    "why": 1,
    "logic": 1,
    "paths": 1,
    "trace": 2,
    "gaps": 0,
    "tests": 0,
    "history": 1,
    "unverified": 0,
    "stale": 1,
    "fts": 1,
    "sql": 1,
    "cypher": 1,
}


def register(commands):
    from .agents import AGENTS

    query = commands.add_parser(
        "query", help="Inspect a saved report without re-indexing"
    )
    mcp = commands.add_parser("mcp", help="Serve read-only report queries over stdio")
    install = commands.add_parser(
        "install-agent", help="Install a personal skill and MCP configuration"
    )
    for parser in (query, mcp, install):
        parser.add_argument("--repo", type=Path, default=Path.cwd())
    for parser in (query, mcp):
        parser.add_argument(
            "--report", type=Path, help="impact.json or its containing directory"
        )
    query.add_argument("verb", nargs="?", choices=VERBS)
    query.add_argument("targets", nargs="*", metavar="TARGET")
    filters = query.add_mutually_exclusive_group()
    for kind in ("sql", "fts", "cypher"):
        filters.add_argument("--" + kind, metavar="QUERY")
    query.add_argument("--cmd", action="store_true", help="Only show test commands")
    query.add_argument("--json", action="store_true")
    query.add_argument(
        "--budget",
        type=int,
        default=1500,
        help="Token ceiling (conservative UTF-8 byte bound)",
    )
    query.add_argument("--side", choices=("before", "after"), default="after")
    install.add_argument(
        "--agent",
        choices=AGENTS,
        action="append",
        help="Repeat to select multiple clients (default auto-detect)",
    )
    install.add_argument("--uninstall", action="store_true")
    install.add_argument("--dry-run", action="store_true")


def read_report(state, path=None):
    if path is None:
        try:
            path = Path(json.loads((state / "latest.json").read_bytes())["out"])
        except (FileNotFoundError, KeyError, TypeError, ValueError) as exc:
            raise ValueError(
                "No latest report. Run impact analyze or supply --report."
            ) from exc
    if path.is_dir():
        path = path / "impact.json"
    data = json.loads(path.read_bytes())
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("changes"), dict)
        or any(
            not isinstance(data.get(side), dict)
            or not isinstance(data[side].get("nodes"), dict)
            or any(
                not isinstance(data[side].get(field), list)
                for field in ("edges", "entries", "tests")
            )
            for side in ("before", "after")
        )
    ):
        raise ValueError(f"Invalid impact report: {path}")
    return data, path


def _board(path, data):
    """Text and payload of the board saved with this report, else ("", None)."""
    # The optional local board contains source. Only parse its JSON payload,
    # and only when it belongs to this report. Never evaluate JavaScript.
    board = path.with_name("board.html")
    if not board.is_file() or board.is_symlink():
        return "", None
    text = board.read_text(encoding="utf8")
    marker = "const [report,svgs,charts,maps,changes]="
    if marker in text:
        try:
            payload, _ = json.JSONDecoder().raw_decode(
                text, text.index(marker) + len(marker)
            )
            if payload[0] == data:
                return text, payload
        except (ValueError, IndexError, TypeError, KeyError):
            pass
    return "", None


def _patches(path, data):
    _, payload = _board(path, data)
    if payload and len(payload) > 4 and isinstance(payload[4], dict):
        return payload[4]
    return {}


def _saved_logic(path, data):
    text, _ = _board(path, data)
    marker = '<script id="logicData" type="application/json">'
    if marker in text:
        try:
            saved, _ = json.JSONDecoder().raw_decode(
                text, text.index(marker) + len(marker)
            )
            if isinstance(saved, dict) and "functions" in saved:
                return saved
        except ValueError:
            pass
    raise ValueError(
        "Logic is read from the board.html saved with this report. Analyze again."
    )


def _match(graph, target, *, many=False):
    nodes = graph["nodes"]
    if target in nodes:
        return [target]
    ids = {e["path"][0] for e in graph["entries"] if e["name"] == target}
    if not ids:
        ids = {
            k
            for k, n in nodes.items()
            if target in (n["path"], n["label"], n["label"].rsplit(".", 1)[-1])
        }
    if not ids:
        raise ValueError(f"No match in this report slice: {target}")
    if len(ids) > 1 and not many:
        raise ValueError(f"Ambiguous target {target}. Use a key from query outline.")
    return sorted(ids)


def _paths(graph, start, targets, *, reverse=False):
    """Enumerate a shortest-path DAG lazily, bounded by the output consumer."""
    outgoing = defaultdict(set)
    for src, dst, *_ in graph["edges"]:
        if reverse:
            src, dst = dst, src
        outgoing[src].add(dst)
    pending = deque([start])
    distance = {start: 0}
    parents = defaultdict(list)
    while pending:
        node = pending.popleft()
        for child in sorted(outgoing[node]):
            if child not in distance:
                pending.append(child)
                distance[child] = distance[node] + 1
            if distance[child] == distance[node] + 1:
                parents[child].append(node)
    for end in sorted(targets & distance.keys(), key=lambda k: (distance[k], k)):
        stack = [(end, iter(parents[end]))]
        while stack:
            key, options = stack[-1]
            if key == start:
                yield [k for k, _ in (stack if reverse else reversed(stack))]
            parent = next(options, None)
            if parent is None:
                stack.pop()
            else:
                stack.append((parent, iter(parents[parent])))


def _gaps(graph):
    for key, node in sorted(graph["nodes"].items()):
        for gap in node.get("gaps", []):
            reason = gap.get("kind") if isinstance(gap, dict) else gap[0]
            if reason not in ("external", "external_or_builtin"):
                bucket = (
                    "internal_unmatched"
                    if reason in ("internal", "dynamic")
                    else reason
                )
                row = {"symbol": key, "bucket": bucket, "gap": gap}
                if reason == "ambiguous" and not isinstance(gap, dict):
                    row["candidates"] = node.get("ambiguous_candidates", {}).get(
                        f"{gap[1]}:{gap[2]}", []
                    )
                yield row
    for path in graph.get("parse_issues", []):
        yield {"parse_issue": path}
    if graph.get("frontier"):
        yield {"frontier": graph["frontier"]}


def _brief_rows(data):
    after = data["after"]
    from .matrix import unmapped_files

    missing = len(data.get("unmapped", []))
    details = data.get("change_details", {})
    yield {
        "changes": len(data["changes"]),
        "entries": len(after["entries"]),
        "risk": data.get("risk", 0),
        "unmapped": missing,
        "type_only_files": missing - len(unmapped_files(data)),
        "frontier": after.get("frontier", 0),
        "parse_issues": len(after.get("parse_issues", [])),
    }
    if "structure" in data:
        from .structure import tree_lines

        scope = data["structure"]["containment"]
        yield {
            "scope": scope["scope"],
            "production_modules": len(scope["touched_modules"]),
        }
        for line in tree_lines(data["structure"]["after"], 3):
            yield {"folder": line}
    order = data.get("reading_order") or sorted(
        data["changes"], key=lambda k: (-details.get(k, {}).get("risk", 0), k)
    )
    for key in order[:5]:
        detail = details.get(key, {})
        yield {
            "read": key,
            "change": detail.get("change_kind", data["changes"].get(key)),
            "risk": detail.get("risk", 0),
            "contract": detail.get("contract_changed", False),
        }
    for kind, items in (
        ("entry", [e["name"] for e in after["entries"]]),
        ("new_cycle", data.get("new_cycles", [])),
        (
            "new_module_edge",
            [[r["source"], r["target"]] for r in data.get("new_module_edges", [])],
        ),
        (
            "violation",
            [[r["source"], r["target"]] for r in data.get("boundary_violations", [])],
        ),
        ("missing_cochange", data.get("history", {}).get("missing_cochanges", [])),
        ("test_command", data.get("test_commands", [])),
        ("doNotSay", data.get("doNotSay", [])),
    ):
        for item in items[:3]:
            yield {kind: item}
    for receipt in data.get("receipts", [])[-3:]:
        yield {
            "run": receipt["id"],
            "status": receipt["status"],
            "stale": receipt.get("stale", False),
        }
    for key, delta in sorted(data.get("call_deltas", {}).items()):
        yield {"symbol": key, "calls": delta}
    yield from _gaps(after)


def _note(data, path):
    note = data.get("file_notes", {}).get(path)
    return {"note": note} if note else {}


def _why(graph, data, target):
    if target in data.get("unmapped", []):
        yield {
            "unmapped": target,
            **_note(data, target),
            "parse_issue": target in graph.get("parse_issues", []),
        }
        return
    matches = _match(graph, target, many=True)
    routes = defaultdict(list)
    for entry in graph["entries"]:
        routes[entry["path"][0]].append(entry["name"])
    test_callers = graph.get("test_callers", {})
    incoming = defaultdict(list)
    for source, dest, line, kind, *_ in graph["edges"]:
        incoming[dest].append((source, line, kind))
    for key in matches:
        yield {
            "symbol": key,
            "change": graph["nodes"][key]["change"],
            "tests": graph.get("test_callers", {}).get(key, []),
        }
        if key in data.get("call_deltas", {}):
            yield {"symbol": key, "calls": data["call_deltas"][key]}
        for src, line, kind in incoming[key]:
            yield {"caller": src, "line": line, "kind": kind, "target": key}
        for path in _paths(
            graph, key, routes.keys() | test_callers.keys(), reverse=True
        ):
            for name in routes.get(path[0], []):
                yield {"entry": name, "path": path}
            if path[0] != key and path[0] in test_callers:
                yield {"via": path, "tests": test_callers[path[0]]}


def _step(label, row):
    state, before, after = row
    shown = after or before
    result = {label: state, "kind": shown["kind"]}
    if shown["depth"]:
        result["depth"] = shown["depth"]
    if after:
        result |= {"line": after["line"], "text": after["text"]}
    if before and state != "same":
        result |= {"was_line": before["line"], "was": before["text"]}
    return result


def _changed_steps(rows):
    """Changed steps, what encloses them and the exit under a changed check."""
    keep = set()
    for i, row in enumerate(rows):
        if row[0] == "same":
            continue
        keep.add(i)
        depth = (row[2] or row[1])["depth"]
        below = rows[i + 1][2] or rows[i + 1][1] if i + 1 < len(rows) else None
        if below and below["kind"] == "exit" and below["depth"] > depth:
            keep.add(i + 1)
        for j in range(i - 1, -1, -1):
            above = (rows[j][2] or rows[j][1])["depth"]
            if above < depth:
                keep.add(j)
                depth = above
    hidden = 0
    for i, row in enumerate(rows):
        if i not in keep:
            hidden += 1
            continue
        if hidden:
            yield {"unchanged_steps": hidden}
            hidden = 0
        yield _step("step", row)
    if hidden:
        yield {"unchanged_steps": hidden}


def _logic(data, saved, target):
    sides = data["before"], data["after"]
    nodes = {**sides[0]["nodes"], **sides[1]["nodes"]}
    entries = [e for side in sides for e in side["entries"]]
    for key in _match({"nodes": nodes, "entries": entries}, target, many=True):
        found = saved["functions"].get(key)
        head = {"symbol": key, "change": data["changes"].get(key, "context")}
        if not found:
            yield {**head, "logic": "not recorded"}
        elif found.get("unread"):
            yield {**head, "logic": "unreadable"}
        else:
            rows = found["rows"]
            head |= {"steps": len(rows), "changed": sum(r[0] != "same" for r in rows)}
            if "was" in found:
                head["compared_with"] = found["was"]
            yield head
            yield from _changed_steps(rows)
        callers = [
            (all(row[0] == "same" for row in hops[key].get("rows", ())), caller)
            for caller, hops in saved.get("hops", {}).items()
            if key in hops
        ]
        for _, caller in sorted(callers):
            hop = saved["hops"][caller][key]
            about = {"caller": caller}
            if "only" in hop:
                about["call"] = "added" if hop["only"] == "after" else "removed"
            if hop.get("unread"):
                yield {**about, "checks": "unknown"}
            elif not hop["rows"]:
                yield {**about, "checks": "none found"}
            for row in hop.get("rows", ()):
                yield {**about, **_step("check", row)}


def _history(graph, data, target):
    history = data.get("history", {})
    if not history:
        raise ValueError("No saved history. Analyze with history enabled.")
    if target in data.get("changed_files", []):
        paths = {target}
    else:
        keys = _match(graph, target, many=True)
        paths = {graph["nodes"][k]["path"] for k in keys}
        for k in keys:
            yield {"symbol": k, "commits": history.get("symbols", {}).get(k)}
    for path in sorted(paths):
        yield {
            "file": path,
            "commits": history.get("churn", {}).get(path),
            "window": history.get("commits"),
            "shallow": history.get("shallow", False),
        }
        for row in history.get("missing_cochanges", []):
            if path in (row["path"], row["peer"]):
                yield {"missing_cochange": row}


def rows(data, verb, targets, side="after", cmd=False, patches=None, logic=None):
    if verb not in VERBS or len(targets) != VERBS[verb]:
        raise ValueError(
            f"Expected {VERBS.get(verb, 'a valid verb and')} target(s) for {verb}."
        )
    if cmd and verb != "tests":
        raise ValueError("--cmd requires query tests.")
    if side not in ("before", "after"):
        raise ValueError("Choose before or after.")
    graph = data[side]
    if verb == "brief":
        yield from _brief_rows(data)
    elif verb == "matrix":
        from .matrix import rows as matrix_rows

        yield from matrix_rows(data, side)
    elif verb == "structure":
        from .structure import tree_lines

        structure = data.get("structure")
        if not structure:
            raise ValueError("Regenerate this report to inspect its structure.")
        scope = structure["containment"]
        yield {
            "scope": scope["scope"],
            "side": side,
            "production_modules": len(scope["touched_modules"]),
        }
        for line in tree_lines(structure[side], 120):
            yield {"folder": line}
        groups = structure["module_graph"][side]
        for group in sorted(groups["nodes"], key=lambda item: -item["files_changed"]):
            yield {
                "module": group["id"],
                "kind": group["kind"],
                "status": group["status"],
                "files": group["files_changed"],
                "unmapped": group["unmapped_changed"],
            }
        for e in sorted(
            groups["edges"], key=lambda item: (not item["in_slice"], not item["is_new"])
        ):
            yield e
    elif verb == "outline":
        for key, n in sorted(graph["nodes"].items()):
            yield {
                "key": key,
                "module": n["module"],
                "line": n["line"],
                "change": n["change"],
            }
    elif verb == "why":
        yield from _why(graph, data, targets[0])
    elif verb == "logic":
        yield from _logic(data, logic, targets[0])
    elif verb in ("paths", "trace"):
        (start,) = _match(graph, targets[0])
        ends = (
            set(_match(graph, targets[1])) if verb == "trace" else set(data["changes"])
        )
        for path in _paths(graph, start, ends):
            yield {"path": path}
    elif verb == "gaps":
        yield from _gaps(graph)
        for path in data.get("unmapped", []):
            yield {"unmapped": path, **_note(data, path)}
    elif verb == "tests":
        if not cmd:
            for test in graph["tests"]:
                yield {"test": test}
        if side == "after":
            for command in data.get("test_commands", []):
                yield {"command": command}
    elif verb == "history":
        yield from _history(graph, data, targets[0])
    elif verb in ("unverified", "stale"):
        provenance = data.get("provenance") or {}
        if verb == "unverified":
            for key in sorted(
                provenance.get(
                    "unverified", set(data["changes"]) | set(data.get("unmapped", []))
                )
            ):
                yield {"unverified": key}
        else:
            run = targets[0]
            stale = provenance.get("stale", {})
            if run not in stale and not any(
                r.get("id") == run for r in provenance.get("runs", [])
            ):
                raise ValueError(f"Unknown run: {run}")
            for key in stale.get(run, []):
                yield {"run": run, "edited_after": key}
    else:
        yield from _search(data, graph, verb, targets[0], patches or {})


def _fts(db, data, graph, query, patches):
    db.execute(
        "CREATE VIRTUAL TABLE docs USING fts5(kind UNINDEXED, path, symbol, body)"
    )
    db.executemany(
        "INSERT INTO docs VALUES ('symbol',?,?,?)",
        ((n["path"], k, n["label"]) for k, n in sorted(graph["nodes"].items())),
    )
    db.executemany(
        "INSERT INTO docs VALUES ('file',?,'','')",
        ((p,) for p in data.get("changed_files", [])),
    )
    for path, patch in sorted(patches.items()):
        for _, line, lines in patch.get("hunks", []):
            db.execute(
                "INSERT INTO docs VALUES ('hunk',?,?,?)",
                (path, str(line), "".join(lines)),
            )
    for kind, path, key in db.execute(
        "SELECT kind,path,symbol FROM docs WHERE docs MATCH ? ORDER BY bm25(docs),rowid",
        (query,),
    ):
        # Return source locations only, never raw hunk text.
        yield {
            "kind": kind,
            "path": path,
            **(
                {"line": int(key)} if kind == "hunk" else {"symbol": key} if key else {}
            ),
        }


def _cypher(query):
    match = re.fullmatch(
        r"\s*MATCH\s*\(a\)\s*-\[:CALLS\]->\s*\(b\)(?:\s+WHERE\s+(.+?))?\s+RETURN\s+(.+?)\s*",
        query,
        re.I | re.S,
    )
    if not match:
        raise ValueError("Use MATCH (a)-[:CALLS]->(b) [WHERE ...] RETURN a.key,b.key")
    where, columns = match.groups()
    return (
        f"SELECT {columns} FROM edges e JOIN nodes a ON a.key=e.caller "
        "JOIN nodes b ON b.key=e.callee" + (f" WHERE {where}" if where else "")
    )


def _authorize(action, table, field, *_):
    if (
        action == sqlite3.SQLITE_SELECT
        or (action == sqlite3.SQLITE_READ and table in ("nodes", "edges"))
        or (
            action == sqlite3.SQLITE_FUNCTION
            and field
            in {
                "count",
                "sum",
                "min",
                "max",
                "avg",
                "length",
                "lower",
                "upper",
                "like",
                "glob",
                "coalesce",
                "substr",
            }
        )
    ):
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _search(data, graph, verb, expression, patches):
    if len(expression) > 8192:
        raise ValueError("Query exceeds 8192 characters.")
    with closing(sqlite3.connect(":memory:")) as db:
        try:
            if verb == "fts":
                yield from _fts(db, data, graph, expression, patches)
                return
            sql = _cypher(expression) if verb == "cypher" else expression
            if not re.match(r"\s*SELECT\b", sql, re.I):
                raise ValueError("Only read-only SELECT queries are allowed.")
            db.execute(
                "CREATE TABLE nodes(key TEXT PRIMARY KEY,label,path,line,module,change,risk)"
            )
            db.executemany(
                "INSERT INTO nodes VALUES (?,?,?,?,?,?,?)",
                (
                    (
                        key,
                        n["label"],
                        n["path"],
                        n["line"],
                        n["module"],
                        n["change"],
                        data.get("change_details", {}).get(key, {}).get("risk", 0),
                    )
                    for key, n in sorted(graph["nodes"].items())
                ),
            )
            db.execute("CREATE TABLE edges(caller,callee,line,kind)")
            db.executemany(
                "INSERT INTO edges VALUES (?,?,?,?)", (e[:4] for e in graph["edges"])
            )
            db.execute("PRAGMA query_only=ON")
            db.set_authorizer(_authorize)
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 65536)
            db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 64)
            steps = iter(range(10000))
            db.set_progress_handler(lambda: next(steps, None) is None, 1000)
            cursor = db.execute(sql)
            yield {"columns": [col[0] for col in cursor.description]}
            for row in cursor:
                if any(isinstance(v, bytes) for v in row):
                    raise ValueError("Binary SQL results are unsupported.")
                yield {"values": list(row)}
        except sqlite3.Error as exc:
            raise ValueError(f"Invalid or unsupported {verb} query: {exc}") from exc


def _encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _plain(row):
    if list(row) == ["command"]:
        return row["command"]
    return "  ".join(
        f"{k}={v if isinstance(v, str) else _encode(v)}" for k, v in row.items()
    )


def format_rows(verb, records, budget, as_json=False):
    """One byte per token is a conservative bound for byte-based tokenizers."""
    if not 1 <= budget <= 1_000_000:
        raise ValueError("Budget must be between 1 and 1000000.")
    prefix = '{"verb":' + _encode(verb) + ',"rows":[' if as_json else ""
    suffix = '],"truncated":false}' if as_json else ""
    delimiter = "," if as_json else "\n"
    available = budget - len(prefix) - len(suffix)
    lines = []
    truncated = False
    for row in records:
        line = _encode(row) if as_json else _plain(row)
        cost = len(line.encode()) + bool(lines)
        if cost > available:
            truncated = True
            break
        available -= cost
        lines.append(line)
    if as_json:
        if available < 0:
            return next(
                v for v in ('{"truncated":true}', "{}", "0") if len(v) <= budget
            )
        if truncated:
            suffix = '],"truncated":true}'
    elif truncated and verb != "tests":
        if available >= 4:
            lines.append("...")
        elif not lines:
            return "." * min(3, budget)
    return prefix + delimiter.join(lines) + suffix


def brief(data, budget=1500):
    return format_rows("brief", _brief_rows(data), budget)


def execute(
    state,
    report,
    verb,
    targets=(),
    *,
    repo=None,
    budget=1500,
    as_json=False,
    side="after",
    cmd=False,
):
    data, path = read_report(state, report)
    if verb in ("unverified", "stale", "brief") and repo is not None:
        from .check import receipts

        data["receipts"] = receipts(repo, state, data)
    if verb in ("unverified", "stale"):
        from .provenance.evidence import build

        data["provenance"] = build(data)
    patches = _patches(path, data) if verb == "fts" else None
    logic = _saved_logic(path, data) if verb == "logic" else None
    return format_rows(
        verb, rows(data, verb, targets, side, cmd, patches, logic), budget, as_json
    )


def run(args, repo, state):
    if args.mode == "mcp":
        from .mcp_server import serve

        serve(state, args.report, repo)
    elif args.mode == "install-agent":
        from .agents import install

        for line in install(
            Path.home(), args.agent, uninstall=args.uninstall, dry_run=args.dry_run
        ):
            print(line)
    else:
        verb, targets = args.verb, args.targets
        for kind in ("fts", "sql", "cypher"):
            expression = getattr(args, kind)
            if expression is not None:
                if verb is not None:
                    raise ValueError("Use a query verb or a search filter separately.")
                verb, targets = kind, [expression]
        if verb is None:
            raise ValueError("Specify a query verb or search filter.")
        result = execute(
            state,
            args.report,
            verb,
            targets,
            repo=repo,
            budget=args.budget,
            as_json=args.json,
            side=args.side,
            cmd=args.cmd,
        )
        print(result, end="\n" if len(result.encode()) < args.budget else "")
    return 0
