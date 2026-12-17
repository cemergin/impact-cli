# How a report is built

## Inputs and reproducibility

`impact analyze` uses HEAD and the working tree by default. The latter includes tracked modifications and nonignored untracked files. With `--head`, both sides are exact commits. `impact pr` reads the base and head SHAs from GitHub and compares their merge base to the PR head, ignoring local edits. Missing commits may be fetched from origin. A shallow clone can require additional history.

For reproducible comparisons use immutable SHAs, the same depth, pinned dependencies and the same Python version. JSON uses sorted keys and stable iteration, repository-relative paths and no timestamps. PNGs use the host's fonts, so different systems can rasterize text differently. The graph is the source of the report.

## Extraction and comparison

1. Read regular files from Git objects. Parse common source extensions using Tree-sitter for JavaScript, TypeScript and Kotlin, and Python's standard AST. Skip common generated, dependency and build directories.
2. Identify a symbol by relative file path, enclosing class and name, plus parameter types for Kotlin and a suffix for repeated keys. Moves, renames and Kotlin signature changes can appear as removal and addition. Python fingerprints use AST content. Other adapters fingerprint declaration text, so formatting can cause edits.
3. Resolve a call when one candidate remains under local, import, package or receiver rules. Recognize selected literal HTTP bindings, scheduled annotations and queue conventions. A unique matching message and listener can connect a send to a worker. These conventions can collide. A matching method name anywhere in the repository is insufficient.
4. Mark new and missing keys `added` and `removed`. Mark changed fingerprints or route names `edited`. Mark otherwise unchanged callers `relinked` when the resolved set of targets or resolution kinds differs. A lost target can reflect a resolution gap. Compare outgoing sets before restricting the graph to the review scope.
5. Traverse incoming edges separately in each revision, starting from all its changed symbols. Breadth-first search terminates on cycles and records one deterministic shortest path per entry. Default depth is 20. Test callers are recorded separately and stop expansion. A changed test may itself be a seed.
6. Keep all resolved edges between visited symbols. The board can explore this subgraph. The overview shows up to ten bindings, or up to ten changed symbols grouped by file when no entry is found. Dashed arrows compress intermediate calls. The comment deduplicates bindings by kind and name, and compares the two projections before embedding graphs.

## Reading schema 1

| Field | Meaning |
| --- | --- |
| `base`, `head`, `depth` | Compared revisions and traversal bound. A working snapshot uses the label `working tree`. |
| `changed_files`, `changes`, `call_deltas` | File differences, symbol classifications and lost or gained pairs of target ID and resolution kind for existing symbols. |
| `before`, `after` | Independent graph slices. No path joins an old edge to a new edge. |
| `nodes`, `edges` | Symbol metadata keyed by ID, and arrays of caller ID, target ID, one-based call line and resolution kind. |
| `entries` | Binding kind, display name, source line and an ordered path of IDs from handler to change. |
| `tests`, `frontier` | Candidate test caller IDs and the count of callers excluded by the depth bound. No test has been executed. |
| `parse_issues`, `unresolved`, `unmapped` | Files with parser issues, unmatched or external calls in a slice, and changed files with no mapped symbol change. Partial parse results can still contribute edges. |

Module and domain labels are path conventions, not an evaluation of build manifests. Reflection, unrecognized expressions, implicit framework wiring and higher-order calls can leave gaps beyond the reported counters. An empty slice means the analyzer found no path under its current rules.
