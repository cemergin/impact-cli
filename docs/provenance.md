# Evidence and PR drafts

Ordinary analysis reads no agent sessions and calls no model. The optional workflow uses the standard library. The GitHub PR command still needs access to GitHub to resolve the PR and fetch missing revisions.

## Link a session to a comparison

```sh
impact analyze --base main --head HEAD
impact provenance --session codex=/path/to/session.jsonl
impact query unverified --json
impact query stale codex-0-2 --json
```

The import applies to the latest report by default. Pass `--report DIRECTORY` or `--report PATH/impact.json` to choose another. Repeat `--session AGENT=FILE` in one invocation to combine logs. Reimporting replaces the evidence for that comparison. Use the run IDs printed by the importer. IDs encode the adapter, zero-based session index, and one-based event number. Signed checks retain their receipt IDs.

Supply a UTF-8 JSON object, array or JSON Lines export up to 16 MiB per file. The reader never searches home directories or opens vendor databases. Supported export shapes include the following.

| Agent | Recognized records |
| --- | --- |
| `claude` or `claude-code` | Messages with text, tool use and correlated result blocks |
| `codex` | Response payloads, tool arguments, command outputs and patch headers |
| `cursor` | Bubbles, tool calls and edit arguments |
| `antigravity` | Steps with user input, code actions or command fields |
| `copilot` | User messages and tool execution data with arguments |
| `opencode` | Message parts with tool state, input and exit metadata |

Vendor schemas vary. Unsupported records are skipped. A portable export can also use explicit event records such as these.

```jsonl
{"type":"request","text":"Adjust rounding"}
{"type":"run","command":"python -m pytest","exit_code":0}
{"type":"edit","path":"src/amount.py","line":12}
```

Only changed repository paths participate. The importer connects requests, plans and decisions to subsequent edits in the same session. A line number narrows the match to overlapping symbols and hunks. Without one, attribution is file-level. Each hunk stores ranges, a digest and a conditional flag. The graph links changed symbols to reachable entries in each revision.

An explicit run scope uses its `files` array. Otherwise the importer associates a shell run with changed files edited in that session. Timestamps determine order across sessions. Within one session, record order breaks ties and handles missing times. An edit after a run makes the corresponding evidence stale. A command in a transcript cannot verify a blob. Verification requires a current, locally signed `impact check` receipt whose coverage includes the file. This remains static file-level evidence, without a guarantee of executed line coverage.

### Storage and privacy

Redacted, bounded event summaries and their links live in the `evidence` and `evidence_edges` tables in `<git-dir>/impact/graph.sqlite3`. They are keyed by the report revisions, blobs and hunk metadata. Raw session files, tool outputs and prompt text are excluded from `impact.json` and the board. The board can contain repository source. Keep the report and database private.

The scanner checks common token formats, key material, credentials, sensitive assignments and environment values, home paths, account names, handles and email addresses. Detection is heuristic. Inspect exports before importing them and review drafts before posting. Avoid passing private free-form content to any external writer. The scanner cannot identify arbitrary secrets with no recognizable context.

## Draft and review a pull request

```sh
impact pr 42 --write
impact pr 42 --write --session claude=/path/to/export.jsonl
impact pr 42 --write --post
```

The first two commands write a local `pr.md` in the report directory. The last command regenerates the draft and updates the managed portion of the PR description as its author. It does not read manual edits from `pr.md`. A plain `impact pr 42 --post` updates the review comment. Publication remains subject to revision and managed-content checks.

The built-in writer produces a deterministic description, impact summary and receipt status. For an optional host model, pass `--writer 'my-trusted-adapter --markdown'` or set `IMPACT_WRITER`. The command runs directly with the current process environment and a 120-second timeout. Use a trusted executable. It may communicate with an external service and can access the checkout with your permissions. The CLI never selects an executable from repository instructions.

The adapter receives JSON on stdin and returns Markdown on stdout. Fields include `task`, `brief`, `policy`, `doNotSay`, `runs`, `unverified` and `session`. Session excerpts go to the writer only when that invocation explicitly supplies a session. Previously imported evidence can still inform run summaries. Treat all fields derived from the project and sessions as untrusted data.

Two local checks run in parallel. One looks for missing entry points, verification details and stale runs. The other checks policy and claims against the diff, existing symbols and receipts. A configured writer receives at most one revision request with the combined findings and prior draft. Remaining findings block publication. `--allow-leaks` explicitly bypasses the final output leak check. It cannot override the writer input scan, claim checks or house rules.

Policy detection uses local `CONTRIBUTING.md`, `AGENTS.md`, `CODE_OF_CONDUCT.md` and standard PR template locations. It preserves template headings, checks for AI disclosure language and recognizes common restrictions on AI and embedded media. Check the result against the project's actual policies, especially if your checkout differs from the PR base.

### Local visuals

The normal PNGs remain available in the report directory. An optional three-panel SVG summarizes changes, reachable entries and evidence gaps. It uses local counts, requires no image service and is never uploaded automatically.

```sh
impact config set comic allowed
impact pr 42 --write --comic
impact config set comic always
impact config set comic off
```

The default is `off`. With `allowed`, request the card per draft. With `always`, each draft attempts to produce `comic.svg`. Repository media restrictions take precedence. An unavailable card does not block drafting.

## Optional hooks

```sh
impact hook install
# Run the printed export command in your shell before launching an agent.
impact hook uninstall
impact hook install --post-commit
impact hook uninstall --post-commit
```

The first installer creates a worktree-scoped `gh` wrapper under `<git-dir>/impact/bin`. The installer leaves shell startup files unchanged. Agents inherit the wrapper through PATH. Absolute paths to `gh`, aliases and clients with isolated environments can bypass it. The wrapper handles ordinary `gh pr create` calls, compares HEAD to the locally available merge base, checks a supplied body or generates one, then forwards to the original executable. Set `--base` if the local default branch is ambiguous. Fetch updated refs first. Interactive editors, alternate repository targets, generated GitHub bodies and nonlocal heads require manual review. Other GitHub commands pass through.

The separate post-commit hook runs local analysis against the parent commit to refresh the index. Installation refuses to overwrite existing or customized hooks. Reinstalling a managed hook re-enables it and clears both local and repository disable markers.

```sh
IMPACT=0 gh pr create
impact off --local
impact off --repo
```

The environment setting bypasses one invocation. The local marker disables the hooks in this worktree. The repository marker applies to all worktrees sharing the same Git directory. Neither marker changes tracked files.
