# Public repository benchmarks

These measurements compare a fresh analysis, an identical cached analysis
and a saved-report query. Each sample uses one pinned commit and its first
parent in a new two-commit Git repository. The benchmark fetches Git objects
without checking out files, installing the target's dependencies or running its code.

| Change | Source files | Fresh analysis | Cache hit | Brief query | Source tokens | Brief tokens | Fewer tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [FastAPI](https://github.com/fastapi/fastapi/commit/deddb98ff24b5123941711ccd0612137c3638d5a) | 1,247 | 2,129 ms | 150 ms | 131 ms | 913,022 | 382 | 99.96% |
| [Express](https://github.com/expressjs/express/commit/9a34acf03cb818ff3f8bc40e44176e277a25cbb9) | 141 | 628 ms | 164 ms | 118 ms | 137,093 | 387 | 99.72% |
| [Spring Petclinic Kotlin](https://github.com/spring-petclinic/spring-petclinic-kotlin/commit/7aa72b997944773b759155cb776e880e5c865adc) | 40 | 570 ms | 153 ms | 126 ms | 17,100 | 358 | 97.91% |

Measured on macOS 26.6.2 arm64 with Python 3.12.6 for the CLI and Git 2.52.0.
Fresh analysis is a single sample with empty Impact caches. Cache hit and
brief query are medians of five separate CLI launches, including process
startup and Git discovery. Fresh analysis includes parsing, comparison
and report rendering with the default history setting. Each cache hit must explicitly report reuse
of an unchanged report. A new edit may require considerably more work.
Fetching objects and counting tokens are outside the timed intervals.

The source baseline sums `cl100k_base` tokens for the UTF-8 contents of
each supported file in the head revision, including tests and examples.
Each file is counted separately, with replacement for invalid UTF-8. The
brief count uses the actual stdout of `impact query brief --budget 1500`.
The CLI uses a conservative byte bound, so the measured token count is
usually much smaller than that ceiling. These reductions describe the
difference in input size for a specific change. A brief omits source detail
and cannot replace a full review. Three samples do not predict performance
on arbitrary repositories or hardware.

## Reproduce

Run from the impact-cli source checkout with Git and uv available.

```sh
uv run --with 'tiktoken==0.12.0' python benchmarks/run.py --repeat 5
```

The first run needs network access to GitHub and the tokenizer vocabulary.
For local reruns, pass `--mirrors DIR` pointing to bare repositories named
`fastapi`, `express` and `spring` that contain the pinned commits and parents.
Pass `--impact /absolute/path/to/impact` to time a specific executable. Use
a stable installation while measuring because editing an installed source
file correctly invalidates the report cache. The script emits JSON with
full revision IDs, platform, timings and counts.
