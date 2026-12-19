from __future__ import annotations

import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp.server.fastmcp import FastMCP

from mcp_servers import db

mcp = FastMCP("labops-safety")


@mcp.tool()
def get_user(user_id: str) -> dict:
    """Get an employee profile (name, role, department, certifications)."""
    with closing(db.connect()) as connection:
        db.ensure_demo(connection)
        result = db.get_user(connection, user_id)
        if not result.get("ok"):
            return result
        certifications = [
            row["cert_code"]
            for row in connection.execute(
                "SELECT cert_code FROM certifications WHERE user_id = ?",
                (user_id,),
            ).fetchall()
        ]
        return {**result, "certifications": certifications}


@mcp.tool()
def check_eligibility(user_id: str, equipment_id: str) -> dict:
    """Check whether an employee has the safety certification and equipment status needed to book."""
    with closing(db.connect()) as connection:
        db.ensure_demo(connection)
        return db.check_eligibility(connection, user_id, equipment_id)


if __name__ == "__main__":
    mcp.run(transport="stdio")
