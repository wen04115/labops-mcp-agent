from __future__ import annotations

from contextlib import closing

from mcp_servers import db


def log_event(
    *,
    action: str,
    actor_user_id: str | None = None,
    actor_username: str | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    result: str = "success",
    details: dict | None = None,
    thread_id: str | None = None,
) -> None:
    with closing(db.connect()) as connection:
        db.record_audit(
            connection,
            actor_user_id,
            action,
            actor_username=actor_username,
            resource_type=resource_type,
            resource_id=resource_id,
            result=result,
            details=details,
            thread_id=thread_id,
        )
        connection.commit()


def read_logs(
    *,
    actor_user_id: str,
    include_all: bool = False,
    limit: int = 50,
    action: str | None = None,
) -> list[dict]:
    with closing(db.connect()) as connection:
        return db.list_audit_logs(
            connection,
            actor_user_id=actor_user_id,
            include_all=include_all,
            limit=limit,
            action=action,
        )
