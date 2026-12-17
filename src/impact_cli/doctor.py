"""Read-only checks for local analysis and optional GitHub publication."""

import json
import shutil
import subprocess

from . import github
from .source import git


def diagnose(repo):
    checks = {"git": bool(shutil.which("git")), "gh": bool(shutil.which("gh"))}
    checks["shallow"] = (
        git(repo, "rev-parse", "--is-shallow-repository").strip() == b"true"
    )
    try:
        from .syntax import grammar

        checks["tree_sitter"] = all(
            parser.parse(b"").root_node is not None
            for parser, _ in map(grammar, ("javascript", "typescript", "tsx", "kotlin"))
        )
    except (ImportError, OSError, RuntimeError, ValueError, TypeError):
        checks["tree_sitter"] = False
    try:
        import resvg_py

        checks["resvg"] = resvg_py.svg_to_bytes(
            svg_string='<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>'
        ).startswith(b"\x89PNG")
    except (ImportError, OSError, RuntimeError, ValueError, TypeError):
        checks["resvg"] = False
    checks.update(
        origin=None,
        origin_matches=None,
        authenticated=False,
        attach=False,
        visibility=None,
        permissions={},
    )
    try:
        checks["origin"], _ = github.identify(repo, "1")
    except (subprocess.CalledProcessError, ValueError, OSError):
        pass
    if checks["gh"]:
        checks["attach"] = github.supports_attach()
        try:
            subprocess.run(
                ["gh", "auth", "status", "--hostname", "github.com", "--active"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
                timeout=15,
            )
            checks["authenticated"] = True
            if checks["origin"]:
                remote = github.api("repos/" + checks["origin"])
                checks["origin_matches"] = (
                    remote.get("full_name", "").lower() == checks["origin"].lower()
                )
                checks["permissions"] = remote.get("permissions", {})
                checks["visibility"] = remote.get("visibility")
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    return checks


def run(args, repo):
    checks = diagnose(repo)
    if args.json:
        print(json.dumps(checks, sort_keys=True))
    else:
        for name, value in checks.items():
            print(f"{name:16} {value if value is not None else 'unavailable'}")
    return 0 if all(checks[name] for name in ("git", "tree_sitter", "resvg")) else 2
