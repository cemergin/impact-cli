"""Local, conservative redaction. Findings never contain the matched value."""

from functools import lru_cache
import os
import re

MASK = "[redacted]"
SENSITIVE = re.compile(
    r"pass(?:word|wd)?|secret|token|credential|private|api[_-]?key|access[_-]?key|"
    r"authorization|cookie|database_url|connection_string|auth[_-]?key",
    re.I,
)
PATTERNS = {
    "private key": r"(?s)-----BEGIN [\w ]*PRIVATE KEY-----.*?(?:-----END [\w ]*PRIVATE KEY-----|\Z)",
    "home": r"(?i)(?:(?:[a-z]:)?[/\\]+(?:users|home)[/\\]+|~/|/root/)[^\s\"'<>]*",
    "url credentials": r"(?i)\b[a-z][\w+.-]*://[^\s/]+:[^\s/]+@",
    "email": r"(?i)[\w.+-]+@[\w.-]+\.[a-z]{2,}",
    "username": r"(?i)(?<![\w@])@[\w.-]+|\b(?:user(?:name)?|login)[\x22\x27]?\s*[:=]\s*[\x22\x27]?[\w.-]+",
    "authorization": r"(?i)\b(?:bearer|basic)\s+[^\s\"'<>]+",
    "token": r"(?i)\b(?:gh[pousr]_|github_pat_|sk-(?:proj-)?|xox[baprs]-|glpat-|AKIA|ASIA|AIza|npm_)[a-z\d_./+-]{6,}|\beyJ[\w-]+\.[\w-]+\.[\w-]+",
    "assignment": r"""(?ix)(?<!\w)(?:--)?[\w.-]*(?:pass(?:word|wd)|secret|token|credential|private[_-]?key|api[_-]?key|access[_-]?key|authorization|cookie|database_url|connection_string)[\w.-]*["']?\s*(?:[:=]\s*|\s+)(?:"(?:\\.|[^"\\])*"|'[^']*'|[^\s,;]+)""",
}
RULES = {name: re.compile(pattern) for name, pattern in PATTERNS.items()}


def _filter(text, env):
    hits = set()
    for name, rule in RULES.items():
        text, n = rule.subn(MASK, text)
        if n:
            hits.add(name)
    for name, value in env.items():
        if not value or value == MASK:
            continue
        if name in {"USER", "USERNAME", "LOGNAME"}:
            # Avoid changing substrings of public symbols.
            text, n = re.subn(r"(?<!\w)" + re.escape(value) + r"(?!\w)", MASK, text)
            if n:
                hits.add("username")
        elif SENSITIVE.search(name) and len(value) >= 4 and value in text:
            text = text.replace(value, MASK)
            hits.add("environment")
    return text, sorted(hits)


def redact(text, env=None):
    return _filter(text, os.environ if env is None else env)[0]


def scan(text, env=None):
    return _filter(text, os.environ if env is None else env)[1]


def sanitize(value):
    """Clean structured inputs before serializing, including paths used as keys."""
    # Scope caching to one call. Never retain session strings across imports.
    env = {
        k: v
        for k, v in os.environ.items()
        if k in {"USER", "USERNAME", "LOGNAME"} or SENSITIVE.search(k)
    }

    @lru_cache(maxsize=4096)
    def clean(text):
        return redact(text, env)

    def visit(item):
        if isinstance(item, dict):
            return {clean(str(k)): visit(v) for k, v in item.items()}
        if isinstance(item, (list, tuple)):
            return [visit(v) for v in item]
        return clean(item) if isinstance(item, str) else item

    return visit(value)
