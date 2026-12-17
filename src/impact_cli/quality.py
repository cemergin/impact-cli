"""Validate revision-bound quality evidence and render only known fields."""

import json
import math
import re
from collections import Counter


def for_comparison(state, base, head, path=None):
    if path is None:
        if not head:
            return None
        path = state / "quality" / f"{base}-{head}.json"
        if not path.is_file():
            return None
    return load(path.read_bytes(), base, head)


def load(raw, base, head):
    data = json.loads(raw)
    if (
        not isinstance(data, dict)
        or not head
        or (data.get("base"), data.get("head")) != (base, head)
    ):
        raise ValueError("Quality evidence requires the exact base and head commits.")

    def number(value, maximum=10**12):
        if (
            type(value) not in (int, float)
            or not 0 <= value <= maximum
            or not math.isfinite(value)
        ):
            raise ValueError("Invalid quality measurement")
        return value

    def label(text):
        if not isinstance(text, str):
            raise ValueError("Invalid quality label")
        return re.sub(r"[^\w./(): #@+-]", "?", text[:180])

    def site(row):
        return {k: label(row[k]) for k in ("path", "function")} | {
            "line": number(row["line"])
        }

    try:
        result = dict(base=base, head=head)
        for key in ("added", "deleted", "python_files"):
            result[key] = number(data[key])
        for side in ("before", "after"):
            result[side] = {
                key: None if data[side][key] is None else number(data[side][key], 1)
                for key in ("verbosity", "erosion")
            }
        result["ranking"] = []
        for row in data["ranking"][:5]:
            result["ranking"].append(
                site(row)
                | {
                    "cc": number(row["cc"]),
                    **{
                        k: None if row[k] is None else number(row[k])
                        for k in ("before", "crap")
                    },
                }
            )
        result["mutations"] = []
        for row in data["mutations"][:20]:
            if row["outcome"] not in ("killed", "survived", "timeout", "error"):
                raise ValueError("Unknown mutation outcome")
            result["mutations"].append(
                site(row) | dict(outcome=row["outcome"], test=label(row["test"]))
            )
        return result
    except (KeyError, TypeError, IndexError) as exc:
        raise ValueError("Invalid quality evidence") from exc


def markdown(data):
    added, deleted = data["added"], data["deleted"]
    lines = [
        "### Quality drift",
        f"Production source · +{added} / −{deleted} · net {added - deleted:+} · {added + deleted} lines of churn",
        f"Function metrics and mutations cover {data['python_files']} changed Python files. Static test links are separate from measured coverage.",
        "| Metric | Before | After | Change |\n|---|---:|---:|---:|",
    ]

    def percent(n):
        return "—" if n is None else f"{n:.2%}"

    for name in ("erosion", "verbosity"):
        a, b = data["before"][name], data["after"][name]
        delta = "—" if a is None or b is None else f"{(b - a) * 100:+.2f} pp"
        lines[-1] += f"\n| {name.title()} | {percent(a)} | {percent(b)} | {delta} |"
    if data["ranking"]:
        lines.append("**Changed functions · branch-based CRAP1**")
        for row in data["ranking"]:
            score = row["crap"]
            suffix = f"CC only · {row['cc']}" if score is None else f"{score:.2f}"
            if score is not None and row["before"] is not None:
                suffix = (
                    f"{row['before']:.2f} → {suffix} ({score - row['before']:+.2f})"
                )
            lines.append(
                f"- {row['path']}:{row['line']} · {row['function']} · {suffix}"
            )
    counts = Counter(row["outcome"] for row in data["mutations"])
    total = counts["killed"] + counts["survived"]
    lines.append(
        "**Mutation sample** · "
        + (
            f"{counts['killed']}/{total} killed · {counts['survived']} survived"
            if total
            else "No conclusive trials"
        )
        + f" · Timeouts {counts['timeout']} · Errors {counts['error']}"
    )
    for row in data["mutations"]:
        test = " · " + row["test"] if row["test"] else ""
        lines.append(
            f"- {row['outcome']} · {row['path']}:{row['line']} · {row['function']}{test}"
        )
    return "\n\n".join(lines)
