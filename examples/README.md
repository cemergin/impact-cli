# Add a report to a GitHub pull request

## Local use

Authenticate `gh` with access to the target repository. Run from a clone with a github.com origin and enough history to resolve the merge base.

```sh
impact pr 123
impact pr 123 --post
impact pr 123 --post --images
```

The preview only reads from GitHub and may fetch missing commits. Review `comment.md` before posting. The two publishing examples are alternatives. Both recheck the PR revisions and require an open PR. A rerun looks through comment pages for the author's marked report and updates it in place. A human and the Actions bot each have their own comment.

| Mode | Target access and effects |
| --- | --- |
| Preview | Read contents and pull requests. Output stays local. |
| `--post` | Also requires permission to write PR comments. Sends the summary, selected paths, links and Mermaid to the PR. |
| `--post --images` | Also requires contents write access. Creates or advances `impact-assets` with PNGs under `pr-<number>/` using the Git data API. Links use the asset commit SHA. |

The image branch has an independent history. Its commits persist even if a comment is removed. The CLI refuses to take over a branch whose tip does not have its asset commit marker. It never force updates. Concurrent writes can conflict, and an upload can succeed before a comment fails. Rerun after checking the PR head and branch permissions. Use Mermaid alone if repository policy blocks image writes or a private image fails to display.

## GitHub Actions

[pr-impact.yml](pr-impact.yml) is an opt-in template for the repository being reviewed. The CLI's own test workflow does not publish reports.

1. Pin the tool checkout to the full trusted commit behind the release tag. Run `git rev-parse 'v0.1.0^{commit}'` in the CLI clone.
2. Give `IMPACT_CLI_READ_TOKEN` read-only contents access to the private CLI repository. Store it in the target repository's Actions secrets. Its built-in token is for the target, not the private tool checkout.
3. Choose Mermaid or PNG mode. For Mermaid remove `--images` and reduce `contents` to `read`. Review whether your organization permits PR comments and branch creation.
4. Copy the configured template into the target's `.github/workflows/` directory. Test on a same-repository PR in a disposable repository first.

The example skips forks, installs only the trusted tool checkout and reads the target's Git objects without running its build. Use it only with trusted same-repository contributors who can change workflow files. Keep the tool read credential scoped to its checkout. Do not switch this workflow to `pull_request_target` or install the PR's dependencies with a write token.

See GitHub's [issue comment API](https://docs.github.com/en/rest/issues/comments) and [Git references API](https://docs.github.com/en/rest/git/refs).
