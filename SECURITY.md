# Security

Please report vulnerabilities through [GitHub private vulnerability reporting](https://github.com/cemergin/impact-cli/security/advisories/new). Include the Impact version, operating system, steps to reproduce, and a minimal synthetic example. Keep source code, credentials, session transcripts, and company identifiers out of public issues.

## Review boundaries

- Local analysis reads Git objects and parses source. A board embeds source diffs. Treat the board, report, cache, and SQLite database as sensitive.
- Only run `impact check` or a configured writer in a trusted checkout. They can execute code.
- Review the generated Markdown and images before posting them. Published assets can remain in Git history.
- Keep write credentials away from untrusted pull requests. See the [workflow guide](examples/README.md).
