# Contributing

Please use the [community license](LICENSE) for contributions and report vulnerabilities through the [security process](SECURITY.md).

## Build and test

Use Python 3.11+ and Git. The project uses uv to pin the development environment.

```sh
uv sync --frozen --python 3.12
uv run --frozen impact --version
uv run --frozen python -m unittest discover -s tests -v
uv run --frozen ruff check src tests
uv run --frozen ruff format --check src tests
uv run --frozen --all-extras python -m unittest discover -s tests -v
uv run --frozen python tests/self_host.py
uv build
```

The build writes a Python wheel and source archive in `dist/`. Test the wheel in an isolated environment outside the source directory. Verify that a local run creates an offline board and two readable PNGs.

## Where to work

- `source.py` reads snapshots. Keep it independent of target builds and application imports.
- `syntax.py` and `python_lang.py` extract facts into `model.py`. Include a fixture for both a matched call and a plausible false positive when adding a rule.
- `graph.py` resolves calls and compares the two graphs. Resolve ambiguity conservatively. Never traverse across revisions.
- `render.py` and `board.html` present projections. Escape repository-controlled text for each output context.
- `github.py` owns GitHub I/O. Use mocked API responses for ordinary tests. Use a disposable repository and explicit authorization for live write tests.

Use synthetic fixtures. Keep generated reports, credentials, local paths and application-specific source out of commits. Record user-visible changes under **Unreleased** in [the changelog](CHANGELOG.md).

## Release checklist

1. Update the project version in `pyproject.toml` and run `uv lock`. Move unreleased notes under the version and date. Update the README install commands.
2. Run the checks above, review the package contents and verify the tested commit on CI. Build from a clean checkout.
3. Create an annotated `vX.Y.Z` tag on that commit. Publish the wheel, source archive and `SHA256SUMS` to the GitHub release using the version's changelog notes.
4. Download the release as a reader, verify checksums and install the wheel in a fresh environment. Confirm `impact --version` and a sample analysis work. Keep published tags immutable.

## Quality drift on pull requests

Open a pull request for changes and include its Impact report. The advisory Ubuntu workflow measures the merge base and PR head. It writes the drift summary to GitHub Actions and attaches the Markdown report and revision-bound JSON as the **impact-review** artifact. The measurement job has read-only permissions and never uploads the source-bearing board. A separate GitHub Actions job reads the numeric results, checks the PR revision, and updates one bot comment. It never checks out the branch or republishes artifact Markdown. Fork and Dependabot runs use the publisher on the default branch after the read-only job finishes.

For a trusted branch, run these commands from the repository root, replacing 123 with the PR number.

~~~sh
uv sync --frozen --all-extras --group quality
uv run --frozen --all-extras --group quality python tools/quality.py --base origin/main
uv run --frozen impact pr 123 --open
~~~

The measurement command executes both revisions’ tests in temporary directories. These directories isolate file edits but are **not a security sandbox**. The command saves evidence under the Git directory for automatic inclusion when both commits match. Use `--out FILE` to save elsewhere and `impact pr 123 --quality FILE` to import it. Inspect the preview before using `--post`. To reproduce a report locally without GitHub, use `impact analyze --base "$(git merge-base origin/main HEAD)" --head HEAD`.

- Change size covers tracked production files under `src/impact_cli`. Churn is additions plus deletions.
- Function measurements use the changed Python files on each side. Erosion is the fraction of complexity-weighted source mass in functions with complexity above 10. Each function weighs its complexity times the square root of its source lines.
- CRAP1 is per function. Branch arcs from coverage.py contribute distinct destinations minus one per decision, plus one for the function. The covered count uses executed destinations and a confirmed function entry. The score is `CC + CC² × (1 − covered CC / CC)³`. Ambiguous one-line execution gets complexity only. Missing inputs show a dash.
- Verbosity counts the union of lines matched by the AST-grep rules and exact repeated 50-token windows spanning five or more lines, divided by token-bearing source lines. Rules live in `tools/quality.py`.
- Up to five isolated predicate inversions target changed functions in descending CRAP1 or complexity order. A clean suite runs first. Each trial reruns the suite with fail-fast. Timeouts and runner errors are inconclusive. A survivor is a lead for review and may be behaviorally equivalent. Set `--mutants 0` to skip mutations.
