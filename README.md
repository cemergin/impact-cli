# impact-cli

See which routes, jobs and queue listeners can reach the code you changed. Run `impact` in a Git checkout to get a local interactive board, two graph snapshots and a review comment you can preview before publishing.

**Development checkout · schema 2** · [Changelog](CHANGELOG.md) · [Goals and roadmap](ROADMAP.md) · [How analysis works](docs/analysis.md) · [GitHub setup](examples/README.md) · [Contributing](CONTRIBUTING.md)

## What a reviewer sees

Suppose a pricing helper changes. Two routes and a scheduled job can reach it through different services. Follow the arrows from each entry point toward the edit.

```mermaid
flowchart LR
  subgraph API
    read["GET /quotes"]
    place["POST /orders"]
  end
  subgraph Orders
    job["Scheduled repricing"]
    quote["QuoteService.preview"]
    submit["OrderService.place"]
  end
  subgraph Pricing
    price["priceFor"]
  end
  read --> quote
  place --> submit
  job --> quote
  quote --> price
  submit --> price
  style price fill:#ffedd0,stroke:#df9d40,color:#21364a
```

This illustrates the model. The generated overview compresses long paths. Select a card in the board to see callers, callees, module labels and call sites. Switch between revisions to inspect removed paths. A static path identifies something to review. Runtime conditions can prevent execution.

## Install

The board, SQLite cache and commands described here are available in the **development checkout**. To try this version from the checkout, run the following with Python 3.11+ and Git.

```sh
uv tool install --editable . --python 3.12
# Or use a project-local environment with both optional integrations
uv sync --frozen --all-extras
uv run --frozen --all-extras impact --help
```

The core CLI uses the Python standard library, Tree-sitter grammars and resvg. MCP and SCIP are optional. PR authoring can use a trusted host command. See the [analysis settings](docs/analysis.md), [verification guide](docs/verification.md), [query and agent guide](docs/queries.md), [PR authoring and privacy guide](docs/provenance.md) and [benchmarks](docs/benchmarks.md).

### Published v0.1.0

The original release uses schema 1 and the older board. It lacks the development commands and opens reports from `.impact/` manually.

