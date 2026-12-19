from __future__ import annotations

import sys
from pathlib import Path

from langchain_mcp_adapters.client import MultiServerMCPClient

from app.config import ROOT

SERVER_FILES = {
    "catalog": ROOT / "mcp_servers" / "catalog_server.py",
    "safety": ROOT / "mcp_servers" / "safety_server.py",
    "booking": ROOT / "mcp_servers" / "booking_server.py",
}


def build_mcp_client() -> MultiServerMCPClient:
    connections = {
        name: {
            "transport": "stdio",
            "command": sys.executable,
            "args": [str(path)],
        }
        for name, path in SERVER_FILES.items()
    }
    return MultiServerMCPClient(connections)


async def load_mcp_tools():
    client = build_mcp_client()
    tools = await client.get_tools()
    return client, tools
