# Changelog

Versions follow [Semantic Versioning](https://semver.org/). During 0.x, minor versions may change the CLI or report format. The JSON schema has its own integer version.

## Unreleased

### Added

- Read the logic of a changed Kotlin, TypeScript or JavaScript function in **Review**. Checks, calls, exits and rendered elements appear before and after, side by side or overlaid, with matching steps on one row. A function that was renamed and edited in place is compared with the one it replaced.
- Ask how a function's logic changed with `impact query logic` or the MCP `logic` tool. It reads the local board and is the only query that returns source text.
- Show the checks in front of each call on an entry path, before and after. A path opens by itself when one of its checks changed.

### Changed

- Open the board on **Change map**, formerly Class map. It now has a card for every file with changed functions, draws the calls between changes, and lists where to start reading.
- Follow Kotlin calls through extension functions, call chains and declared property and return types. Link interface and inherited methods to the methods that override them, marked `possible`. These links change risk scores and can affect `--max-risk`.
- Press `r` in Review to mark the file reviewed and open the next one. `j` and `k` move between changes. The address bar links to the current change.
- Say why a change ranks high, such as `contract changed · reaches 2 routes · no test found`, instead of showing `Risk 41/100`. The score still sets the order and drives `--max-risk`.

- Rank review targets by contract changes, reach, distinct callers, and changed calls. Newly added helpers no longer automatically count as contract changes. Existing `--max-risk` gates may see different scores.
- Group inline DOM event arrows with their enclosing functions. Keep their calls and line links.
- Choose Explain, Review, or Tests when copying a board prompt. Quality drift now explains how to read the metrics and shows CRAP1 to two decimal places.

- Reports now use schema 2 and default to the worktree’s Git directory under `impact/`. Existing reports are left in place. Use `impact ui` to reopen the latest board.
- Normalize syntax fingerprints and distinguish body, contract, route, move, rename and resolved-target changes. Unambiguous Kotlin symbols no longer include parameter types in their keys.

### Fixed

- Resolve nested Kotlin receivers through explicit outer-type imports and aliases. Skip known shadowing values.

- Link Kotlin calls written after `!` or `-`, such as `!user.isActive()`. They used to be dropped, so their callers were missing.

- Stop linking Kotlin calls on an untyped local, loop variable or lambda parameter to a class property with the same name.

- Read source in folders named `build`, `coverage` or `target`, such as `src/services/coverage/`. Impact used to skip them everywhere. To leave out committed build output, add its folder to `ignore`.

- Count callbacks written inside an object, such as `queryFn: () => load()`, as part of the function around them. They used to appear as separate methods with no callers.

- Link React components to the code that renders them, and functions to the code that passes them along, such as `rows.map(toOrder)` or `onPress={save}`.

- Count JavaScript and TypeScript test callbacks such as `it('adds tax', () => …)` and `beforeEach` as test callers. Risk scores drop for changes they cover, so `--max-risk` gates may see different scores. Stop suggesting test commands for helper files in test folders.

- Include direct callers in copied prompts, format test-boundary bullets consistently, and skip missing module endpoints in filtered reports.

- Inspect Python test declarations and imports to select a runner. Ignore fixture text and skip helper modules without tests.

- Follow Python imports from a top-level `src/` layout, dotted module imports, annotated bindings and module instances. Keep empty FastAPI paths under their router prefix.
- Prefer explicit instance fields over shadowing parameters. Read TypeScript parameter syntax directly, distinguish named exports from defaults, and extract Spring paths independently of annotation order.
- Handle comments from deleted accounts and provide a scoped Git credential helper for missing revisions in the example workflow.
- Keep direct entry arrows clear of caller cards and make every route on a handler searchable.

### Added

- Export a searchable offline review matrix with per-method paths, test callers and type-only changes. Query it from the CLI or MCP.
- Pair a baseline compiler index with `--scip` using `--base-scip`. Opt into inconclusive results for source files without mapped method changes with `--require-method-mapping`.

- Jump from Review to related maps, modules, code diffs and evidence tabs. Keep the selected class visible in large neighborhoods.

- Explore a draggable Change map with repository-wide search, shared interfaces, field references, annotated database associations and revision filters.

- Label edits outside methods in Files, such as `Changes MAX_PETS`, `Configuration` or `Comments or formatting only`. Comment-only files no longer count as files to inspect.

- List the Expo Router screens and Next.js pages, layouts and route handlers that a change can reach. Set `screens = false` under `[presets]` to turn off screens.

- Follow a method definition to a searchable list of callers from either revision and preview the exact source line, including calls in unchanged files.
- Explore changed classes, interfaces and data structures in the new Types view. Trace up to two levels of incoming and outgoing relationships, highlight paths and inspect their source lines.

- Attach revision-matched quality drift, CRAP1 and mutation evidence to the board and PR report. Run an advisory comparison and update a single score comment on Impact pull requests.

- Inspect module links, call sites, static test calls, key changes and folder totals. Navigate file diffs with the keyboard and keep the call map camera on resize.
- Copy offline Markdown prompts from the board or run `impact prompt`. Use `--json` for structured agent context without raw diffs. Shared PR summaries include a source-free prompt.

- Expand and collapse the lines between edits in the inline preview and full diff, with line numbers and syntax highlighting.
- Mark changed files as reviewed across the board and resume in the same browser. Each file resets independently when its diff changes.

- Explore changed folders, package dependencies and unmapped files in the board, the structure query and the wiki. Follow resolved calls to changed methods directly from highlighted diffs.

- Open a PR in a focused review showing the title, production and test changes, direct call additions and removals, entry paths and inline diffs. Keep revision switching in the full map. Identify former direct calls that now pass through a helper.
- Hide individual Call map levels and restore them without losing the current trace or filters.
- Explore a multi-level map with filtering, shortest-path tracing, risk-ranked reading order, test commands and offline Git hunks.
- Cache parsed facts in SQLite, watch local changes and compare PR passes. Export a Markdown map and inspect a structural diff or review certificate.
- Detect new dependencies, boundary violations, cycles and historical co-changes. Run targeted checks with authenticated receipts and configurable CI gates.
- Query saved reports, use the optional MCP server, set up agents and enrich unresolved calls using an optional SCIP index.
- Draft PR bodies with local evidence, policy and leak checks. The `gh` hook remains opt-in.
- Manage GitHub comment or body regions, preserve human edits and select private attachments or a Mermaid fallback.

- Reuse verified local and PR reports on unchanged runs, with `--refresh` to force reanalysis and `--open` to launch the correct HTML board.
- Keep the selected symbol across revisions when present. Show its lost and gained calls, candidate test names, and call-site file paths.
- Report unresolved calls by reason and source line, including chained calls previously dropped from the counts.
- Run Ruff lint and formatting checks in CI and use Node 24 compatible checkout and Python setup actions.

## [0.1.0](https://github.com/cemergin/impact-cli/tree/v0.1.0) — 2026-12-17

First standalone CLI release. Reports use schema 1.

### Added

- Compare a working tree, two Git commits, or the merge base and head of a GitHub pull request.
- Index functions and methods in TypeScript, JavaScript, Kotlin and Python without executing the target project.
- Trace incoming calls in separate baseline and proposed graphs. Record direct edits, additions, removals, relinked callers, target changes, test callers and candidate entry points.
- Explore an offline board with search, zoom, before and after views, call-site inspection and module labels.
- Generate JSON, Mermaid, PNG overviews and a Markdown review with links to the relevant revision.
- Preview a PR locally, update a marked GitHub comment, and optionally embed images stored on a separate branch.
- Provide a test workflow and a separate consumer workflow example for same-repository PRs.

### Known limitations

- Static resolution can miss calls and report paths that never execute. Framework and queue inference is heuristic. The overview samples up to ten entries per revision.
- PR reads were exercised against GitHub. Comment writes and image uploads were tested with simulated API responses. Live integration validation remains on the roadmap.
