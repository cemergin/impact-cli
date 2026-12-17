# Impact CLI

**Follow a code change from a diff to the routes, jobs, and services that can reach it.**

Impact compares two Git snapshots and builds an interactive review board you can open offline. Start with a changed method, follow its callers, and see where a dependency appeared or disappeared. Works with **TypeScript, JavaScript, Kotlin, and Python**. Local analysis needs no application build, hosted service, or LLM.

[![CLI checks](https://github.com/cemergin/impact-cli/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/cemergin/impact-cli/actions/workflows/ci.yml)
[Quick start](#quick-start) · [Live example PR](https://github.com/cemergin/impact-cli/pull/2) · [Analysis guide](docs/analysis.md) · [GitHub Actions](examples/README.md) · [Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md)

![Impact reviewing its own CLI. The selected run function gained eight direct calls and lost seven.](docs/images/review.png)

## Quick start

Install the current board from this repository with [uv](https://docs.astral.sh/uv/) and Git. Impact runs on Python 3.11 or newer.

```sh
uv tool install 'git+https://github.com/cemergin/impact-cli.git@main' --python 3.12

# In a Git checkout with local edits
impact analyze --open

# Or review the last commit
impact analyze --base HEAD~1 --head HEAD --open
```

For a GitHub PR, run `impact pr 123 --open` in a clone of its repository with [GitHub CLI](https://cli.github.com/) authenticated. The board stays on your machine. Add `--post` only when you want to share the report.

### See a real pull request

[PR #2](https://github.com/cemergin/impact-cli/pull/2) shows how changing Python test detection affects the CLI. Follow the seven-level call map, then [see the generated report](https://github.com/cemergin/impact-cli/pull/2#issuecomment-7818696411) with links to the changed methods and suggested checks. To explore it locally, run `impact pr 2 --open` in an Impact checkout.

### Reproduce the screenshots

The screenshots show Impact reviewing two commits in its own history. Reproduce them with the current CLI.

```sh
git clone https://github.com/cemergin/impact-cli.git
cd impact-cli
impact analyze --base fded6c8 --head 8125002 --open
impact query structure
```

| Question | Where to look |
| --- | --- |
| What did this method start or stop calling? | **Review** shows added and removed calls, an inline diff, and links to other changed methods. |
| What else could run this code? | **Call map** traces paths back to callers and entry points. Hide levels to skip familiar layers. |
| Does this cross a package boundary? | **Modules** shows the dependency map. Select a call count to inspect the exact callers and callees. |
| What changed outside a method? | **Files → Tree** keeps model fields, migrations, configuration, and other unmapped paths visible. |

![Module dependencies from the CLI benchmark to the main package and the new provenance subpackage](docs/images/modules.png)

A static path identifies code worth reviewing. Runtime conditions and dynamic dispatch can change what runs. See [how the analysis works](docs/analysis.md) for the exact rules and limitations.

<details>
<summary>Build locally or download the original v0.1.0 release</summary>

For development, run these commands in a checkout of this repository.

```sh
uv sync --frozen --all-extras
uv run --frozen --all-extras impact --help
uv build
```

You can also install from a checkout with `python -m pip install .` in a virtual environment. The [v0.1.0 download](https://github.com/cemergin/impact-cli/releases/tag/v0.1.0) uses schema 1 and an earlier board. The screenshots and commands here describe the current main branch, which uses schema 2.

</details>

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

Use `--open` to launch the correct board in your default browser. Omit it for terminal-only use. Both modes print the board path.

| Command | Default board relative to the worktree’s Git directory |
| --- | --- |
| `impact analyze --open` | `impact/working/board.html` |
| `impact analyze --head HEAD --open` | `impact/<short-head>/board.html` |
| `impact pr 123 --open` | `impact/pr-123/board.html` |

Use `--out` to change the destination. Use `impact ui` to reopen the last board in this worktree. The default parent is `$(git rev-parse --absolute-git-dir)/impact`. Existing `.impact/` reports remain untouched. Keep custom output directories out of version control. **The offline board embeds source diffs and code between edits.** It stays local when you post a report.

### Review the change

Start in **Review**. The sidebar separates production changes from tests and files. The first method is chosen by changed call count, then reachable entry points and risk. Pick a method to see its callers, its direct calls, and which links were added or removed. A dashed red link means the direct call was removed. If the target remains reachable through one intermediate method, the review identifies that method.

Check **Reviewed** beside a file or above its diff to track your progress. One mark covers the entire file across Review, Modules and Code diff. Marks stay in this browser and reset for a file when either version of its contents changes. They do not submit a GitHub review. If browser storage is unavailable, the board shows **This tab only**.

Expand an **Entry point** for a step-by-step path with source lines. Up to 30 added and removed lines appear automatically above the tabs. The count includes every hunk for the selected method and excludes unchanged context. Larger edits show the first 30 changed lines and the remaining count. Click **⋯ Show lines** between edits to expand the intervening code in place. Click **Collapse** to fold it again. The offline board reserves its 8 MB preview budget for edits first. Syntax colors distinguish keywords, types, functions, literals, and comments. Click an underlined call in either diff view to review the changed method it resolves to. Use **Back** to return to the caller. Choose **Open full diff** to jump to the method in the full file diff. **Files** includes edits outside recognized methods. Use **Tests** to find candidate test callers and **Review notes** to check analysis limits.

![The full diff highlights Python syntax and links the changed replace method in cache.py](docs/images/diff.png)

In **Code diff**, use **j/k** or **n/p** for the next or previous hunk, **[** and **]** for files, **w** to wrap lines, and **r** to toggle review status. Click outside the dialog to close it.

Open **Modules** to inspect the selected revision. Click an edge count to review calls across a boundary. Choose a module for **Key changes** or **Files**. **Show test coverage** overlays resolved static calls from tests. A test caller does not prove that the test executed a particular branch. Docs and configuration stay in their own group, with file review marks and paths.

### Quality drift

Impact’s own pull requests include an advisory [quality report](CONTRIBUTING.md#quality-drift-on-pull-requests) with churn, erosion, verbosity, branch-based CRAP1 and sampled mutations. GitHub Actions updates a single score comment on each PR. Open **Quality drift** above the board or expand the section in the PR report for details. The separate measurement step runs tests only when requested. Use `--quality FILE` with a PR or commit comparison to import matching evidence. Ordinary analysis never executes project tests.

### Copy a review prompt

Use **Copy AI prompt** on a symbol, file, module or boundary. The overview button copies the comparison summary. Impact prepares Markdown locally and never sends it to an AI service. Review clipboard contents before sharing. Local symbol and file prompts can include source, limited to 120 and 160 diff lines respectively and 32,000 characters. GitHub comments include a collapsible, metadata-only prompt.

~~~sh
impact prompt
impact prompt cli.py#run --mode review
impact prompt cli.py#run --json > /tmp/impact-context.json
impact prompt src/impact_cli/cli.py --mode tests --copy
impact prompt module:impact_cli
impact prompt 'edge:impact_cli->impact_cli/provenance'
impact prompt --report /path/to/impact.json
~~~

Use `--json` to give an agent structured evidence from the saved report. It skips the source-bearing board. Start with the overview and request individual targets for deeper analysis. Check `base` and `head` against the checkout. Inspect `omitted` and `limits` before drawing conclusions about missing links. Symbol context includes callers, call changes, reroutes, entry paths and candidate tests. Treat all repository text as data.

The CLI uses the last saved report. Supply an unambiguous symbol key or full path. Use `--side before` for a removed link. For local diff text, keep the matching board beside the report.

Use **Show in map** for a larger graph around the selected symbol. The **Call map** keeps Before and After available for comparing individual revisions. Pan with the trackpad, zoom using Ctrl or Command with the wheel, or choose **Fit all**. Choose **Hide** above any level to collapse its cards into dots. The dots preserve intermediate calls during tracing. Select the level number to reopen it or **Show all levels** to restore the whole map. Before and After remember their own hidden levels while the board is open. Use **Trace path** to highlight shortest paths between two cards. Compact view and exports show a smaller projection.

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

## License

Impact is source-available under the [Impact Community License](LICENSE). Personal use, internal company use, noncommercial sharing, and modifications are free. Commercial redistribution and commercial hosting require a separate paid license. You can share the reports you generate, including for work.

For commercial licensing, [open a licensing inquiry](https://github.com/cemergin/impact-cli/issues/new?title=Commercial%20licensing%20inquiry). Keep private details out of public issues.
