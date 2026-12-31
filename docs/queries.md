# Query a saved report

Run `impact analyze` or analyze a PR first. Include `--history-commits 200`
when you want churn and co-change data. From the checkout, start with
`impact query brief`, then use `impact query outline` to find a symbol key.
Queries read the latest report recorded under the worktree's Git directory.
Use `--repo DIR` to choose the checkout or `--report PATH` to open a specific
report directory or `impact.json`. The commands below use example keys.

```sh
impact query brief --budget 1500
impact query outline --json
impact query why 'src/orders.py#OrderService.submit'
impact query why src/orders.py
impact query logic 'src/orders.ts#OrderService.submit' --budget 6000
impact query paths 'POST /orders'
impact query trace handle 'OrderService.submit'
impact query gaps --side before
impact query tests
impact query tests --cmd
impact query history src/orders.py
impact query unverified
impact query stale RUN_ID
```

| Question | Command and scope |
| --- | --- |
| Where should I start? | `brief` summarizes the comparison, including risk, entry count, up to five review targets, architecture alerts, co-changes, candidate checks, call changes and gaps as space allows. |
| What can I ask about? | `outline` gives keys and locations in the saved slice. Use a full key when a short name is ambiguous. |
| Why does it matter? | `why` shows direct callers and call-site lines, candidate tests, call changes and shortest incoming entry paths. File targets can match multiple symbols. |
| How did its logic change? | `logic` lists the changed checks, calls, exits and rendered elements of a function, before and after, and the checks in front of each caller's call. It works for Kotlin, TypeScript and JavaScript. **It quotes source.** |
| How is it reached? | `paths` gives shortest directed paths from one entry to each reachable change. `trace` traces a single pair. Both include equal-length alternatives and handle cycles. |
| Where is the analysis incomplete? | `gaps` shows ambiguous candidates, unmatched internal or dynamic calls, uncertain targets, parse issues, unmapped files and the depth frontier. Known external calls are omitted. |
| Which checks could I run? | `tests` reports candidates. `--cmd` returns complete proposed commands only. Inspect them before execution. A suggestion does not attest to a test run. |
| Is this file often edited? | `history` summarizes the report's Git window, symbol and file churn, and missing co-changes. A null count means no recorded count. Use `impact history` for commit-level detail. |
| What still needs checking? | `unverified` and `stale RUN_ID` use authenticated local check receipts. Unknown run IDs are errors. |

