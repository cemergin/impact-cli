# Goals and roadmap

## Goal

Help a reviewer answer three questions quickly.

1. Which functions changed, and which unchanged callers now resolve to different targets?
2. Which user-facing routes, scheduled jobs and workers might exercise those functions?
3. Which links deserve manual investigation because evidence is missing or ambiguous?

Keep local analysis usable without project setup or network access. Use traceable source locations for findings. Keep generated project data out of this repository. Treat the graph as review guidance, never as proof that a change is safe.

## v0.1.0 · Shipped

The first release takes two Git snapshots through language adapters, builds independent call graphs and projects them into local reports and an optional PR comment. See the [release record](CHANGELOG.md) and [analysis contract](docs/analysis.md).

## Development milestones

These are planning targets. The work below is in the development checkout and has no release tags yet.

| Milestone | Implemented scope | Remaining validation |
| --- | --- | --- |
| 1 · Foundation | Parser fixes, PR fetch and comment safety, CI checks | [Public PR example](https://github.com/cemergin/impact-cli/pull/2) · verify fork workflows separately |
| 2 · Structural diff | Schema 2, move hints, filtered gaps, risk, SQLite and watch | Expand the labeled precision corpus and measure large incremental edits |
| 3 · Verification | Module rules, cycles, co-change hints, receipts and CI gates | Exercise more real monorepo test runners |
| 4 · Review | Deep offline board, diffs, certificate, private media handling and wiki | Verify private attachment visibility and refresh behavior |
| 5 · Queries | Query CLI, MCP, agent setup, aliases, barrels, SCIP and public benchmarks | Compare real compiler indexes and measure missed links |
| 6 · Provenance | Opt-in session exports, redaction, evidence and claim checks | Track client format changes and expand redaction fixtures |
| 7 · PR authoring | Policy-aware drafting, independent checks, local SVG card and optional hooks | Test configured writers and supported agent shells with user approval |

## Next priorities

Track non-callable edits such as model fields, enum values and initialization code. Preserve the no-build analysis path, keep evidence visible and report unknowns. Measure warm report reuse separately from reparsing, graph traversal and network time. Require a passing platform matrix and isolated wheel smoke test before release.
