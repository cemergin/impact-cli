"""Repository-local parsed facts. A cached parse never stores executable objects."""

import hashlib
import json
import sqlite3
from pathlib import Path
import sys
from importlib.metadata import version
from .model import Unit, Symbol


def parser_id():
    root = Path(__file__).parent
    digest = hashlib.sha256(str(sys.version_info[:2]).encode())
    for path in (
        "model.py",
        "syntax.py",
        "type_graph.py",
        "python_lang.py",
        "outline.py",
        "store.py",
    ):
        digest.update((root / path).read_bytes())
    for package in (
        "tree-sitter",
        "tree-sitter-javascript",
        "tree-sitter-typescript",
        "tree-sitter-kotlin",
    ):
        digest.update(version(package).encode())
    return "2:" + digest.hexdigest()


def encode(unit):
    return json.dumps(
        {
            **vars(unit),
            "types": [[a, b, v] for (a, b), v in unit.types.items()],
            "functions": [
                [getattr(s, k) for k in Symbol.__slots__] for s in unit.functions
            ],
        },
        separators=(",", ":"),
    )


def decode(raw):
    data = json.loads(raw)
    unit = Unit(data["path"], b"")
    unit.__dict__.update(data)
    unit.types = {(a, b): v for a, b, v in data["types"]}
    unit.functions = [Symbol(*row) for row in data["functions"]]
    return unit


class Facts:
    def __init__(self, state, refresh=False):
        self.version = parser_id()
        self.refresh = refresh
        self.db = sqlite3.connect(state / "graph.sqlite3", timeout=15)
        self.db.execute("PRAGMA trusted_schema=OFF")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS units (parser TEXT, path TEXT, oid TEXT, facts TEXT, PRIMARY KEY(parser,path,oid))"
        )
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS links (revision TEXT PRIMARY KEY, edges TEXT)"
        )
        self.hits = self.misses = 0
        self.pending = []

    def get(self, path, oid, tag=""):
        if not self.refresh:
            row = self.db.execute(
                "SELECT facts FROM units WHERE parser=? AND path=? AND oid=?",
                (self.version + tag, path, oid),
            ).fetchone()
            if row:
                try:
                    unit = decode(row[0])
                except (ValueError, KeyError, TypeError, IndexError):
                    pass
                else:
                    self.hits += 1
                    return unit
        self.misses += 1
        return None

    def put(self, path, oid, unit, tag=""):
        self.pending.append((self.version + tag, path, oid, encode(unit)))
        if len(self.pending) >= 250:
            self.flush()

    def flush(self):
        with self.db:
            self.db.executemany(
                "INSERT OR REPLACE INTO units VALUES(?,?,?,?)", self.pending
            )
        self.pending.clear()

    def save_edges(self, revision, edges):
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO links VALUES(?,?)",
                (revision, json.dumps(edges, separators=(",", ":"))),
            )

    def close(self):
        self.flush()
        self.db.close()
