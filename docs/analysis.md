# How a report is built

## Inputs and reproducibility

`impact analyze` uses HEAD and the working tree by default. The latter includes tracked modifications and nonignored untracked files. With `--head`, both sides are exact commits. `impact pr` reads the base and head SHAs from GitHub and compares their merge base to the PR head, ignoring local edits. Missing commits may be fetched from origin. A shallow clone can require additional history.

For reproducible comparisons use immutable SHAs, the same depth, pinned dependencies and the same Python version. JSON uses sorted keys and stable iteration, repository-relative paths and no generation timestamps. Local verification receipts include run times and random IDs, so compare like-for-like evidence. PNGs use the host's fonts, so different systems can rasterize text differently. The graph is the source of the report.

## Extraction and comparison

1. Read regular files from Git objects. Parse common source extensions using Tree-sitter for JavaScript, TypeScript and Kotlin, and Python's standard AST. Skip dependency and generated directories such as `node_modules`, `vendor`, `dist` and `.next`. Folders named `build`, `coverage` or `target` are read, because Git already leaves out ignored output. If yours commits generated files there, list them under `ignore`.
2. Identify a symbol by relative file path, enclosing class and name, plus parameter types for Kotlin overloads and a suffix for repeated keys. Python fingerprints use AST content. Other adapters hash syntax tokens, skipping comments and formatting between tokens. Separate body and signature hashes identify structural changes.
3. Resolve a call when one candidate remains under local, import, package or receiver rules. Recognize selected literal HTTP bindings, scheduled annotations and queue conventions. A unique matching message and listener can connect a send to a worker. These conventions can collide. A matching method name anywhere in the repository is insufficient.
4. Mark new and missing keys `added` and `removed`. Mark changed fingerprints or route names `edited`. Mark otherwise unchanged callers `relinked` when the resolved set of targets or resolution kinds differs. A lost target can reflect a resolution gap. Compare outgoing sets before restricting the graph to the review scope.
5. Traverse incoming edges separately in each revision, starting from all its changed symbols. Breadth-first search terminates on cycles and records one deterministic shortest path per entry. Default depth is 20. Test callers are recorded separately and stop expansion. A changed test may itself be a seed.
6. Keep all resolved edges between visited symbols. The board can explore this subgraph. The overview shows up to ten bindings, or up to ten changed symbols grouped by file when no entry is found. Dashed arrows compress intermediate calls. The comment deduplicates bindings by kind and name, and compares the two projections before embedding graphs.

## Reading schema 2

| Field | Meaning |
| --- | --- |
| `base`, `head`, `depth` | Compared revisions and traversal bound. A working snapshot uses the label `working tree`. |
| `changed_files`, `changes`, `call_deltas` | File differences, symbol classifications and lost or gained pairs of target ID and resolution kind for existing symbols. |
| `before`, `after` | Independent graph slices. No path joins an old edge to a new edge. |
| `nodes`, `edges` | Symbol metadata keyed by ID, and arrays of caller ID, target ID, one-based call line and resolution kind. |
| `direct_calls`, `call_targets` | All resolved direct targets of changed methods, with metadata for callees outside the reverse slice. These extra callees do not expand the blast radius. |
| `definitions`, `references` | Per revision, declaration spans by path and line, and resolved incoming sites by method ID for declarations in changed files. Spans use zero-based UTF-8 byte offsets with exclusive ends. Sites include caller ID, file, label, one-based line, resolution kind, and test status. |
| `type_graph` | Type changes by declaration ID and separate `before` and `after` maps with nodes and edges. |
| `indirect_calls` | Maps a former direct target to one intermediate method that still reaches it in the proposed graph. This does not prove behavioral equivalence. |
| `entries` | Binding kind, display name, source line and an ordered path of IDs from handler to change. |
| `tests`, `test_callers`, `frontier` | Candidate test caller IDs, tests grouped by their direct callee and the number of callers excluded by the depth bound. No test has been executed. |
| `gap_counts`, `nodes[id].gaps` | Unresolved call counts by category and individual triples of category, one-based line and target. An expression with no simple name is represented by `<expression>`. |
| `file_notes` | What changed outside methods in each file: named constants, fields and types, imports, setup code, comments only, or the kind of file when Impact does not parse it. |
| `parse_issues`, `unresolved`, `unmapped` | Files with parser issues, unmatched or external calls in a slice, and changed files with no mapped symbol change. Partial parse results can still contribute edges. |

### Type relationships

The index compares a declaration's normalized body and header at the same file path and nested name. Edits inside a class can also mark its enclosing class as modified. A rename or move produces a removal and an addition. Types are separate from call edges, risk scores and method-oriented `unmapped` counts.