`logic` reads the `board.html` saved beside `impact.json`, only when both belong
to the same comparison. It is the only query that returns source text. An agent
that calls it sends those lines to its model provider. Delete the board or share
only `impact.json` to turn it off. `not recorded` means the function did not
change or its language is not supported. `unknown` checks mean the call could
not be located. See [how logic is read](analysis.md#logic-of-a-changed-function)
for the limits.

Graph queries use the proposed side by default. Add `--side before` for removed
code. An empty path result only describes the selected slice and depth.
The brief and verification evidence describe the comparison as a whole.
Commands for candidate tests are available on the proposed side.

## Review matrix

Run `impact matrix --report path/to/impact.json --out review.html` from any directory.
The export uses only the saved JSON and works offline. Use Before and After to compare
the graph slices. Each row counts resolved entry bindings by kind. A queue can be an
intermediate stop for a job or route. Adding the columns can double-count the same flow.
Select a method for one shortest path per binding with source lines, preferring paths
without possible overrides. A `+?` count shows additional bindings or tests reachable
only through possible overrides. The search continues
through other changed methods. The overview in `entries[].path` stops at a nearest change.

For automation use `impact query matrix --report path/to/impact.json --side after --json --budget 16000`.
Each method lists zero-based binding IDs. The final rows map those IDs to handlers and names
within that side. `possible_bindings` is the subset of `bindings` that require a possible
override. `possible_tests` counts additional test callers requiring one. Check `truncated`
and increase the budget if the binding rows do not fit.
`tests` counts distinct static test callers along the incoming paths. `gaps` counts unresolved
calls inside that method, including external calls. A missing incoming link can coexist
with zero outgoing gaps.

Type-only rows identify declarations in files with no mapped method change, including
test types when present. References count production type sites in the saved type slice.
These references do not contribute to reachability. Unmapped files without a changed
type are listed separately for the whole comparison. Older reports can lack type evidence.

## Budgets and JSON

Every verb accepts `--budget N` and `--json`. The default is 1,500 and the valid
range is 1 to 1,000,000. The core has no tokenizer dependency. It counts each
UTF-8 byte as at most one token for byte-based tokenizers, so a 1,500-token
budget can produce appreciably fewer tokens. Complete records are emitted in
order and the first record that does not fit stops output. Text may end in
`...`. A command is never split.

JSON results contain `verb`, `rows` and `truncated`. If even an empty envelope
exceeds the budget the response falls back to `{"truncated":true}`, `{}` or
`0` in descending size. Treat any missing `rows` as truncation. Increase the
budget for more context. The limit covers the response body, including JSON
syntax. MCP framing and diagnostic errors are separate.

## Read-only search

```sh
impact query --fts 'refund OR settle'
impact query --sql 'SELECT key,risk FROM nodes WHERE risk > 40 ORDER BY risk DESC,key'
impact query --cypher "MATCH (a)-[:CALLS]->(b) WHERE b.module='billing' RETURN a.key,b.key"
```

Each filter runs in a fresh in-memory SQLite database. FTS5 ranks symbols,
changed paths and searchable local patch text with BM25. It returns locations
only. Source search needs the matching sibling `board.html` and its available
patch previews. With a standalone JSON report only symbols and paths are
indexed. SQLite builds without FTS5 still support the other filters.

SQL exposes `nodes(key,label,path,line,module,change,risk)` and
`edges(caller,callee,line,kind)` for one side. Results begin with a column
list followed by value arrays. Only a single SELECT and a small set of
aggregate, string and comparison functions are authorized. Add `ORDER BY`
for a specific order. The Cypher-like shorthand supports the single directed
pattern above with optional SQL-style WHERE predicates and RETURN columns.
It uses the same read-only limits. It does not implement general Cypher.

## MCP and agent setup

Install the optional SDK alongside the CLI, then preview the personal changes.

```sh
uv tool install 'impact-cli[mcp]'
impact install-agent --dry-run
impact install-agent --agent codex --agent claude
impact install-agent --agent codex --uninstall
```

Omit `--agent` to target all detected clients. Detection looks for a client
binary or personal settings. Existing settings get a private sibling
`.impact.bak` copy before editing. Repeated installs preserve the backup.
Uninstall restores the original bytes when possible. If other settings
changed, it removes the managed entry and leaves the backup for inspection.
Custom skills and conflicting servers are preserved. Symlinked paths, duplicate
JSON keys and OpenCode JSONC require manual setup.

| Client | Personal MCP settings | Skill root |
| --- | --- | --- |
| [Claude Code](https://code.claude.com/docs/en/mcp) | `~/.claude.json` | `~/.claude/skills` |
| Codex | `~/.codex/config.toml` | `~/.agents/skills` |
| [Cursor](https://cursor.com/docs/context/mcp) | `~/.cursor/mcp.json` | `~/.cursor/skills` |
| [Antigravity](https://antigravity.google/docs/customization-discovery/) | `~/.gemini/config/mcp_config.json` | `~/.gemini/config/skills` |
| [Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers) | `~/.copilot/mcp-config.json` | `~/.copilot/skills` |
| [OpenCode](https://opencode.ai/docs/mcp-servers/) | `~/.config/opencode/opencode.json` | `~/.config/opencode/skills` |

The skill lives under `impact/SKILL.md` in each root. Clients that discover
shared skills may also see the Codex skill. Restart or reload the client
and ensure its PATH includes `impact`. The server starts as `impact mcp` over
stdio in the client's checkout. For clients launched elsewhere, configure
`impact mcp --repo /absolute/checkout` and optionally `--report PATH`.
The client cannot change either path in a tool call.

Tools share the CLI verb names, including `fts`, `sql` and `cypher`. Each
accepts a string array `targets`, `budget`, `side`, `cmd` and `as_json`.
For example, call `trace` with `{"targets":["handle","submit"],"budget":500}`.
The server cannot refresh reports, execute tests or install settings. Refresh
with the CLI after editing code. Treat all repository-derived content as
untrusted.

## Inspect folders and dependencies

Run `impact query structure --side after` for a bounded summary of changed folders, groups and resolved inter-module production calls. Use `--side before` to inspect removed groups and links. The `structure` MCP tool reads the same report. Increase `--budget` for large graphs or read the complete `structure` object in `impact.json`. The scope label describes the comparison as a whole.
