"""Plan narrowly scoped verification from a report, then run only on explicit request."""

import ast
from functools import lru_cache
import hashlib
import hmac
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import shlex
import subprocess
import sys
import time
from tempfile import TemporaryDirectory

from . import cache, doctor, history
from .model import Unit
from .source import git, rev, supported
from .syntax import declares_js_tests


def register(commands):
    for mode, help_text in (
        ("check", "Run candidate tests in a trusted checkout and sign local receipts"),
        ("doctor", "Check local tools and optional GitHub access"),
        ("history", "Trace a report symbol's committed line history"),
        ("blame", "Find the commits responsible for a report symbol's lines"),
    ):
        parser = commands.add_parser(mode, help=help_text)
        parser.add_argument("--repo", type=Path, default=Path.cwd())
        parser.add_argument("--json", action="store_true")
        if mode != "doctor":
            parser.add_argument(
                "--report",
                type=Path,
                help="Report directory or impact.json (default latest)",
            )
        if mode in ("history", "blame"):
            parser.add_argument("symbol", help="Name or path#label from the report")
            if mode == "history":
                parser.add_argument("--limit", type=int, default=20)
        if mode == "check":
            parser.add_argument(
                "--dry-run",
                action="store_true",
                help="List commands without running project code",
            )
            parser.add_argument(
                "--lint",
                action="store_true",
                help="Also run Ruff on changed Python files",
            )
            parser.add_argument(
                "--timeout", type=int, default=300, help="Seconds per command"
            )


def _safe(path):
    p = PurePosixPath(path)
    if not path or p.is_absolute() or ".." in p.parts or any(ord(c) < 32 for c in path):
        raise ValueError("Invalid report path")
    return p


def _local(repo, path):
    file = repo / _safe(path)
    if file.resolve() != file or not file.is_file():
        return None
    return file.read_bytes()


def _js_command(p, read):
    for parent in p.parents:
        manifest = read(str(parent / "package.json"))
        if not manifest:
            continue
        try:
            package = json.loads(manifest)
            deps = set(package.get("dependencies", {})) | set(
                package.get("devDependencies", {})
            )
        except (ValueError, TypeError, AttributeError):
            return []
        if "vitest" in deps:
            return [["npx", "--no-install", "vitest", "run", "./" + str(p)]]
        if "jest" in deps:
            return [["npx", "--no-install", "jest", "--runTestsByPath", "./" + str(p)]]
    return []


def _python_runner(raw):
    """Inspect declarations without importing the test module or its dependencies."""
    try:
        body = ast.parse(raw).body
    except (SyntaxError, ValueError, RecursionError):
        return None

    def has_tests(statements, prefix):
        return any(
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name.startswith(prefix)
            for node in statements
        )

    if has_tests(body, "test_"):
        return "pytest"
    classes = [
        node
        for node in body
        if isinstance(node, ast.ClassDef) and has_tests(node.body, "test")
    ]
    if not classes:
        return None
    bases = set()
    for stmt in body:
        if isinstance(stmt, ast.Import):
            for alias in stmt.names:
                if alias.name.split(".")[0] == "pytest":
                    return "pytest"
                if alias.name == "unittest":
                    bases.add((alias.asname or alias.name) + ".TestCase")
                    bases.add((alias.asname or alias.name) + ".IsolatedAsyncioTestCase")
        elif isinstance(stmt, ast.ImportFrom) and stmt.module and not stmt.level:
            if stmt.module.split(".")[0] == "pytest":
                return "pytest"
            if stmt.module == "unittest":
                for alias in stmt.names:
                    if alias.name in ("TestCase", "IsolatedAsyncioTestCase"):
                        bases.add(alias.asname or alias.name)
        elif isinstance(stmt, ast.ClassDef):
            for base in stmt.bases:
                if isinstance(base, ast.Name):
                    name = base.id
                elif isinstance(base, ast.Attribute) and isinstance(
                    base.value, ast.Name
                ):
                    name = base.value.id + "." + base.attr
                else:
                    continue
                if name in bases:
                    bases.add(stmt.name)
                    break
    if all(c.name in bases for c in classes):
        return "unittest"
    return (
        "pytest" if any(c.name.startswith("Test") or c.bases for c in classes) else None
    )