The adapters recognize Python classes (including dataclasses, protocols and typed dictionaries), JavaScript classes, TypeScript classes, interfaces, enums and aliases, and Kotlin classes, objects, interfaces, enums and aliases. Edges are arrays of source ID, destination ID, relation and one-based source line. They record inheritance, implementation, annotations, construction, nesting and selected Kotlin member accesses. A reference inside a method belongs to its enclosing type. Elsewhere the source can be a function or file marked with `usage:`.

For each changed type, each revision keeps up to two incoming and two outgoing steps, including paths through unchanged types. For example, if `A → B → C → D → E` and only `C` changes, all five appear. A different type that also points to `D` is outside that path. The board groups shared neighbors, suppresses cycles back to the center and shows a type at its nearest level on each side. Expanding a direct column reveals paths through those additional cards. Re-centering on an unchanged type explores only the retained edges. Resolution uses local declarations, explicit imports and Kotlin packages. Ambiguous destinations are skipped. Dynamic factories, shadowing, re-exports, duplicate declarations and complex generic expressions can cause missing or imprecise links. These are static source relationships and do not imply runtime dispatch.

The caller picker uses each revision's full reverse index, independently of graph depth. After diffs receive priority, the board can include up to five lines per site or declaration from either snapshot, subject to the preview budget. Files over 2 MB and binary content are skipped. Only the HTML embeds this source.

### Change map

The HTML includes an additional index of all named declarations recognized by the type adapters. It uses shared node IDs and records line numbers for each revision separately. The browser reads this index when Change map opens. It can increase the board size on large repositories. The full index stays out of the JSON, prompts and PR comment. It does not change call reachability or risk.

Arrows run from the declaring type to its target. A dashed hollow triangle means implements, a solid hollow triangle means extends, and a solid green arrow means a typed field. Dashed dependencies include type uses, construction and member access. Dotted edges show nesting. This is a UML-style code view. It cannot infer a database schema from field names.

Entity recognition uses explicit `@Entity` annotations or decorators and Python classes with an explicit `__tablename__` assignment. Kotlin and TypeScript fields annotated with `OneToOne`, `OneToMany`, `ManyToOne` or `ManyToMany` carry the declared cardinality when their target resolves. No database connection or schema introspection is involved. A bare ID, dynamic association or unresolved external model does not establish a relation.

**PR changes** also has a card for each file with changed functions outside a type. Pink arrows show resolved calls between changed code. A type whose method bodies changed counts as modified on this map even if its declaration did not change.

Views above 100 declarations initially group by folder or name range. Group arrows aggregate references across the visible groups. On large expanded canvases, the overview simplifies long links until a card is selected. Search and the details list provide keyboard access. Dragged positions last until the view is rebuilt.

### Logic of a changed function

For each changed production function in Kotlin, TypeScript and JavaScript, the board lists checks, calls, exits, loops and writes to existing variables or properties in source order. Steps inside a branch, loop or lambda are indented. Both versions are read from their own revision, then aligned. A step is `edited` when the same kind of step has similar text, or the same call has other arguments. `moved` means the same text appears at another place in the order. An exit only matches an exit under the same check.

A function that was renamed and edited counts as one removed and one added function. The board still compares the two when they are in the same class and file, end on the same unchanged line, and the first line was rewritten. It names the removed function under the steps.

This describes source text, not behavior. Two checks that mean the same but are written differently show as edited or as removed and added. Renaming a loop variable shows as edited. Collection helpers without arguments and constructors are left out, as are new local values that call nothing, so check the diff for those. Kotlin functions declared inside an object literal appear as `not read`, and a function declared inside another function takes one line. If the parser finds a syntax error in the function, the board says that it could not read it. Python has no Logic view yet.

In TypeScript and JavaScript, `a && b()`, `a || b()`, `a ?? b()` and `a ? b() : c()` read as checks when a side calls or renders something. Rendered JSX elements are steps, nested as in the source, so a condition around an element shows up like one around a call. Callbacks passed to a hook or call are indented under it. A named function inside a component takes one line and has its own entry in the review.

For each call on an entry path, the board also lists what decides whether that call is reached inside its own function: earlier checks that exit, and the branches, loops and lambdas around it. A call inside a condition is listed without the parts of that condition before it. Failed `require` and `check` calls count as exits. This is a reading of one function at a time. It does not combine conditions across functions, and a removed check may still exist elsewhere. When a function calls the same target more than once, only the first call is described. When the call cannot be located, the checks read as unknown. Links from a method to its overrides are not calls and carry no checks.

The steps quote source, so they are saved only in the HTML. They stay out of the JSON, prompts and PR comment, and do not affect risk. [`impact query logic`](queries.md) and the MCP `logic` tool read them from the board on request.

### Possible links

A call to an interface or an overridable method can run any implementation. Impact links the declared method to each production method that overrides it, with the resolution kind `possible`. Reach through such a link reads **may reach** and adds half as much to the risk score. An entry has `possible: true` when every path to a change within the depth limit needs one. Overrides declared in tests are skipped.

