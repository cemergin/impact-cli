# impact-cli

See which routes, jobs and queue listeners can reach the code you changed. Run `impact` in a Git checkout to get a local interactive board, two graph snapshots and a review comment you can preview before publishing.

**v0.1.0** · [Changelog](CHANGELOG.md) · [Goals and roadmap](ROADMAP.md) · [How analysis works](docs/analysis.md) · [GitHub setup](examples/README.md) · [Contributing](CONTRIBUTING.md)

## What a reviewer sees

Suppose a pricing helper changes. Two routes and a scheduled job can reach it through different services. Follow the arrows from each entry point toward the edit.

```mermaid
flowchart LR
  subgraph API
    read["GET /quotes"]
    place["POST /orders"]
  end
  subgraph Orders
    job["Scheduled repricing"]
    quote["QuoteService.preview"]
    submit["OrderService.place"]
  end
  subgraph Pricing
    price["priceFor"]
  end
  read --> quote
  place --> submit
  job --> quote
  quote --> price
  submit --> price
  style price fill:#ffedd0,stroke:#df9d40,color:#21364a
```

This illustrates the model. The generated overview compresses long paths. Select a card in the board to see callers, callees, module labels and call sites. Switch between revisions to inspect removed paths. A static path identifies something to review. Runtime conditions can prevent execution.

## Install

Use Git, Python 3.11+ and [uv](https://docs.astral.sh/uv/). People with access to this private repository can download the wheel from [the v0.1.0 release](https://github.com/cemergin/impact-cli/releases/tag/v0.1.0). With an authenticated GitHub CLI, run these commands in an empty directory.

```sh
gh release download v0.1.0 --repo cemergin/impact-cli --pattern '*.whl' --pattern SHA256SUMS
grep '\.whl$' SHA256SUMS | shasum -a 256 -c -
uv tool install ./impact_cli-0.1.0-py3-none-any.whl --python 3.12
impact --version
```

The wheel includes the CLI and board template. The installer downloads pinned parser and rendering dependencies. No private package registry is required. With GitHub SSH access you can instead install the tag directly.

```sh
uv tool install 'git+ssh://git@github.com/cemergin/impact-cli.git@v0.1.0' --python 3.12
```

To build from source, clone the tag and install from the checkout.

```sh
gh repo clone cemergin/impact-cli
cd impact-cli
git checkout v0.1.0
uv tool install . --python 3.12
impact --version
```

Alternatively, run `python -m pip install .` in a virtual environment. Local analysis runs without GitHub credentials, an application build, a browser service or an LLM.

## Start in the repository you want to review

```sh
# HEAD compared with staged, unstaged and untracked work
impact analyze

# Two exact Git revisions
impact analyze --base HEAD~1 --head HEAD --out /tmp/impact-review

# Limit expansion to five incoming call hops
impact analyze --repo /path/to/checkout --depth 5

# Preview a GitHub PR from a clone with a matching github.com origin
impact pr 123
```

Open the printed `board.html` path. The output directory defaults to `.impact/working`, `.impact/<short-head>` or `.impact/pr-123` under the current directory. Add `.impact/` to your local Git excludes to keep reports private. Each run replaces its own report files.

| Output | Use |
| --- | --- |
| `board.html` | Pan, zoom, search and explore the two graphs offline. Keep the PNGs alongside it for the download buttons. |
| `impact.json` | Inspect the canonical comparison, changed targets, paths and coverage gaps. |
| `before.mmd` and `after.mmd` | Edit the compact Mermaid projections. |
| `before.png` and `after.png` | Share 2× renders of the board overviews. |
| `comment.md` | Review the proposed GitHub comment and source links. |

## Publish deliberately

```sh
impact pr 123 --post
impact pr 123 --post --images
```

The first command creates or updates one marked comment by the current author. The second also stores PNGs in the **target repository** on an independent `impact-assets` branch and embeds commit-pinned links. Mermaid stays available. Identical overviews appear once. The CLI leaves the PR branch alone. See [permissions and CI](examples/README.md) before enabling writes.

## Language coverage

| Source | Examples of recognized relationships |
| --- | --- |
| TypeScript and JavaScript, including TSX and JSX | Relative ES imports, common CommonJS bindings, typed constructor parameters, Express-style routes and Nest-style decorators |
| Kotlin and Kotlin scripts | Package and import aliases, typed receivers, Spring mapping annotations, scheduled methods and some SQS queue conventions |
| Python | Absolute and relative imports, annotated receivers, instance methods, FastAPI and Flask-style route decorators |

These are syntax-based adapters. Dynamic dispatch, re-exports, generated code, DI configuration, nonliteral routes, constants and schema-only edits can escape detection. Check parse issues, unmatched calls, the depth limit and unmapped files before drawing conclusions. See the [analysis contract](docs/analysis.md) for exactly what the counts mean.