Use Git, Python 3.11+ and [uv](https://docs.astral.sh/uv/). People with access to this private repository can download the wheel from [the v0.1.0 release](https://github.com/cemergin/impact-cli/releases/tag/v0.1.0). With an authenticated GitHub CLI, run these commands in an empty directory.

```sh
gh release download v0.1.0 --repo cemergin/impact-cli --pattern '*.whl' --pattern SHA256SUMS
grep '\.whl$' SHA256SUMS | shasum -a 256 -c -
uv tool install ./impact_cli-0.1.0-py3-none-any.whl --python 3.12
impact --version
```

The wheel includes the CLI and board template. The installer downloads pinned parser and rendering dependencies. No private package registry is required. With GitHub SSH access you can instead install the tag directly.

```sh
uv tool install 'git+ssh://git@github.com/cemergin/impact-cli.git@v0.1.0' --python 3.12
```

To build from source, clone the tag and install from the checkout.

```sh
gh repo clone cemergin/impact-cli
cd impact-cli
git checkout v0.1.0
uv tool install . --python 3.12
impact --version
```

Alternatively, run `python -m pip install .` in a virtual environment. Local analysis runs without GitHub credentials, an application build, a browser service or an LLM.

## Start in the repository you want to review

```sh
# Compare HEAD with staged, unstaged and untracked work and open the board
impact analyze --open

# Two exact Git revisions
impact analyze --base HEAD~1 --head HEAD --out /tmp/impact-review

# Limit expansion to five incoming call hops
impact analyze --repo /path/to/checkout --depth 5

# Preview a GitHub PR from a clone with a matching github.com origin
impact pr 123 --open
```

Use `--open` to launch the correct board in your default browser. Omit it for terminal-only use. Both modes print the board path. Run these commands with the local checkout for unreleased features.

| Command | Default board relative to the worktree’s Git directory |
| --- | --- |
| `impact analyze --open` | `impact/working/board.html` |
| `impact analyze --head HEAD --open` | `impact/<short-head>/board.html` |
| `impact pr 123 --open` | `impact/pr-123/board.html` |

Use `--out` to change the destination. Use `impact ui` to reopen the last board in this worktree. The default parent is `$(git rev-parse --absolute-git-dir)/impact`. Existing `.impact/` reports remain untouched. Keep custom output directories out of version control. **The offline board embeds source diffs.** It stays local when you post a report.

### Review the change

The call map displays connected production symbols across levels. Pan with the trackpad, zoom using Ctrl or Command with the wheel, or choose **Fit all**. Use **Trace path** to select a caller and destination. Click **± Diff** on a method to jump to its changed lines. Use **Code diff** to see source edits outside recognized methods. The compact view and exports show a smaller projection.

```sh
impact watch --interval 2 --open
impact diff --base HEAD~1 --head HEAD --json
impact analyze --history-commits 200 --max-risk 70 --fail-on-new-cycle
impact certify
impact query brief --budget 1000
impact query tests --cmd
impact check --dry-run
impact wiki --out docs/architecture.md
```

Watch rewrites the local report on input changes. Refresh the browser to see the new file. The wiki exports the saved impact slice. Run `impact check` only in a trusted checkout as it executes project code. PR reviews scan up to 200 recent commits unless you pass `--no-history`. Local analysis enables history only with `--history-commits N`.

On a subsequent review, `impact pr 123 --since last --open` marks symbols and bindings newly present in the PR impact since its last analyzed head. An explicit SHA works too. For local analysis, `--since` selects the base commit. Local checkpoints remember commits, so uncommitted edits are always compared to a commit.

### Repeat a review

Run the same command again. A cache hit skips source indexing, traversal and graph rendering. GitHub PRs still check the current revisions, and `--post` still checks the PR and updates its comment if needed. Run `impact pr 123 --refresh --open` or `impact analyze --refresh --open` to force a new analysis.

A repository-local SQLite store reuses parsed facts across snapshots by parser version, path and Git blob ID. Changed inputs still require linking and traversal. A separate cache verifies the latest report per output directory. It checks the checkout, commit IDs, local source changes, depth, tool code, board template and dependency versions. The outputs stay in place. A separate checksum record is stored under `$XDG_CACHE_HOME/impact-cli`, defaulting to `~/Library/Caches/impact-cli` on macOS or `~/.cache/impact-cli` elsewhere. Deleting the record or a graph output triggers a rebuild. An absent or edited Markdown preview can be reconstructed directly from the verified report.

| Output | Use |
| --- | --- |
| `board.html` | Pan, zoom, search and explore the two graphs offline. Keep the PNGs alongside it for the download buttons. |
| `impact.json` | Inspect the canonical comparison, changed targets, paths and coverage gaps. |
| `before.mmd` and `after.mmd` | Edit the compact Mermaid projections. |
| `before.png` and `after.png` | Share 2× renders of the board overviews. |
| `comment.md` | Review the proposed GitHub comment and source links. |

## Publish deliberately

```sh
impact pr 123 --post
impact pr 123 --post --images --hosting auto
impact pr 123 --write
impact pr 123 --write --post
```

The first command creates or updates one marked comment by the current author. The second chooses the `impact-assets` branch for public repositories, or GitHub attachments when supported in private repositories, with Mermaid fallback. The third writes a local `pr.md`. The fourth publishes the managed portion of the PR description as the PR author. Managed blocks protect unrelated prose and detect edits inside the generated region. Identical overviews appear once. The CLI leaves the PR branch alone. See [permissions and CI](examples/README.md) before enabling writes.

## Language coverage

| Source | Examples of recognized relationships |
| --- | --- |
| TypeScript and JavaScript, including TSX and JSX | ES imports, bounded barrel re-exports, tsconfig path aliases, common CommonJS bindings, typed constructor parameters, Express-style routes and Nest-style decorators |
| Kotlin and Kotlin scripts | Package and import aliases, typed receivers, Spring mapping annotations, scheduled methods and some SQS queue conventions |
| Python | Absolute and relative imports, annotated receivers, instance methods, FastAPI and Flask-style route decorators |

These are syntax-based adapters. Dynamic dispatch, complex re-exports, generated code, DI configuration, nonliteral routes, constants and schema-only edits can escape detection. Check parse issues, unmatched calls, the depth limit and unmapped files before drawing conclusions. See the [analysis contract](docs/analysis.md) for exactly what the counts mean.