For Kotlin, Impact reads declared parameter, property, receiver and return types to follow `a.b().c()` and extension functions. Inferred types, generics and lambda parameters are not followed, and a local without a declared type hides a property with the same name. An extension on an unknown receiver links only when it is imported or in the same file, and never for names common in the standard library, such as `count`.

### Reading unresolved calls

Start with **ambiguous** calls that have multiple candidates and **internal** misses with a local receiver, relative import or known project module. **Dynamic** covers callbacks and complex expressions such as chained calls. **External or builtin** identifies recognized standard-library imports and builtins. **Unknown** includes receivers whose origin cannot be established. These are hints for review. They do not establish whether a call succeeds at runtime.

For Python, the index recognizes the repository root and top-level `src/` and `lib/` directories. Duplicate matches remain ambiguous. Module and domain labels use path conventions. Reflection, implicit framework wiring and higher-order calls can leave gaps beyond the reported counters. An empty slice means the analyzer found no path under its current rules.

## Structural changes and scope

`changes` retains the coarse added, removed, edited or relinked status for each key so each side stays navigable. `change_details` adds body, signature, signature+body, route and move information. Unique bodies with at least ten tokens or Python AST nodes can pair a deleted symbol with an addition under the same name elsewhere, or a new name in the same file and owner. Check `moved_from` on the destination. The old key remains visible in Before. Do not add these counts to the coarse totals.

**Where to start** uses `reading_order` in the board, PR comment, and review prompt. It ranks production symbols in the proposed revision first, then removed symbols. Each group sorts by descending risk, changed outgoing links, and distinct incoming callers, with the symbol key as a stable final tie-breaker. The call map still shows dependency paths.

| Risk signal | Points |
| --- | --- |
| Reachable entry bindings and additional modules | 10 per binding up to 40, plus 10 per additional module up to 30 |
| Contract change | 20 for an edited signature or route, a rename, a removal, or a new entry binding. A new helper alone earns no contract points. |
| No mapped test caller | 10, or 5 when a test reaches the change only through a `possible` link. `possible_test` is then true. |
| `fan_in` | 2 per distinct direct production caller up to 10. Excludes self-calls and uses the full index, independent of display depth. |
| `call_delta_count` | 2 per gained or lost outgoing link for existing symbols, 1 per outgoing link on an added or removed symbol, up to 10. Multiple sites with the same target and resolution kind count once. |

The board, PR comment and copied prompts show these signals in words, such as `contract changed · reaches 2 routes · no test found`. `change_details` lists them as `reasons`. The number sets the reading order and drives `--max-risk`.

The score is capped at 100. Tests score zero. The report uses the highest individual score, including removals. Candidate test links describe static reachability. `impact check` is a separate execution step.

For JavaScript and TypeScript, an inline arrow assigned to a recognized DOM event property such as `button.onclick` inside an indexed function contributes its calls and line locations to that function. The same applies to functions written as object values inside an indexed function, such as `useQuery({ queryFn: () => load() })` or `return { submit: () => save() }`. This represents possible behavior after the event fires or the callback runs. Top-level handlers, named declarations, and unrelated properties retain their own symbols.

File locations also define entry points. Files under an `app` folder that contains a `_layout` file are Expo Router screens. In Next.js, `page`, `layout` and `route` files under `app` count, as do files under `pages` beside a `next.config` file. Default exports wrapped in a call, such as `export default memo(Page)`, are not recognized.

In JavaScript and TypeScript, `<Pill/>` links the enclosing function to `Pill` with the kind `component`. A function named in call arguments, an object value or a JSX attribute gets a `reference` link, because it can run later. Locals and parameters that reuse the name are skipped. Unresolved components and names are not counted as gaps, since most belong to libraries.

In JavaScript and TypeScript test files, callbacks passed to `test`, `it`, `specify` and setup hooks such as `beforeEach` become test symbols, including forms like `it.only` and `test.each(rows)`. Their names join the enclosing `describe` titles with `>`, with `#`, dots and backticks replaced by spaces. Calls made directly in a `describe` body and renamed test functions, such as the result of `test.extend`, are not linked.

`new_module_edges` gives the source and target modules and sites, including one-based lines. `new_cycles` lists newly observed production strongly connected components of size greater than one that touch a changed symbol. Boundary checks report forbidden new module pairs or existing pairs with an edited caller. Cycles, module dependencies and boundaries are computed on the full resolved production graphs before the display depth limit. The map caps layout at 700 cards and 2,000 connections and reports omissions. Inline previews cover supported UTF-8 source up to 2 MB per file and 8 MB of patches per report. Code stays in the HTML. The JSON includes hunk locations, fingerprints and conditional hints.

