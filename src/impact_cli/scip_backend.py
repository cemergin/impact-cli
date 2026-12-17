"""Read only the document, occurrence and range fields of scip.proto."""

from collections import defaultdict, Counter
from functools import cache
import re


@cache
def index_type():
    try:
        from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
    except ImportError as exc:
        raise ValueError("Install impact-cli[scip] to read an index.scip") from exc
    file = descriptor_pb2.FileDescriptorProto(name="impact_scip.proto", syntax="proto3")

    def define(name, fields):
        message = file.message_type.add(name=name)
        for number, key, kind, repeated in fields:
            f = message.field.add(number=number, name=key, label=3 if repeated else 1)
            if isinstance(kind, str):
                f.type = f.TYPE_MESSAGE
                f.type_name = "." + kind
            else:
                f.type = kind

    define("Single", [(1, "line", 5, False)])
    define("Multi", [(1, "start_line", 5, False)])
    define(
        "Occurrence",
        [
            (1, "range", 5, True),
            (2, "symbol", 9, False),
            (3, "symbol_roles", 5, False),
            (8, "single_line_range", "Single", False),
            (9, "multi_line_range", "Multi", False),
        ],
    )
    define(
        "Document",
        [(1, "relative_path", 9, False), (2, "occurrences", "Occurrence", True)],
    )
    define("Index", [(2, "documents", "Document", True)])
    pool = descriptor_pool.DescriptorPool()
    pool.Add(file)
    return message_factory.GetMessageClass(pool.FindMessageTypeByName("Index"))


def occurrences(raw):
    index = index_type()()
    from google.protobuf.message import DecodeError

    try:
        index.ParseFromString(raw)
    except DecodeError as exc:
        raise ValueError("Invalid SCIP protobuf") from exc
    if not index.documents:
        raise ValueError("SCIP index contains no documents")
    for doc in index.documents:
        for item in doc.occurrences:
            if item.HasField("single_line_range"):
                line = item.single_line_range.line
            elif item.HasField("multi_line_range"):
                line = item.multi_line_range.start_line
            elif len(item.range) in (3, 4):
                line = item.range[0]
            else:
                continue
            if item.symbol and line >= 0:
                symbol = (
                    doc.relative_path if item.symbol.startswith("local ") else "",
                    item.symbol,
                )
                yield doc.relative_path, line + 1, symbol, item.symbol_roles


def enrich(index, raw):
    # SCIP describes references of many kinds. Require an existing AST call
    # on the same line, an unambiguous definition and a unique matching name.
    definitions = defaultdict(set)
    refs = defaultdict(list)
    for path, line, symbol, roles in occurrences(raw):
        if path not in index.units:
            continue
        if roles & 1:
            definitions[path, line].add(symbol)
        elif not roles & (2 | 4 | 64):
            refs[path, line].append(symbol)
    if not definitions:
        raise ValueError("SCIP has no definitions matching the proposed checkout")
    targets = defaultdict(set)
    for key, fn in index.symbols.items():
        for line in range(fn.line, min(fn.last, fn.line + 18) + 1):
            for symbol in definitions.get((fn.path, line), ()):
                if re.search(
                    r"(?<![\w$])" + re.escape(fn.name) + r"(?:\([^)]*\))?[.]?$",
                    symbol[1],
                ):
                    targets[symbol].add(key)
    for key, fn in index.symbols.items():
        if not index.unknown[key]:
            continue
        names = Counter((line, t.rsplit(".", 1)[-1]) for t, line in fn.calls if t)
        for target, line in fn.calls:
            if not target:
                continue
            name = target.rsplit(".", 1)[-1]
            if names[line, name] != 1:
                continue
            options, _ = index.resolve(index.units[fn.path], fn, target)
            if len(options) == 1:
                continue
            ids = [
                k
                for s in refs.get((fn.path, line), ())
                for k in targets.get(s, ())
                if index.symbols[k].name == name
            ]
            if len(ids) != 1 or (options and ids[0] not in options):
                continue
            dest = ids[0]
            index.adj[key].append((dest, line, "scip"))
            index.back[dest].append((key, line, "scip"))
            index.unknown[key] -= 1
            index.compiler_calls.add((key, target, line))
