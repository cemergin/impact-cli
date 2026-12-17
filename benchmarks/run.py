"""Measure fresh and repeated CLI runs against pinned public Git objects."""

import argparse
import json
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter

import tiktoken

from impact_cli.source import blobs, supported, tracked

TARGETS = {
    "fastapi": ("fastapi/fastapi", "deddb98ff24b5123941711ccd0612137c3638d5a"),
    "express": ("expressjs/express", "9a34acf03cb818ff3f8bc40e44176e277a25cbb9"),
    "spring": (
        "spring-petclinic/spring-petclinic-kotlin",
        "7aa72b997944773b759155cb776e880e5c865adc",
    ),
}


def measure(name, args, tokenizer):
    slug, head = TARGETS[name]
    source = args.mirrors / name if args.mirrors else f"https://github.com/{slug}.git"
    with TemporaryDirectory(prefix="impact-bench-") as temp:
        repo = Path(temp)

        def git(*args):
            return subprocess.check_output(["git", "-C", repo, *args]).decode().strip()

        git("init", "--quiet")
        git("fetch", "--quiet", "--no-tags", "--depth=2", source, head)
        git("update-ref", "HEAD", head)
        base = git("rev-parse", "HEAD^")
        out = repo / ".git" / "impact" / "bench"
        env = dict(os.environ, XDG_CACHE_HOME=str(repo / ".git" / "cache"))

        def timed(*cmd):
            start = perf_counter()
            result = subprocess.check_output(
                [args.impact, *cmd, "--repo", repo], env=env
            )
            return round((perf_counter() - start) * 1000, 2), result

        analyze = ("analyze", "--base", base, "--head", head, "--out", out)
        cold, _ = timed(*analyze)
        warm = []
        for _ in range(args.repeat):
            duration, status = timed(*analyze)
            if b"cache hit" not in status.lower():
                raise RuntimeError(f"Expected a report cache hit: {status!r}")
            warm.append(duration)
        query = []
        for _ in range(args.repeat):
            duration, brief = timed(
                "query", "brief", "--report", out, "--budget", "1500"
            )
            if not brief.strip() or len(brief) > 1500:
                raise ValueError("Unexpected brief size")
            query.append(duration)
        # Count each supported source blob once per path, even for duplicate content.
        oids = [oid for path, oid in tracked(repo, head).items() if supported(path)]

        def count(raw):
            return len(tokenizer.encode_ordinary(raw.decode(errors="replace")))

        total = sum(count(raw) for _, raw in blobs(repo, oids))
        brief_count = count(brief)
        return dict(
            repository=slug,
            head=head,
            base=base,
            files=len(oids),
            cold_ms=cold,
            cached_ms=median(warm),
            query_ms=median(query),
            source_tokens=total,
            brief_tokens=brief_count,
            reduction_pct=round(100 * (1 - brief_count / total), 3),
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument(
        "--mirrors",
        type=Path,
        help="Local bare repos named fastapi, express and spring",
    )
    parser.add_argument("--impact", default="impact", help="Path to the CLI under test")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    if args.mirrors:
        args.mirrors = args.mirrors.resolve()
    tokenizer = tiktoken.get_encoding("cl100k_base")
    print(
        json.dumps(
            dict(
                platform=platform.platform(),
                repeat=args.repeat,
                encoding=tokenizer.name,
                results=[measure(name, args, tokenizer) for name in TARGETS],
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
