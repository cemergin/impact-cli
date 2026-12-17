# Changelog

Versions follow [Semantic Versioning](https://semver.org/). During 0.x, minor versions may change the CLI or report format. The JSON schema has its own integer version.

## Unreleased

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
