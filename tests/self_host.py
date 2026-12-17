"""Exercise the installed CLI on a reproducible subset of its own checkout."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def exercise(repo):
    def run(*args):
        return subprocess.check_output(args, cwd=repo, env=env)

    env = dict(
        os.environ,
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_AUTHOR_DATE="2001-01-01T00:00:00Z",
        GIT_COMMITTER_DATE="2001-01-01T00:00:00Z",
        XDG_CACHE_HOME=str(repo / ".git/cache"),
    )
    root = Path(__file__).resolve().parents[1]
    for name in [
        "src/impact_cli/graph.py",
        "src/impact_cli/syntax.py",
        "tests/test_analysis.py",
    ]:
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((root / name).read_bytes())
    run("git", "init", "-q")
    run("git", "add", ".")
    run(
        "git",
        "-c",
        "user.name=Tester",
        "-c",
        "user.email=test@example.org",
        "commit",
        "-qm",
        "fixture",
    )
    source = repo / "src/impact_cli/graph.py"
    source.write_text(
        source.read_text().replace(
            "    left, right = Index(old,",
            "    assert depth >= 0\n    left, right = Index(old,",
            1,
        )
    )

    def impact(*args):
        return run(sys.executable, "-m", "impact_cli.cli", *args)

    impact("analyze")
    out = repo / ".git/impact/working"
    report = (out / "impact.json").read_bytes()
    data = json.loads(report)
    assert (
        "tests/test_analysis.py#graph"
        in data["after"]["test_callers"]["src/impact_cli/graph.py#compare"]
    )
    assert (out / "board.html").is_file() and (
        out / "after.png"
    ).read_bytes().startswith(b"\x89PNG")
    assert b"Cache hit" in impact("analyze")
    impact("analyze", "--refresh")
    assert report == (out / "impact.json").read_bytes()
    assert 0 < len(impact("query", "brief", "--budget", "500").rstrip()) <= 500
    check = json.loads(impact("check", "--json"))
    assert check["exit_code"] == 0 and (out.parent / "receipts.json").is_file()
    assert b"passed" in impact("certify")
    return hashlib.sha256(report).hexdigest()


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        print(exercise(Path(temp).resolve()))
