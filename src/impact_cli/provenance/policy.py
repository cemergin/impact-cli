"""Read bounded, local repository guidance as untrusted policy data."""

import re
from .redact import redact

FILES = (
    "CONTRIBUTING.md",
    "AGENTS.md",
    "CODE_OF_CONDUCT.md",
    ".github/PULL_REQUEST_TEMPLATE.md",
    ".github/pull_request_template.md",
    "PULL_REQUEST_TEMPLATE.md",
)
AI = r"\b(?:AI|artificial intelligence|LLMs?|generative tools?|coding agents?)\b"
NEGATIVE = r"\b(?:no|forbid\w*|ban(?:ned)?|avoid|prohibit\w*|disallow\w*|do not|don't|must not|not (?:permitted|allowed)|never)\b"
MEDIA = r"\b(?:images?|media|screenshots?|gifs?|visuals?|comics?|graphics?|diagrams?|pictures?)\b"


def read(repo):
    policy = dict(
        disclose=False, media=True, ai=True, headings=[], template="", sources=[]
    )
    for name in FILES:
        path = repo / name
        if (
            not path.is_file()
            or path.is_symlink()
            or not path.resolve().is_relative_to(repo)
        ):
            continue
        if path.stat().st_size > 512 * 1024:
            raise ValueError("Repository policy file exceeds 512 KiB.")
        text = path.read_text(encoding="utf8", errors="replace")
        policy["sources"].append(name)
        if "template" in name.lower() and not policy["template"]:
            policy["template"] = redact(text.strip())[:8000]
            policy["headings"] = [
                redact(s.strip()) for s in re.findall(r"(?m)^#{1,6}[ \t]+(.+)$", text)
            ][:30]
        for line in re.split(r"\n|(?<=[.!?])\s+", text):
            has_ai = re.search(AI, line, re.I)
            negative = re.search(NEGATIVE, line, re.I)
            if negative and re.search(MEDIA, line, re.I):
                policy["media"] = False
            if has_ai and re.search(
                r"disclos|acknowledg|attribut|declare|mention|credit|state (?:if|whether)",
                line,
                re.I,
            ):
                if not re.search(
                    r"(?i)no disclosure|not required|do not disclose", line
                ):
                    policy["disclose"] = True
            elif has_ai and negative and not re.search(MEDIA, line, re.I):
                policy["ai"] = False
    return policy


def violations(text, rules):
    findings = []
    if not rules["media"] and re.search(
        r"(?i)!\[|<\s*(?:img|picture|video|svg|iframe)\b|```mermaid", text
    ):
        findings.append("Repository policy prohibits embedded media.")
    if rules["disclose"] and not re.search(
        r"(?i)\b(?:AI|LLM|artificial intelligence)\b[^\n]{0,120}\b(?:assist\w*|draft\w*|used|generat\w*|writ\w*)\b|\b(?:used|with|by) (?:an? )?AI\b",
        text,
    ):
        findings.append("Repository policy requires AI disclosure.")
    headings = {
        s.strip().casefold() for s in re.findall(r"(?m)^#{1,6}[ \t]+(.+)$", text)
    }
    if any(s.casefold() not in headings for s in rules["headings"]):
        findings.append("Missing pull request template headings.")
    return findings
