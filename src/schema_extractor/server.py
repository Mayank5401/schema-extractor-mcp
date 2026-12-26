"""MCP server exposing the extractor as a tool.

Any MCP client (Claude Desktop, Cursor, etc.) can call it. Run:

    python -m schema_extractor.server
"""
from __future__ import annotations

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from .custom import CustomField, build_model
from .extractor import extract
from .schemas import SCHEMAS
from .selectors import extract_news_with_selectors as extract_news_using_selectors

mcp = FastMCP("schema-extractor")


@mcp.tool()
async def extract_structured(
    url: str, schema: str = "news", backend: str | None = None
) -> dict:
    """Extract structured data from a web page.

    Args:
        url: The page to extract from.
        schema: A registered schema name (see list_schemas), e.g. 'news' or 'product'.
        backend: 'ollama' (local), 'claude', or 'gemini'. Omit it to use the server's
            MODEL_BACKEND setting (default 'ollama'). Hosted backends may incur charges.
    """
    try:
        result = await extract(url, schema=schema, backend=backend)
    except (ValueError, RuntimeError, TimeoutError) as exc:
        raise ToolError(str(exc)) from exc
    return result.model_dump()


@mcp.tool()
async def extract_news_with_selectors(url: str, backend: str | None = None) -> dict:
    """Extract a news listing using cached CSS selectors, repairing stale selectors.

    Args:
        url: A public news-listing page.
        backend: 'ollama' (local), 'claude', or 'gemini'. Omit it to use the server's
            MODEL_BACKEND setting (default 'ollama'). Hosted backends may incur charges.
    """
    try:
        result = await extract_news_using_selectors(url, backend=backend)
    except (ValueError, RuntimeError, TimeoutError) as exc:
        raise ToolError(str(exc)) from exc
    return result.model_dump()


@mcp.tool()
async def extract_custom(url: str, fields: list[CustomField], backend: str | None = None) -> dict:
    """Extract your own fields from a web page, with the same validation and self-repair.

    Args:
        url: The page to extract from.
        fields: The fields to return, e.g. [{"name": "price", "type": "number", "required": true},
            {"name": "release date", "type": "text"}]. Types: text, number, integer, boolean,
            list of text. Names are normalised to snake_case (release date -> release_date).
            A required field the model leaves empty triggers a retry.
        backend: 'ollama' (local), 'claude', or 'gemini'. Omit it to use the server's
            MODEL_BACKEND setting (default 'ollama'). Hosted backends may incur charges.
    """
    try:
        model = build_model(fields)
        result = await extract(url, schema=model, backend=backend)
    except (ValueError, RuntimeError, TimeoutError) as exc:
        raise ToolError(str(exc)) from exc
    return result.model_dump()


@mcp.tool()
def list_schemas() -> list[str]:
    """List the available extraction schemas."""
    return list(SCHEMAS)


def main() -> None:
    """Run the MCP server over stdio (the ``schema-extractor-mcp`` command)."""
    mcp.run()


if __name__ == "__main__":
    main()
