# Impact CLI

**See which routes, jobs, and services can reach the code you changed.**

Impact compares two Git snapshots and builds an offline review board for **TypeScript, JavaScript, Kotlin, and Python**. Trace a method to its callers, see which classes use a changed type, and jump straight to the diff. Local analysis requires no app build or AI service.

[![CLI checks](https://github.com/cemergin/impact-cli/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/cemergin/impact-cli/actions/workflows/ci.yml)

[Quick start](#quick-start) · [Review a change](#review-a-change) · [AI context](#give-a-coding-agent-focused-context) · [GitHub reports](#publish-a-github-report) · [Quality drift](#quality-drift-on-impact-prs)

![Review shows main calling run in cli.py. The change adds eight direct calls and removes seven. Three destinations remain reachable through analyze.](docs/images/review.png)

## Quick start

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git. This command installs the current board from `main` with Python 3.12.

```sh
uv tool install --python 3.12 'git+https://github.com/cemergin/impact-cli.git@main'
impact --version
```

If your shell can’t find `impact`, run `uv tool update-shell` and restart the terminal.

**In the repository you want to review**, choose one command. Replace `123` with your PR number. GitHub reviews need [GitHub CLI](https://cli.github.com/), `gh auth login`, and a clone whose `origin` points to the matching GitHub repository.

| What to review | Run |
| --- | --- |
| Staged, unstaged, and untracked edits since `HEAD` | `impact analyze --open` |
| The last commit | `impact analyze --base HEAD~1 --head HEAD --open` |
| A GitHub pull request | `impact pr 123 --open` |
| New impact since your previous review of that PR | `impact pr 123 --since last --open` |
| The last board you generated in this worktree | `impact ui` |

`--open` launches the matching board in your browser. Omit it to print the paths and stay in the terminal. **Nothing is posted to GitHub by default.**

<details>
<summary>Build from source or download a release</summary>

From an Impact checkout with Python 3.11 or newer, run the following to build a wheel and source archive in `dist/`.

```sh
uv sync --frozen --all-extras
uv run --frozen --all-extras impact --help
uv build
```

You can also run `python -m pip install .` in a virtual environment. The [v0.1.0 release](https://github.com/cemergin/impact-cli/releases/tag/v0.1.0) ships the original board and schema 1. This guide covers the current board and schema 2 on `main`.

</details>

## Review a change

### Which changes need closer inspection?

After analysis, run `impact matrix --out review.html` to export a compact offline table.
Choose a production method to see its routes, jobs, queues, candidate tests and unresolved
calls. Filter by **No entry path** to investigate missing links or **Type only** to see
changed declarations in files without mapped method edits. Keep this file private because
it contains project names, paths and symbols. Save it outside the checkout to keep it out
of later working-tree reviews.

Use `impact query matrix --json --budget 16000` for the same counts in scripts or
the read-only `matrix` MCP tool for agents. Both commands accept `--report` on the CLI
to inspect an existing report without indexing again. See [matrix evidence](docs/queries.md#review-matrix).

### Did a removed call really disappear?

Try the comparison pictured above. It works in a clean clone without GitHub authentication.

```sh
git clone https://github.com/cemergin/impact-cli.git
cd impact-cli
impact analyze --base fded6c8 --head db2fc39 --open
```

In **Review**, filter by `cli.py` and select **run**. The caller is on the left and the methods `run` calls are on the right. Green links show new calls and dashed red links show removed calls. Here, `run` stopped calling `identify` directly. Follow **analyze** above the graph to see how `run` can still reach `identify`.

Use the shortcuts under the filename to open the selected method in **Call map**, its enclosing type in **Types** or **Change map**, its module in **Modules**, or its patch in **Code diff**. Only related views appear. A menu lets you choose among multiple matches. Removed symbols open in **Before**. Click **Review** to return to the same selection.

Jump straight to **Entry points**, **Tests**, or **Review notes** from above the graph, even when the diff is long.

Check **Files** for edits outside recognized methods, including migrations and configuration. Open **Review notes** to see where the analysis was incomplete.

### Where is this method called?

Click a method name on the center card or its dotted underline in a diff. A small list opens beside the name. Click a caller to jump to its change. If the caller is unchanged, Impact shows its source line in Review. Switch between **Before** and **After** to find removed calls. For longer lists, filter by caller, file or line. Use ↑ / ↓ and Enter to jump, or Esc to dismiss the list.

Try **compare** in `graph.py` and filter the popover by `cli.py`. Choose one of the two calls in `analyze` to jump directly to that line.

![An anchored list beside compare shows the two calls in analyze and calls in tests.](docs/images/callers.png)

The list includes resolved calls in unchanged files and tests, even outside the displayed graph depth. Multiple calls from the same method on one line can share a row. A missing caller may be dynamic or external.

### Which types depend on this change?

Open **Types** and select **Symbol**. The two columns on the left show that `parse` and `_plan` construct `Unit`, which constructs `Symbol`. Select **Unit** to center it and see its references on the right. Hover or focus a card to highlight the path. Open **Second-level source locations** below the map to see where the links come from.

![The Types map shows parse and _plan constructing Unit, which constructs Symbol. The selected class diff is below the map.](docs/images/types.png)

The map follows up to two levels in each direction from a changed type. Use **+ more** to show additional branches, **Include tests** for test consumers, and **Before** for deleted types. Unchanged types show the part of the graph retained for this comparison. [See supported relationships and limits](docs/analysis.md#type-relationships).

### What does this change add up to?

The board opens on **Change map**. Each card is a changed type or a file with changed functions, and arrows show how they connect. **Start here** lists the changes that need the most attention. Select a card to list its changed code, then choose a method to read it in **Review**.

For a changed Kotlin, TypeScript or JavaScript function, **Logic** lists its checks, calls, exits and rendered elements before and after. Matching steps share a row and gaps show what is missing. Switch to **Overlaid** to see both versions in one list. The entry path above it shows the checks in front of each call, and opens by itself when one of them changed.

In **Review**, press `r` to mark the file reviewed and open the next one, or `j` and `k` to move between changes. Copy the address to return to the same change.

### Which classes implement the same interface?

Open **Change map** and search for `Invoice` in the [billing example](examples/Billing.kt). The purple dashed arrows show both `Invoice` and `Subscription` implementing `Payable`. The orange arrow labeled `customer N:1` follows the many-to-one relationship from `Invoice` to `Customer`.

![A class diagram with Invoice selected, its customer relationship, and two implementations of Payable.](docs/images/class-map.png)

- **PR changes** starts with changed code and its contracts and database associations. **All types** includes unchanged declarations. **Entities** limits the map to recognized entities. The search box can find any declaration in the chosen revision.
- Click a type to highlight its links and inspect their source lines. Double-click or choose **Focus** to bring its neighbors and other implementations of the same interfaces onto one canvas. Choose **Types** for the two-level view when available.
- Click legend items to filter arrows. Drag a card to reposition it, drag the background to pan, and use the zoom controls or pinch on a trackpad. **Fit** preserves card positions. **Reset layout** restores the initial arrangement.
- Large maps start in groups. Open a group, return with **Up**, or choose **Expand all**. Tests are optional. Switch **Before** and **After** to compare revisions.

[How the change map resolves relationships](docs/analysis.md#change-map)

### Which calls cross a module boundary?

On the same board, open **Modules → After**. Click **+16** between `impact_cli` and `impact_cli/provenance`. The first row shows `analyze` calling `hunk_summary` at line 345. Select either method to inspect it.

![The module graph shows three packages. Selecting the new link to provenance lists 16 calls with their callers, callees, and source lines.](docs/images/modules.png)

Select a module to see its key changes and files. **Show test coverage** overlays static calls from tests. Use it to find candidate tests. Only a test run can confirm what executed.

### How far does a change reach?

[PR #2](https://github.com/cemergin/impact-cli/pull/2) changed how Impact picks a Python test runner. From the same checkout, run the following with GitHub CLI authenticated.

```sh
impact pr 2 --open
```

Select **check.py → `_test_commands`**, then **Show in map**. Choose **After** and **Fit all**. Follow the paths from `main` to the new `_python_runner` helper. Use **Trace path** to highlight the shortest routes between two cards.

![The seven-level call map for PR 2 shows two paths converging on _plan, then _test_commands and _python_runner. Levels 2 and 3 are collapsed.](docs/images/call-map.png)

Click **Hide** above a level to collapse it into dots while keeping the connections visible. Click its number to reopen it, or choose **Show all levels** to restore the whole map.

### What changed in the code?

Choose **View diff** on `_test_commands`. The old pattern matching gives way to a call to `_python_runner(raw)`. Click the underlined helper to review its implementation, then **Back** to return.

![The Python diff replaces inline test detection with a clickable call to _python_runner at line 157 in check.py.](docs/images/diff.png)

- **Review** previews the first 30 added or removed lines of a method. **Open full diff** shows the rest. Click **⋯ Show lines** between edits to reveal unchanged code.
- **Code diff** supports `j` / `k` for hunks, `[` / `]` for files, `w` for line wrapping, and `r` to mark a file reviewed.
- **Reviewed** tracks the whole file across board views. Marks stay in your browser and reset when either version of the file changes. They never submit a GitHub review.

## Give a coding agent focused context

Choose **Copy AI prompt** on a method, file, module, or boundary. The default is **Explain**. Choose **Review** for potential regressions or **Tests** for test cases and expected outcomes, then click the copy button. The CLI accepts the same choices with `--mode explain`, `--mode review`, or `--mode tests`. For structured evidence, run these commands in the demo clone. The first command selects the original comparison again.

```sh
impact analyze --base fded6c8 --head db2fc39
impact query outline
impact prompt 'cli.py#run' --json > /tmp/impact-context.json
impact prompt 'edge:impact_cli->impact_cli/provenance'
```

The JSON includes revision IDs, callers, changed calls, entry paths, and candidate tests without source snippets. Check `base`, `head`, `omitted`, and `limits` before relying on a missing connection. Use `--report /path/to/impact.json` to select a saved comparison.

Markdown prompts for files and methods can include source, and so does `impact query logic`, which gives an agent the changed checks, calls and exits of a function. Inspect them before sharing. Impact prepares them locally. See [saved report queries](docs/queries.md) and [verification](docs/verification.md) for more ways to inspect the evidence.

## Publish a GitHub report

Run `impact pr 123 --open` and inspect the printed `comment.md` preview. [See the published example on PR #2](https://github.com/cemergin/impact-cli/pull/2#issuecomment-7818696411). To share a report on an open PR, choose one of these commands.

| Command | Effect |
| --- | --- |
| `impact pr 123 --post` | Create or update one report comment under your account with Mermaid diagrams. |
| `impact pr 123 --post --images` | Include PNGs. Public repositories use an `impact-assets` branch. Private repositories use attachments when available, with Mermaid fallback. |
| `impact pr 123 --write` | Save a local `pr.md` draft for the PR description. |
| `impact pr 123 --write --post` | Update the generated section of the description as the PR author. |

For automation in your own repository, follow the [GitHub Actions setup and permissions guide](examples/README.md). The [workflow template](examples/pr-impact.yml) publishes the impact report. The offline board stays local.

## Quality drift on Impact PRs

GitHub Actions maintains a separate [quality comment on each Impact PR](https://github.com/cemergin/impact-cli/pull/5#issuecomment-7820452332). It reports production churn, erosion, verbosity, per-function CRAP1 scores, and up to five sampled mutations. These measurements are advisory.

![Quality drift on PR 5 shows erosion falling from 67.24% to 53.22%, rising CRAP1 for analyze, and all five sampled mutations caught by tests.](docs/images/quality.png)

On [PR #5](https://github.com/cemergin/impact-cli/pull/5), the tests caught all five sampled mutations, while the CRAP1 score for `analyze` rose from 37.59 to 45.26. Expand **Quality drift** and click the function to inspect the change.

To add scores to a local board, download and extract **impact-review** from the matching **Quality drift** workflow run. Pass its `quality.json` to `impact pr 123 --quality /path/to/quality.json --open`. Both commits must match. [Measuring quality locally](CONTRIBUTING.md#quality-drift-on-pull-requests) runs project tests, so use a trusted checkout. Ordinary analysis never runs them.

## Find and reuse reports

Impact saves reports under `$(git rev-parse --absolute-git-dir)/impact`. Local edits use `working/`, commit comparisons use the short head SHA, and PRs use `pr-123/`. Choose a different directory with `--out`.

**Keep the board private when reviewing private code.** It embeds the repository-wide class index for both snapshots, diffs, intervening lines, and short source excerpts from callers, including unchanged files. These previews stay out of the JSON and shared Markdown. Keep the PNG files beside it for offline downloads.

| File | Contents |
| --- | --- |
| `board.html` | Interactive offline review |
| `impact.json` | Full comparison, paths, and analysis gaps |
| `before.mmd` and `after.mmd` | Editable Mermaid graphs |
| `before.png` and `after.png` | Shareable graph overviews |
| `comment.md` | GitHub comment preview with source links |

Repeat the same command to reuse an unchanged report. PRs still check the current revisions on GitHub. Add `--refresh` to rebuild, or run `impact watch --interval 2 --open` and refresh the browser after edits.

<details>
<summary>More commands and cache behavior</summary>

```sh
impact analyze --depth 5
impact diff --base HEAD~1 --head HEAD --json
impact analyze --history-commits 200 --max-risk 70 --fail-on-new-cycle
impact certify
impact query brief --budget 1000
impact query tests --cmd
impact check --dry-run
impact wiki --out docs/architecture.md
```

The default incoming call depth is 20. PRs scan up to 200 recent commits unless you pass `--no-history`. Local history is opt-in. Review suggested commands before running `impact check`, which executes project code.

A repository-local SQLite store reuses parsed facts by parser version, path, and Git blob ID. A separate cache validates report inputs and outputs. Removing the checksum record under `$XDG_CACHE_HOME/impact-cli` or a graph output triggers a rebuild. The default cache parent is `~/Library/Caches` on macOS and `~/.cache` elsewhere.

</details>

## Language coverage

| Source | Examples of recognized relationships |
| --- | --- |
| TypeScript and JavaScript, including TSX and JSX | ES imports, barrel re-exports, tsconfig aliases, CommonJS bindings, typed constructor parameters, Express routes, Nest decorators |
| Kotlin and Kotlin scripts | Package and import aliases, typed receivers, Spring mappings, scheduled methods, some SQS queue conventions |
| Python | Absolute and relative imports, annotated receivers, instance methods, FastAPI and Flask route decorators |

Static paths show where a change **could** matter. Dynamic dispatch, generated code, dependency injection, and nonliteral routes can hide connections. Check parse issues, unmatched calls, depth limits, and unmapped files. See [how analysis works](docs/analysis.md) and [how Impact records provenance](docs/provenance.md).

[Contributing](CONTRIBUTING.md) · [Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md)

## License

Impact is source-available under the [Impact Community License](LICENSE). Personal use, internal company use, noncommercial sharing, and modifications are free. Commercial redistribution and commercial hosting require a separate paid license. You can share the reports you generate, including for work.

For commercial licensing, [open a licensing inquiry](https://github.com/cemergin/impact-cli/issues/new?title=Commercial%20licensing%20inquiry). Keep private details out of public issues.