def _test_commands(path, read):
    p = _safe(path)
    raw = read(path)
    if raw is None:
        return []
    if p.suffix == ".py":
        runner = _python_runner(raw)
        if runner is None:
            return []
        if runner == "unittest" and not re.search(r"[*?\[]", p.name):
            return [
                [
                    "python",
                    "-m",
                    "unittest",
                    "discover",
                    "-s",
                    "./" + str(p.parent),
                    "-p",
                    p.name,
                ]
            ]
        return [["python", "-m", "pytest", "--", "./" + path]]
    if p.suffix == ".kt" and read("gradlew") is not None:
        package = re.search(rb"(?m)^\s*package\s+([\w.]+)", raw)
        prefix = package[1].decode() + "." if package else ""
        classes = re.findall(
            rb"(?m)^\s*(?:internal\s+)?class\s+(\w+(?:Tests?|Spec))\b", raw
        )
        # A test source root can also contain fixture factories and fake implementations.
        # A filename alone is insufficient evidence for a Gradle class filter.
        if not classes and re.search(
            rb"@(?:[\w.]+\.)?(?:Test|ParameterizedTest)\b", raw
        ):
            declarations = re.findall(rb"(?m)^\s*(?:internal\s+)?class\s+(\w+)", raw)
            if len(declarations) == 1:
                classes = declarations
        return [
            ["./gradlew", "test", "--tests", prefix + name.decode()] for name in classes
        ]
    if p.suffix in {".js", ".ts", ".jsx", ".tsx", ".mjs", ".cjs", ".mts", ".cts"}:
        named = re.search(r"[._](?:test|spec)$", p.stem, re.IGNORECASE)
        return _js_command(p, read) if named or declares_js_tests(path, raw) else []
    return []


def _plan(repo, data, lint=False):
    """Never execute a command string supplied by a saved report."""
    head = data.get("head", "working tree")
    if head != "working tree" and not re.fullmatch("[0-9a-f]{40,64}", head):
        raise ValueError("Expected a full commit ID in the report")

    @lru_cache(None)
    def read(path):
        _safe(path)
        if head == "working tree":
            return _local(repo, path)
        try:
            return git(repo, "cat-file", "blob", f"{head}:{path}")
        except subprocess.CalledProcessError:
            return None

    targets = {k.rsplit("#", 1)[0] for k in data["after"]["tests"]}
    python = []
    for path in data["changed_files"]:
        if not supported(path):
            continue
        if Unit(path, b"").test and read(path) is not None:
            targets.add(path)
        if lint and path.endswith(".py") and read(path) is not None:
            python.append(path)
    plan, missing = [], []
    for path in sorted(targets):
        argv = _test_commands(path, read)
        if not argv:
            missing.append(path)
        plan.extend((cmd, path) for cmd in argv)
    if python:
        plan.append((["ruff", "check", "--", *sorted(python)], None))
    return plan, missing, targets


def commands(repo, data):
    return [shlex.join(cmd) for cmd, _ in _plan(repo, data)[0]]


def _blobs(repo, paths):
    algorithm = git(repo, "rev-parse", "--show-object-format").decode().strip()
    result = {}
    for path in sorted(paths):
        raw = _local(repo, path)
        result[path] = (
            None
            if raw is None
            else hashlib.new(algorithm, f"blob {len(raw)}\0".encode() + raw).hexdigest()
        )
    return result


def _signature(key, record):
    payload = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
    return hmac.digest(key, payload, "sha256").hex()


def _read(state):
    path = state / "receipts.json"
    if not path.exists():
        return []
    try:
        rows = json.loads(path.read_bytes())
        key = (state / "receipt.key").read_bytes()
    except (OSError, ValueError):
        return []
    valid = []
    if not isinstance(rows, list) or len(key) != 32:
        return []
    for row in rows:
        if not isinstance(row, dict):
            continue
        sig = row.pop("signature", None)
        if isinstance(sig, str) and hmac.compare_digest(
            sig.encode(), _signature(key, row).encode()
        ):
            valid.append(dict(row, signature=sig))
    return valid


