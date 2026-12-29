"""Read synthetic quotes over real MCP stdio. No provider credentials required."""
import json
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

server = FastMCP("watcher")


@server.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False))
def get_quotes(symbol: str, convert: str) -> dict:
    """Return fixture data for two USD quotes."""
    if symbol != "BTC,ETH" or convert != "USD":
        raise ValueError("unsupported fixture")
    return json.loads(Path(__file__).with_name("feeds.json").read_text())["quotes"]["result"]


if __name__ == "__main__":
    server.run(transport="stdio")
