# Verification and history

## Run targeted checks

Start from a **trusted checkout** with the project's test dependencies installed. Static analysis reads source files. Running `impact check` executes the checkout's tests, plugins and potentially its Gradle wrapper with your environment and permissions. Never run it against untrusted PR code with credentials or a write token.

```sh
impact analyze
impact check --dry-run
impact check --timeout 300 --json
impact certify
```

The default input is the most recent report for this worktree. Use `--repo PATH` to select a checkout and `--report PATH` to select a specific report directory or `impact.json`. For a PR or commit report, check out the analyzed head first. The command checks HEAD and expected file contents before running. It also rechecks the selected inputs after each command. If they changed, run the analysis again.

The plan combines candidate callers from the proposed graph with changed test files. It generates arguments afresh, ignores saved command strings and uses subprocesses without a shell. `--dry-run` prints the plan without executing it or writing receipts. Add `--lint` for a Ruff check of changed Python files.

| Test type | Selection |
| --- | --- |
| Python | One file per command via `python -m pytest` or unittest discovery for unittest-style files. The runner uses the Python environment that launched impact and isolates its bytecode cache. |
| JavaScript or TypeScript | Walk toward the repository root for a package declaring Vitest or Jest. Read manifests from Git for a commit report. Run `npx --no-install` at the checkout root with the test path. |
| Kotlin | Use the root `./gradlew test --tests` with package-qualified test classes. The Gradle wrapper may download dependencies. |

Custom layouts and unsupported test runners may require running additional checks manually. A successful targeted run says nothing about tests outside the selected set. A static call path can exist without executing at runtime.

| Exit | Meaning |
| --- | --- |
| 0 | The selected commands passed, or the requested dry run produced a usable plan. |
| 1 | At least one selected command failed. |
| 2 | Inconclusive. Examples include no runnable test target, a missing runner, a timeout, changed inputs, a changed-file parse issue or an unsearched call frontier. |

A test failure takes precedence over incomplete analysis. The timeout applies to each command separately. JSON output includes the command list, reasons, receipts and exit code. In text mode, command output goes to stderr.

## Local evidence

The worktree's Git directory holds `impact/receipts.json` and a randomly generated, owner-readable `impact/receipt.key`. Each of the last 200 records includes a run ID, timestamp, command, result, comparison revisions and Git blob IDs for the changed files and candidate tests. A null blob denotes absence. A separate `covers` list limits the static links to changed files reachable from that test file. Lint runs contribute no test coverage.

The CLI authenticates each record with HMAC-SHA256. It ignores unverifiable records and marks changed comparisons or file contents stale. A local key detects tampering by someone without the key. Anyone who can read the key, including test code running as your user, can also sign records. Keep the key private. Receipts do not certify external services, environmental inputs or the rest of the dependency tree.

`impact certify` rechecks local receipts. Run `impact analyze` again to update the saved board and report after checking. The report includes matching receipts, so review its file names and commands before sharing it.

## Investigate churn

```sh
impact analyze --history-commits 200
impact query history pay
impact history 'src/pay.py#Ledger.pay' --limit 10 --json
impact blame 'src/pay.py#Ledger.pay'
```

PR analysis scans up to 200 recent non-merge commits ending at the report tip by default. Local analysis enables the scan with `--history-commits N`. Use `--no-history` to skip it. Shallow clones skip the scan. A changed file is a hotspot if it falls in the top tenth by commit count, including ties, with at least three commits. A missing co-change is a file outside the diff that appeared with a changed file at least three times and in at least 60% of its commits. Commits over 500 files count toward churn and the denominator but do not generate pairs. These are review leads, never proof of an omission.

For changed symbols the scan compares parsed definitions across up to 100 file revisions. Files above 512,000 bytes and parse failures are skipped. `symbols_truncated` flags incomplete results. File and symbol counts follow exact paths and keys, so moves can split their history.

The dedicated history and blame commands resolve a unique symbol from the report, then trace its committed line range with Git. For removals they use the base, and for working-tree reports they use the recorded tip. An uncommitted new definition has no committed range. Use the full key when a short name is ambiguous.

## Diagnose setup

`impact doctor --json` checks the local Git checkout, shallow state, language parsers and PNG rendering. If GitHub CLI is installed it checks authentication and attachment support. With an authenticated github.com origin it reads repository metadata to compare the origin name and show visibility and permissions. GitHub checks are optional for local use. The command sends no edits and prints no token values.

See [the publishing examples](../examples/README.md) for attachment fallback, managed comment updates and the opt-in GitHub Actions workflow.
