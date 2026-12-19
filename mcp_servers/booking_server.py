from __future__ import annotations

import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp.server.fastmcp import FastMCP

from mcp_servers import db

mcp = FastMCP("labops-booking")


@mcp.tool()
def list_available_slots(equipment_id: str, booking_date: str) -> dict:
    """List fixed two-hour booking slots for an equipment on a date (YYYY-MM-DD)."""
    with closing(db.connect()) as connection:
        db.ensure_demo(connection)
        return db.list_available_slots(connection, equipment_id, booking_date)


@mcp.tool()
def list_user_bookings(user_id: str) -> dict:
    """List an employee's bookings, including cancelled ones."""
    with closing(db.connect()) as connection:
        db.ensure_demo(connection)
        return db.list_user_bookings(connection, user_id)


@mcp.tool()
def create_booking(
    user_id: str,
    equipment_id: str,
    booking_date: str,
    start_time: str,
    purpose: str,
) -> dict:
    """Create a two-hour equipment booking. This is a write operation that requires human approval."""
    with closing(db.connect()) as connection:
        db.ensure_demo(connection)
        return db.create_booking(
            connection,
            user_id,
            equipment_id,
            booking_date,
            start_time,
            purpose,
        )


@mcp.tool()
def cancel_booking(user_id: str, booking_id: str) -> dict:
    """Cancel an employee's own confirmed booking. This is a write operation requiring approval."""
    with closing(db.connect()) as connection:
        db.ensure_demo(connection)
        return db.cancel_booking(connection, user_id, booking_id)


@mcp.tool()
def reschedule_booking(
    user_id: str,
    booking_id: str,
    booking_date: str,
    start_time: str,
) -> dict:
    """Move a confirmed booking to another slot. This is a write operation requiring approval."""
    with closing(db.connect()) as connection:
        db.ensure_demo(connection)
        return db.reschedule_booking(
            connection,
            user_id,
            booking_id,
            booking_date,
            start_time,
        )


if __name__ == "__main__":
    mcp.run(transport="stdio")
