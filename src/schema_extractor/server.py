"""MCP server exposing the extractor as a tool.

Any MCP client (Claude Desktop, Cursor, etc.) can call it. Run:

    python -m schema_extractor.server
"""
from __future__ import annotations

from mcp.server.fastmcp import FastMCP

from .extractor import extract
from .schemas import SCHEMAS

mcp = FastMCP("schema-extractor")


@mcp.tool()
async def extract_structured(url: str, schema: str = "news", backend: str = "claude") -> dict:
    """Extract structured data from a web page.

    Args:
        url: The page to extract from.
        schema: A registered schema name (see list_schemas), e.g. 'news' or 'product'.
        backend: 'ollama' (local), 'claude', or 'gemini'.
    """
    result = await extract(url, schema=schema, backend=backend)
    return result.model_dump()


@mcp.tool()
def list_schemas() -> list[str]:
    """List the available extraction schemas."""
    return list(SCHEMAS)


if __name__ == "__main__":
    mcp.run()
