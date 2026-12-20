"""Seed or reset the LabOps demo SQLite database."""

from __future__ import annotations

import argparse
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp_servers import db


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reset", action="store_true", help="Delete existing demo rows and reseed")
    args = parser.parse_args()

    with closing(db.connect()) as connection:
        db.init_schema(connection)
        if args.reset or connection.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            db.reset_demo(connection)
            action = "reset"
        else:
            action = "kept"
        users = connection.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        equipment = connection.execute("SELECT COUNT(*) FROM equipment").fetchone()[0]
        bookings = connection.execute("SELECT COUNT(*) FROM bookings").fetchone()[0]
    print(f"{action}: users={users}, equipment={equipment}, bookings={bookings}")
    print(f"database: {db.db_path()}")


if __name__ == "__main__":
    main()