def receipts(repo, state, data):
    """Only locally authenticated runs relevant to this comparison are evidence."""
    rows = [
        r
        for r in _read(state)
        if set(r["changed_files"]).intersection(data["changed_files"])
    ]
    if not rows:
        return []
    current = _blobs(repo, {p for r in rows for p in r["blobs"]})
    drift = _checkout_changed(repo, data, data.get("tip", data["head"]))
    for row in rows:
        row["stale"] = (
            drift
            or row["base"] != data["base"]
            or row["tip"] != data.get("tip", data["head"])
            or sorted(row["changed_files"]) != sorted(data["changed_files"])
            or any(current[p] != oid for p, oid in row["blobs"].items())
            or any(
                row["blobs"].get(p) != oid for p, oid in data.get("blobs", {}).items()
            )
        )
    return rows


def _save(state, rows):
    state.mkdir(parents=True, mode=0o700, exist_ok=True)
    keyfile = state / "receipt.key"
    try:
        with os.fdopen(
            os.open(keyfile, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"
        ) as f:
            f.write(secrets.token_bytes(32))
    except FileExistsError:
        pass
    key = keyfile.read_bytes()
    if len(key) != 32:
        raise ValueError("Invalid local receipt key")
    previous = _read(state)
    for row in rows:
        row["signature"] = _signature(key, row)
    cache.replace(
        state / "receipts.json",
        json.dumps((previous + rows)[-200:], sort_keys=True).encode(),
    )


def _execute(command, repo, args):
    # Resolve Python against the active impact environment, never a report value.
    argsv = [sys.executable, *command[1:]] if command[0] == "python" else command
    try:
        # A timestamp-based pyc can mask same-second edits of equal length.
        # Keep bytecode generated by a run out of the analyzed working tree.
        with TemporaryDirectory() as bytecode:
            env = (
                dict(os.environ, PYTHONPYCACHEPREFIX=bytecode)
                if command[0] == "python"
                else None
            )
            result = subprocess.run(
                argsv, cwd=repo, timeout=args.timeout, capture_output=True, env=env
            )
    except (OSError, subprocess.TimeoutExpired):
        return "inconclusive", None
    if not args.json:
        for output in (result.stdout, result.stderr):
            if output:
                print(output.decode(errors="replace"), file=sys.stderr, end="")
    if (
        command[2:3] == ["pytest"]
        and (
            result.returncode in (2, 3, 4, 5)
            or b"No module named pytest" in result.stderr
        )
        or command[2:3] == ["unittest"]
        and b"Ran 0 tests" in result.stderr
        or command[0] == "npx"
        and b"npm error" in result.stderr.lower()
        or result.returncode < 0
    ):
        return "inconclusive", result.returncode
    return "failed" if result.returncode else "passed", result.returncode


def _coverage(data, target):
    """A test receipt supports only changed files on that test's resolved paths."""
    if target is None:
        return []
    after = data["after"]
    pending = [
        key
        for key, callers in after.get("test_callers", {}).items()
        if any(c.rsplit("#", 1)[0] == target for c in callers)
    ]
    edges = {}
    for source, dest, *_ in after.get("edges", []):
        edges.setdefault(source, []).append(dest)
    seen = set()
    while pending:
        key = pending.pop()
        if key not in seen:
            seen.add(key)
            pending.extend(edges.get(key, []))
    paths = {key.rsplit("#", 1)[0] for key in seen} | {target}
    return sorted(paths.intersection(data["changed_files"]))


def _checkout_changed(repo, data, tip):
    """Reject extra changed sources that could invalidate the selected tests."""
    if rev(repo, "HEAD") != tip:
        return True
    ref = data["base"] if data["head"] == "working tree" else tip
    if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", ref):
        return True
    delta = git(
        repo, "diff", "--no-ext-diff", "--no-renames", "--name-only", "-z", ref, "--"
    )
    untracked = git(repo, "ls-files", "--others", "--exclude-standard", "-z")
    known = set(data["changed_files"])
    for raw in (delta + untracked).split(b"\0"):
        path = raw.decode(errors="replace")
        if (
            path
            and path not in known
            and (
                supported(path)
                or PurePosixPath(path).name
                in {"package.json", "gradlew", "pyproject.toml", ".impact.toml"}
            )
        ):
            return True
    return False


def _drift(repo, data, tip, targets, snapshot):
    expected = data.get("blobs", {})
    if _checkout_changed(repo, data, tip) or any(
        snapshot.get(p) != oid for p, oid in expected.items()
    ):
        return True
    for p in targets - set(expected):
        try:
            oid = (
                git(repo, "rev-parse", "--verify", "--end-of-options", f"{tip}:{p}")
                .decode()
                .strip()
            )
        except subprocess.CalledProcessError:
            oid = None
        if oid != snapshot[p]:
            return True
    return False


def _check(args, repo, state, data):
    if args.timeout <= 0:
        raise ValueError("--timeout must be positive")
    plan, missing, targets = _plan(repo, data, args.lint)
    reasons = ["Unrunnable test: " + p for p in missing]
    if not any(target for _, target in plan):
        reasons.append("No runnable test targets")
    for name in ("before", "after"):
        side = data[name]
        if side.get("frontier") or set(data["changed_files"]).intersection(
            side.get("parse_issues", [])
        ):
            reasons.append(f"Incomplete {name} graph")
    tip = data.get("tip", data["head"])
    paths = targets.union(data["changed_files"])
    snapshot = _blobs(repo, paths)
    drift = _drift(repo, data, tip, targets, snapshot)
    if drift:
        reasons.append("Checkout differs from report. Re-analyze before checking.")
    rows = []
    if not args.dry_run and not drift:
        for cmd, target in plan:
            status, code = _execute(cmd, repo, args)
            changed = snapshot != _blobs(repo, paths) or _checkout_changed(
                repo, data, tip
            )
            if changed:
                reasons.append("Inputs changed during verification")
                status = "inconclusive"
            rows.append(
                dict(
                    id=secrets.token_hex(8),
                    command=shlex.join(cmd),
                    status=status,
                    exit_code=code,
                    timestamp=int(time.time()),
                    blobs=snapshot,
                    covers=_coverage(data, target),
                    changed_files=data["changed_files"],
                    tip=tip,
                    base=data["base"],
                )
            )
            if changed:
                break
        if rows:
            _save(state, rows)
    code = (
        1
        if any(r["status"] == "failed" for r in rows)
        else (2 if reasons or any(r["status"] == "inconclusive" for r in rows) else 0)
    )
    if args.json:
        print(
            json.dumps(
                dict(
                    commands=[shlex.join(c) for c, _ in plan],
                    receipts=rows,
                    reasons=reasons,
                    exit_code=code,
                ),
                sort_keys=True,
            )
        )
    else:
        for c, _ in plan:
            print(shlex.join(c))
        for r in rows:
            print(r["id"], r["status"], r["command"])
        for reason in reasons:
            print(reason, file=sys.stderr)
    return code


def run(args, repo, state):
    if args.mode == "doctor":
        return doctor.run(args, repo)
    from .query import read_report

    data, _ = read_report(state, args.report)
    if not isinstance(data.get("changed_files"), list) or not all(
        isinstance(data.get(field), str) for field in ("base", "head")
    ):
        raise ValueError(
            "Expected comparison revisions and changed files in impact.json"
        )
    if args.mode == "check":
        return _check(args, repo, state, data)
    limit = getattr(args, "limit", 20)
    if limit < 1:
        raise ValueError("--limit must be positive")
    result = history.entity(repo, data, args.symbol, args.mode, limit)
    if args.json:
        print(json.dumps(result, sort_keys=True))
    else:
        print(result["symbol"], result["revision"][:12])
        for row in result["results"]:
            print(
                row["sha"][:12],
                row.get("line", ""),
                row.get("author", row.get("date")),
                row["subject"],
            )
    return 0