## Configure the repository

Add a root `.impact.toml` to customize either snapshot. The CLI reads settings from that snapshot, including local changes in working-tree mode. The first matching label wins. Globs use Python fnmatch semantics on repository-relative paths. Patterns can match across slashes.

```toml
ignore = ["generated/*"]
source_roots = ["backend"]

[modules]
ui = ["web/*", "frontend/*"]
db = "storage/*"

[domains]
orders = "backend/orders/*"

[presets]
routes = true
jobs = true
queues = true
screens = true

[queue]
base = "TaskQueue"
constant = "QUEUE_NAME"
listener = "SqsListener"
send_methods = ["send", "sendAfterCommit", "sendWithDeduplicationId"]
message_suffix = "Message"

[[rules]]
from = "ui"
forbid = ["db"]
```

`impact analyze --max-entries 8 --max-modules 4 --max-risk 70 --fail-on-new-cycle --fail-on-boundary-violation` enables explicit gates. The entry limit counts proposed bindings and the module limit counts distinct production modules across both slices. Exceeding a limit or violating an enabled rule returns 1. Otherwise a changed-file parse issue or cut caller frontier returns 2 when gates were requested. A passing comparison returns 0. Unmapped files and dynamic calls still require review.

Add `--require-method-mapping` to return 2 when a changed file with a supported source path has no mapped function or method change. This includes type edits, standalone constants, tests, comments and formatting. A policy violation still takes precedence and returns 1. The check is file-level. A method change in the same file can hide an unrelated constant edit. The flag leaves risk scoring unchanged.

## Resolution inputs

The JS and TS resolver follows named and star barrel re-exports up to 24 steps, breaking loops and leaving conflicting definitions ambiguous. It uses a nearest tsconfig or jsconfig with literal `baseUrl` and `paths`. Inherited project configurations and all package export conditions are outside the current resolver.

Install the optional `scip` extra and run `impact analyze --scip index.scip` with a prebuilt index of the proposed revision. The [SCIP schema](https://github.com/scip-code/scip/blob/main/scip.proto) represents definitions and references. The importer matches them to unresolved AST calls by path, line and symbol name. It skips duplicate same-name calls on one line and ambiguous targets. The parallel `edge_sources` array distinguishes AST and SCIP evidence. An incorrect or stale index can produce incorrect links. The CLI cannot verify the index revision. By default only the proposed graph receives compiler evidence, so added resolution can itself produce a relink or architecture alert.

For paired comparisons, generate indexes separately for the exact base and head, using matching indexer settings. Run `impact analyze --base BASE --head HEAD --base-scip before.scip --scip after.scip`. For PRs the baseline is the merge base. A PR review with `--since` can involve a third revision and cannot use paired indexes. Each graph resolves its own calls before comparison. Both index contents participate in cache invalidation. The report's `scip_calls` counts enriched calls across each full index, with null for an absent baseline index. Uneven index coverage can still change the graph. Verify findings in source.

The parser cache is worktree-local. Each queue convention has its own cache identity. The graph database stores parsed units, comparison edges and optional redacted evidence. A cache miss rebuilds the graph from reusable facts. The report cache separately verifies the saved files against their hashes. Private paths, code fragments, test commands and repository details can be sensitive. Keep the Git directory and any custom exports private.

## Folder and module evidence

The **Files** tree includes every changed path, including deleted files and files without mapped symbols. A file with no source preview still has a path. The saved directory summary prioritizes changes and reachable symbols, collapses single-child directories, and caps the tree at 120 nodes. Omitted child counts describe the pruned siblings. Each revision uses its own Git paths and configuration.

**Modules** uses explicit module rules first, followed by the nearest nested package or build manifest. It recognizes package.json, pyproject.toml, Gradle, Maven, Cargo and Go manifest names without running those tools. At the root, Gradle and Maven projects retain their build boundary. Source packages, immediate subpackages and top-level folders provide fallback groups. The graph aggregates resolved production calls across each revision, with test callers excluded. A new group or link can reflect a manifest or grouping change. Existing CI boundary rules keep their original module IDs.

Scope counts changed production files across both revisions, including files without a mapped method. The report distinguishes one folder, multiple folders in one group, multiple groups, and no production code changes. The board links calls using parser offsets and a resolved changed destination. Removed lines use the baseline, added and context lines use the proposed revision. Unresolved expressions have no link.

Each module has a code, tests or support role. Production links count all resolved calls in that snapshot. Each link includes at most 20 call sites, prioritizing rule violations and changed endpoints before sorting by caller, callee, line and resolution kind. The changed-call count measures sites involving a changed symbol, including calls that already existed. Static test-to-production links live in a separate list. Candidate test counts follow incoming paths from changed symbols within the report depth. Neither signal measures runtime coverage.
