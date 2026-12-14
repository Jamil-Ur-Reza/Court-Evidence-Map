"""MCP server (stdio) exposing the SCOTUS evidence maps.

    uv run python -m sem.mcp.server

Tools: list_cases, get_case_map, get_speaker_positions, ask_with_citations. Every claim returned
quotes the transcript turn it rests on, with a page:line cite and a link to the official PDF.
"""

from __future__ import annotations

from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from sem.api import store

mcp = MCPServer(
    "scotus-evidence-map",
    instructions=(
        "Evidence maps of U.S. Supreme Court oral arguments, OT2024 term (50 cases). Every claim "
        "quotes the transcript turn it rests on; quote it and give its page:line when you use it. "
        "Lean is inferred from questions at argument, a weak signal of the vote. Not legal advice."
    ),
)

READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)


def _call(fn, *args):
    """Turn expected failures (unknown docket or speaker, empty question) into tool errors whose
    message reaches the client; anything else stays a generic error."""
    try:
        return fn(*args)
    except (store.NotFound, ValueError) as e:
        raise ToolError(str(e)) from e


@mcp.tool(annotations=READ)
def list_cases() -> list[dict[str, Any]]:
    """List the OT2024 cases with a published map: docket, case name, question presented."""
    return store.list_cases()


@mcp.tool(annotations=READ)
def get_case_map(docket: str) -> dict[str, Any]:
    """Position map for one argument (docket like "23-1039"): each advocate's quoted arguments,
    each justice's concerns and apparent lean with the quoted claims behind them, and the SCDB
    vote for comparison."""
    return _call(store.case_map, docket)


@mcp.tool(annotations=READ)
def get_speaker_positions(docket: str, speaker: str) -> dict[str, Any]:
    """One speaker's quoted claims in one argument; for a justice also concerns and lean.
    speaker may be a full name, a last name, or "Chief Justice"."""
    return _call(store.speaker_positions, docket, speaker)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, open_world_hint=True))
def ask_with_citations(docket: str, question: str) -> dict[str, Any]:
    """Answer a question about one argument from its transcript only. Returns statements, each
    with a verbatim quote that passed a quote check and a verifier, or status "refused" when the
    transcript does not answer it. Calls an LLM (slow, may take a minute); writes an audit row."""
    return _call(store.ask, docket, question)


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()
