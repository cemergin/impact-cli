"""Optional stdio transport. Clients cannot select a different report or repository."""

from .query import VERBS, execute


def build_server(state, report=None, repo=None):
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise ValueError("Install impact-cli[mcp] to use the MCP server.") from exc
    server = FastMCP("impact")

    def tool(verb):
        def inspect(
            targets: list[str] | None = None,
            budget: int = 1500,
            side: str = "after",
            cmd: bool = False,
            as_json: bool = False,
        ) -> str:
            return execute(
                state,
                report,
                verb,
                targets or [],
                repo=repo,
                budget=budget,
                side=side,
                cmd=cmd,
                as_json=as_json,
            )

        return inspect

    descriptions = {
        "brief": "Review order, risks, entry points and candidate checks.",
        "matrix": "Map production changes to entry bindings, test counts and type-only files.",
        "structure": "Inspect changed folders, module ownership and dependencies.",
        "outline": "List keys in the saved impact slice.",
        "why": "Explain callers and candidate tests. Supply a symbol or file.",
        "logic": "Quote the source of changed checks, calls and exits, before and "
        "after, and the checks in front of each caller's call. Supply a symbol or "
        "file, and a budget near 6000.",
        "paths": "List shortest paths from an entry to changed symbols. Supply an entry.",
        "trace": "Trace directed calls. Supply a source and destination.",
        "gaps": "List unresolved calls, unmapped files and parse issues.",
        "tests": "List candidate checks. Set cmd for commands only.",
        "history": "Summarize recorded churn. Supply a symbol or file.",
        "unverified": "List changes without fresh verification evidence.",
        "stale": "List changes after a run. Supply its ID.",
        "fts": "Find matching symbols, paths and hunks. Supply an FTS5 expression.",
        "sql": "Supply one SELECT over nodes and edges.",
        "cypher": "Supply MATCH (a)-[:CALLS]->(b) [WHERE ...] RETURN a.key,b.key.",
    }
    for verb, count in VERBS.items():
        server.tool(
            name=verb,
            structured_output=False,
            description=f"{descriptions[verb]} Expected targets: {count}.",
        )(tool(verb))
    return server


def serve(state, report=None, repo=None):
    build_server(state, report, repo).run(transport="stdio")
