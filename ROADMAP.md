# Goals and roadmap

## Goal

Help a reviewer answer three questions quickly.

1. Which functions changed, and which unchanged callers now resolve to different targets?
2. Which user-facing routes, scheduled jobs and workers might exercise those functions?
3. Which links deserve manual investigation because evidence is missing or ambiguous?

Keep local analysis usable without project setup or network access. Use traceable source locations for findings. Keep generated project data out of this repository. Treat the graph as review guidance, never as proof that a change is safe.

## v0.1.0 · Shipped

The first release takes two Git snapshots through language adapters, builds independent call graphs and projects them into local reports and an optional PR comment. See the [release record](CHANGELOG.md) and [analysis contract](docs/analysis.md).

## v0.2 · Trust and validation

- Build a small, labeled corpus for each language covering ambiguous names, overloads, import aliases, deleted paths and dynamic calls. Track missed and spurious paths independently.
- Distinguish parser evidence, inferred receiver types and queue conventions in the UI. Show why a plausible call was skipped.
- Exercise create, refresh, unchanged rerun, moving PR head, asset branch races and private PNG visibility in a disposable GitHub repository.
- Check byte-identical JSON across repeated runs with pinned tools on macOS and Linux.

**Exit criteria** · Each supported adapter has positive and negative fixtures. Every supported publishing mode has a recorded end-to-end result and a documented recovery path.

## v0.3 · Better review navigation

- Let reviewers pin a symbol, follow alternative shortest paths and filter by module or entry type.
- Make module boundaries configurable for monorepos. Add an explicit model for changes to data types, configuration and constants.
- Render a focused before/after graph for the calls that changed inside otherwise identical entry paths.

**Exit criteria** · A reviewer can explain a path that crosses two modules and trace it to source without reading raw JSON.

## Later · Scale and semantics

Measure indexing time and memory on larger repositories before adding a content-addressed cache. Evaluate optional compiler-backed indexes against the same corpus. Preserve the no-build path and keep the adapter evidence visible. No date commitments are implied.
