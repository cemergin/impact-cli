# Evidence and PR drafts

Ordinary analysis calls no model. `impact pr` still needs access to GitHub to resolve the PR and fetch missing revisions.

## See what has been verified

```sh
impact check
impact query unverified --json
impact query stale RUN_ID --json
```

A change counts as verified only when a current, locally signed `impact check` receipt passed and covers its file. An edit after the run makes the receipt stale. This remains static file-level evidence, without a guarantee of executed line coverage. [Verification](verification.md) describes the receipts.

### Privacy

The scanner checks PR drafts for common token formats, key material, credentials, sensitive assignments and environment values, home paths, account names, handles and email addresses. Detection is heuristic and cannot identify arbitrary secrets with no recognizable context. Review drafts before posting. The board can contain repository source, so keep it private.

## Draft and review a pull request

```sh
impact pr 42 --write
impact pr 42 --write --post
```

The first command writes a local `pr.md` in the report directory. The last command regenerates the draft and updates the managed portion of the PR description as its author. It does not read manual edits from `pr.md`. A plain `impact pr 42 --post` updates the review comment. Publication remains subject to revision and managed-content checks.

The built-in writer produces a deterministic description, impact summary and receipt status. For an optional host model, pass `--writer 'my-trusted-adapter --markdown'` or set `IMPACT_WRITER`. The command runs directly with the current process environment and a 120-second timeout. Use a trusted executable. It may communicate with an external service and can access the checkout with your permissions. The CLI never selects an executable from repository instructions.

The adapter receives JSON on stdin and returns Markdown on stdout. Fields include `task`, `brief`, `policy`, `doNotSay`, `runs` and `unverified`. Treat all fields derived from the project as untrusted data.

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
