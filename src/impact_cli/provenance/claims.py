"""Conservative checks over prose and local evidence, independent of the writer."""

import re


def _existing(data):
    for key, kind in sorted(data["changes"].items()):
        if (
            kind != "added"
            or key in data["before"]["nodes"]
            or data.get("change_details", {}).get(key, {}).get("moved_from")
        ):
            node = data["after"]["nodes"].get(key) or data["before"]["nodes"].get(key)
            if node:
                yield node["label"]


def _conditional(data):
    return any(
        h.get("conditional") for rows in data.get("hunks", {}).values() for h in rows
    )


def _version_only(data):
    files = data.get("changed_files", [])
    return (
        files
        and not data["changes"]
        and all(
            p.rsplit("/", 1)[-1].lower() in ("version", "version.txt", ".version")
            for p in files
        )
    )


def do_not_say(data):
    rules = [
        "Do not claim all tests pass. Targeted checks do not establish full-suite coverage."
    ]
    if data["after"]["entries"] or data["after"].get("edges"):
        rules.append(
            "Do not claim no callers are affected. The graph has reachable callers or entries."
        )
    if _conditional(data):
        rules.append(
            "Avoid always, never and only. Changed code contains a conditional."
        )
    if not _version_only(data):
        rules.append("Do not describe the diff as a version bump only.")
    rules.extend(
        f"Do not describe existing symbol {label} as new."
        for label in sorted(set(_existing(data)))
    )
    rules.extend(
        f"Do not cite stale run {run} as current."
        for run in sorted(data.get("provenance", {}).get("stale", {}))
    )
    return rules


def check(text, data):
    """Return fixed messages, never echoing arbitrary draft text in errors."""
    issues = []
    # Instructions and unchecked template tasks make no factual assertion.
    visible = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    visible = re.sub(r"(?m)^\s*[-*] \[ \][^\n]*$", "", visible)
    prose = re.sub(r"[*_`~]", "", visible)

    def has(pattern):
        return re.search(pattern, prose, re.I) is not None

    if has(
        r"\b(?:all (?:the )?(?:tests?|checks?|suites?) (?:have |are )?(?:pass(?:ed|ing)?|green)|(?:entire|full) (?:test )?suite (?:is )?(?:pass\w*|green)|(?:passed|ran) all (?:the )?tests)\b"
    ):
        issues.append("Full-suite success is unsupported.")
    elif has(r"\b(?:tests?|checks?) (?:are |have )?(?:pass(?:ed|ing)?|green)\b"):
        runs = [
            r
            for r in data.get("provenance", {}).get("runs", [])
            if r.get("source") == "receipt"
        ]
        if not runs or any(r["status"] != "passed" or r.get("stale") for r in runs):
            issues.append("Test success requires current passing receipts.")
    if (data["after"]["entries"] or data["after"].get("edges")) and has(
        r"\b(?:no (?:affected |impacted )?(?:callers?|entry[ -]?points?|routes?|endpoints?)|(?:does not|doesn't|won't) (?:impact|affect) (?:any )?(?:callers?|entry[ -]?points?))\b"
    ):
        issues.append("Reachable callers or entries contradict the claim.")
    if _conditional(data) and has(r"\b(?:always|never|only)\b"):
        issues.append("Absolute behavior is unsupported for a conditional change.")
    if not _version_only(data) and has(
        r"\b(?:(?:only|just|merely) (?:a |the )?(?:version bump|bumps? (?:the )?version)|version[- ]bump[- ]only|version[- ]only|nothing but a version bump)\b"
    ):
        issues.append("Version-only scope is unsupported.")
    for label in _existing(data):
        label = label.replace("_", "")
        name = "(?:" + "|".join(map(re.escape, {label, label.rsplit(".", 1)[-1]})) + ")"
        if has(
            rf"\b(?:new|introduc(?:es?|ing)|adds?)\s+(?:(?:a|the)\s+)?(?:(?:new|function|method|class|symbol)\s+)*{name}\b|\b{name} (?:is|was) (?:a )?new\b"
        ):
            issues.append("An existing symbol was described as new.")
            break
    for run in data.get("provenance", {}).get("stale", {}):
        if has(rf"\b{re.escape(run)}\b[^.\n]*\b(?:verified|current|passes|passed)\b"):
            issues.append("A stale run cannot verify the current edits.")
    return issues
