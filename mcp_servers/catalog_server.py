from __future__ import annotations

import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp.server.fastmcp import FastMCP

from mcp_servers import db

mcp = FastMCP("labops-catalog")


@mcp.tool()
def list_equipment(query: str = "", category: str = "") -> dict:
    """List enterprise lab equipment, optionally filtered by name/description or category."""
    with closing(db.connect()) as connection:
        db.ensure_demo(connection)
        return db.list_equipment(connection, query=query, category=category)


@mcp.tool()
def get_equipment(equipment_id: str) -> dict:
    """Get one lab equipment record by equipment_id."""
    with closing(db.connect()) as connection:
        db.ensure_demo(connection)
        return db.get_equipment(connection, equipment_id)


if __name__ == "__main__":
    mcp.run(transport="stdio")
