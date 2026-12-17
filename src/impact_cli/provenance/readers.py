"""Normalize explicit agent JSON/JSONL exports without loading vendor databases."""

import json
from datetime import datetime, timezone
from pathlib import Path
import re
import shlex

from .redact import redact

AGENTS = ("claude", "codex", "cursor", "antigravity", "copilot", "opencode")
MAX_BYTES = 16 * 1024 * 1024
CHECK = re.compile(
    r"(?:^|[\s/])(?:pytest|unittest|jest|vitest|ktlint|ruff|eslint|mypy|test|check|lint|[\w:-]+:test)(?:\s|$|\.)",
    re.I,
)


def _time(ts):
    if isinstance(ts, dict):
        ts = ts.get("end") or ts.get("start") or ts.get("created")
    try:
        number = float(ts)
        return number / 1000 if number > 1e11 else number
    except (ValueError, TypeError):
        try:
            d = datetime.fromisoformat(str(ts))
            return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
        except (ValueError, OverflowError, OSError):
            return None


def _object(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def _records(path):
    if not path.is_file() or path.is_symlink() or path.stat().st_size > MAX_BYTES:
        raise ValueError("Session must be a regular JSON/JSONL file up to 16 MiB.")
    try:
        raw = path.read_text(encoding="utf-8-sig")
        try:
            result = json.loads(raw)
        except json.JSONDecodeError:
            result = [json.loads(line) for line in raw.splitlines() if line.strip()]
    except (ValueError, RecursionError):
        raise ValueError("Invalid session JSON or JSONL.") from None
    if isinstance(result, dict):
        for key in ("messages", "steps", "events", "turns", "conversation", "bubbles"):
            if isinstance(result.get(key), list):
                return result[key]
        return [result]
    if not isinstance(result, list):
        raise ValueError("Expected a JSON session object or list.")
    return result


def _parts(record):
    """Unwrap Codex events, Copilot data, Claude messages and OpenCode parts."""
    nested = record.get("payload") or record.get("data") or record.get("message")
    item = {**record, **_object(nested)}
    item.update(_object(item.get("state")))
    tool = _object(item.get("toolFormerData"))
    if tool:
        item.update(tool)
        item["arguments"] = tool.get("params") or tool.get("rawArgs")
    nested_user = _object(item.get("userInput"))
    if nested_user:
        item.update(nested_user)
        item["role"] = "user"
    blocks = item.get("parts") or item.get("content")
    if isinstance(blocks, list):
        for block in blocks:
            if isinstance(block, dict):
                yield {**item, **block, **_object(block.get("state"))}
    else:
        yield item
    for call in item.get("toolCalls") or item.get("tool_calls") or []:
        if isinstance(call, dict):
            yield {**item, **call, **_object(call.get("function"))}


def _status(item):
    result = _object(item.get("result"))
    code = item.get("exit_code", item.get("exitCode", result.get("exitCode")))
    if code is None:
        code = _object(item.get("metadata")).get("exit")
    if code is None:
        match = re.search(
            r"(?i)\b(?:process exited with code|exit code:)\s*(-?\d+)",
            str(item.get("output", "")),
        )
        if match:
            code = int(match[1])
    if (
        item.get("is_error")
        or item.get("success") is False
        or item.get("status") in ("failed", "error")
    ):
        return "failed"
    if code is not None:
        return "passed" if str(code) == "0" else "failed"
    if item.get("status") == "passed":
        return "passed"
    return "inconclusive"


def _path(value, repo):
    if not isinstance(value, str) or not value:
        return None
    if value.startswith("file://"):
        from urllib.parse import unquote, urlparse

        uri = urlparse(value)
        if uri.netloc not in ("", "localhost"):
            return None
        value = unquote(uri.path)
    path = Path(value)
    if path.is_absolute():
        if not path.is_relative_to(repo):
            return None
        path = path.relative_to(repo)
    return path.as_posix() if ".." not in path.parts else None


def read(agent, path, repo, session=0):
    """Return redacted events. Source text, tool output and external IDs stay local."""
    agent = {"claude-code": "claude", "claude_code": "claude"}.get(agent, agent)
    if agent not in AGENTS:
        raise ValueError("Expected one of " + ", ".join(AGENTS))
    events, calls = [], {}
    prefix = f"{agent}-{session}"
    for record in _records(Path(path)):
        if not isinstance(record, dict):
            continue
        for item in _parts(record):
            kind = str(item.get("type", "")).lower()
            name = str(
                item.get("toolName") or item.get("tool") or item.get("name") or kind
            ).lower()
            stamp = _time(
                item.get("timestamp") or item.get("time") or item.get("createdAt")
            )
            correlation = str(
                item.get("call_id")
                or item.get("tool_use_id")
                or item.get("toolCallId")
                or item.get("callID")
                or item.get("id")
                or ""
            )
            if correlation in calls and (
                "output" in kind or "result" in kind or "complete" in kind
            ):
                previous = calls[correlation]
                previous["status"] = _status(item)
                continue
            # Unmatched tool results can be wrapped as user messages. They are
            # neither requests nor decisions and may contain arbitrary source.
            if kind in (
                "tool_result",
                "function_call_output",
                "custom_tool_call_output",
                "thinking",
                "reasoning",
                "redacted_thinking",
                "tool.execution_complete",
            ):
                continue
            raw = item.get("arguments") or item.get("input") or item.get("args")
            args = {**item, **_object(raw)}
            for key in ("runCommand", "codeAction", "fileEdit", "editFile", "toolCall"):
                args.update(_object(item.get(key)))
            paths = [
                args.get(k)
                for k in (
                    "path",
                    "file",
                    "file_path",
                    "filePath",
                    "targetFile",
                    "relativeWorkspacePath",
                    "fileUri",
                    "TargetFile",
                )
            ]
            if isinstance(args.get("files"), list):
                paths.extend(args["files"])
            changes = args.get("changes")
            if isinstance(changes, dict):
                paths.extend(changes)
            command = (
                args.get("command")
                or args.get("commandLine")
                or args.get("cmd")
                or args.get("CommandLine")
            )
            if isinstance(command, list):
                command = shlex.join(map(str, command))
            patch = args.get("patchText") or args.get("patch") or command or raw
            if isinstance(patch, str):
                paths.extend(
                    re.findall(r"(?m)^\*\*\* (?:Update|Add|Delete) File: (.+)$", patch)
                )
            paths = sorted({p for val in paths if (p := _path(val, repo))})
            role = str(
                item.get("role") or _object(item.get("info")).get("role") or ""
            ).lower()
            text = (
                item.get("text")
                or item.get("content")
                or item.get("prompt")
                or item.get("message")
                or item.get("userResponse")
                or item.get("summary")
                or ""
            )
            if not isinstance(text, str):
                text = ""
            if paths and (
                re.search(
                    "edit|write|patch|replace|create.file|code.action|str_replace", name
                )
                or (isinstance(patch, str) and "*** Begin Patch" in patch)
            ):
                event = "edit"
            elif command or kind in ("run", "test", "check"):
                event = (
                    "run"
                    if kind in ("run", "test", "check") or CHECK.search(str(command))
                    else "command"
                )
            elif kind in ("plan", "decision") or name in (
                "update_plan",
                "todowrite",
                "exitplanmode",
            ):
                event = "decision" if kind == "decision" else "plan"
                text = text or str(args.get("plan") or args.get("todos") or "")
            elif (
                kind
                in (
                    "user.message",
                    "user_message",
                    "request",
                    "prompt",
                    "user_input",
                    "userinput",
                )
                or role in ("user", "human")
                or kind.endswith("_user_input")
                or item.get("type") == 1
            ):
                event = "request"
            elif role == "assistant" or kind in (
                "assistant.message",
                "agent_message",
                "assistant",
                "planner_response",
            ):
                event = (
                    "plan"
                    if re.match(r"(?i)^\s*(plan|i.ll |i will )", text)
                    else "decision"
                )
            else:
                continue
            if event in ("plan", "decision", "request") and not text:
                continue
            info = dict(
                id=f"{prefix}-{len(events) + 1}",
                session=prefix,
                kind=event,
                time=stamp,
                files=paths,
            )
            if event in ("request", "plan", "decision"):
                info["text"] = redact(text[:4096])[:500]
            if event in ("run", "command"):
                # Limit untrusted text before matching. Never retain shell bodies.
                shell = str(command or "").splitlines()
                info["command"] = redact(shell[0][:4096])[:300] if shell else ""
                info["status"] = _status(item)
                if correlation:
                    calls[correlation] = info
            if event == "edit":
                line = (
                    args.get("line") or args.get("startLine") or args.get("start_line")
                )
                if isinstance(line, int) and line > 0:
                    info["line"] = line
            events.append(info)
    return events


def read_all(specs, repo):
    events = []
    for n, spec in enumerate(specs):
        agent, sep, name = spec.partition("=")
        if not sep or not name:
            raise ValueError("Use --session AGENT=FILE.")
        events.extend(read(agent, Path(name), repo, n))
    return events
