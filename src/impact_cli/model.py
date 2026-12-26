from collections import Counter
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from .source import LANG


@dataclass(slots=True)
class Symbol:
    path: str
    owner: str
    name: str
    line: int
    last: int
    digest: str
    signature: str = ""
    calls: list = field(default_factory=list)
    definition: tuple = ()
    call_spans: list = field(default_factory=list)
    uses: list = field(default_factory=list)
    types: dict = field(default_factory=dict)
    receiver: str = ""
    returns: str = ""
    untyped: list = field(default_factory=list)
    routes: list = field(default_factory=list)
    publishes: list = field(default_factory=list)
    listener: str = ""
    body_digest: str = ""
    sig_digest: str = ""
    tokens: int = 0

    def fingerprint(self, signature, body, tokens):
        self.sig_digest = hashlib.sha256(signature).hexdigest()
        self.body_digest = hashlib.sha256(body).hexdigest()
        self.digest = hashlib.sha256(signature + b"\0" + body).hexdigest()
        self.tokens = tokens

    @property
    def label(self):
        return ".".join(filter(None, [self.owner, self.name]))

    @property
    def key(self):
        return self.path + "#" + self.label + self.signature


class Unit:
    def __init__(self, path, data):
        self.path = path
        self.lang = LANG[PurePosixPath(path).suffix]
        self.package = ""
        self.imports = {}
        self.exports = {}
        self.stars = []
        self.outline = {}
        self.declarations = []
        self.type_uses = []
        self.types = {}
        self.functions = []
        self.bad = False
        self.default = ""
        self.queues = {}
        self.digest = hashlib.sha256(data).hexdigest()
        self.test = bool(
            re.search(
                r"(?i)(?:^|/)(?:tests?|__tests__|integrationTest|testFixtures)/|(?:^|/)test_[^/]+\.py$|(?:[._](?:test|spec)|Tests?)\.[^.]+$",
                path,
            )
        )

    def add(self, owner, name, start, end, content, signature=""):
        s = Symbol(
            self.path,
            owner,
            name,
            start,
            end,
            hashlib.sha256(content).hexdigest(),
            signature,
        )
        self.functions.append(s)
        return s

    def finish(self):
        counts = Counter(s.label for s in self.functions)
        by_key = {}
        for s in self.functions:
            if counts[s.label] == 1:
                s.signature = ""
            n = by_key.get(s.key, 0)
            by_key[s.key] = n + 1
            if n:
                s.signature += "~" + str(n + 1)


def route(verb, prefix, path):
    return (
        verb.upper()
        + " /"
        + "/".join(x.strip("/") for x in [prefix, path] if x.strip("/"))
    )
