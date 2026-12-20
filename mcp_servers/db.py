"""SQLite data access and demo seed for LabOps MCP servers."""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from app.security import hash_password

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = ROOT / "data" / "labops.sqlite"
SLOT_STARTS = ("08:00", "10:00", "12:00", "14:00", "16:00", "18:00")
SLOT_MINUTES = 120


def db_path() -> Path:
    return Path(os.getenv("LABOPS_DB_PATH") or DEFAULT_DB_PATH)


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    path = Path(path) if path else db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            name TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT '研发工程师',
            department TEXT NOT NULL DEFAULT '研发中心',
            is_active INTEGER NOT NULL DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS equipment (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            location TEXT NOT NULL,
            required_cert TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'available',
            description TEXT NOT NULL DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS certifications (
            user_id TEXT NOT NULL,
            cert_code TEXT NOT NULL,
            awarded_at TEXT NOT NULL,
            PRIMARY KEY (user_id, cert_code),
            FOREIGN KEY (user_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS bookings (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            equipment_id TEXT NOT NULL,
            booking_date TEXT NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            purpose TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'confirmed',
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id),
            FOREIGN KEY (equipment_id) REFERENCES equipment(id)
        );

        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            actor_user_id TEXT,
            actor_username TEXT,
            action TEXT NOT NULL,
            resource_type TEXT,
            resource_id TEXT,
            result TEXT NOT NULL DEFAULT 'success',
            details TEXT,
            thread_id TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_audit_logs_created_at
            ON audit_logs(created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_audit_logs_actor
            ON audit_logs(actor_user_id);
        """
    )
    _ensure_user_columns(connection)
    connection.commit()


def _ensure_user_columns(connection: sqlite3.Connection) -> None:
    """Add columns introduced by JWT auth to an existing SQLite users table."""
    columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
    if "username" not in columns:
        connection.execute("ALTER TABLE users ADD COLUMN username TEXT")
    if "password_hash" not in columns:
        connection.execute("ALTER TABLE users ADD COLUMN password_hash TEXT")
    if "is_active" not in columns:
        connection.execute(
            "ALTER TABLE users ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1"
        )
    connection.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username ON users(username)"
    )


def _slot_end(start_time: str) -> str:
    start = datetime.strptime(start_time, "%H:%M")
    end = start + timedelta(minutes=SLOT_MINUTES)
    return end.strftime("%H:%M")


def reset_demo(connection: sqlite3.Connection, today: date | None = None) -> None:
    init_schema(connection)
    today = today or date.today()
    tomorrow = (today + timedelta(days=1)).isoformat()
    day_after = (today + timedelta(days=2)).isoformat()
    awarded = today.isoformat()

    for table in ("audit_logs", "bookings", "certifications", "equipment", "users"):
        connection.execute(f"DELETE FROM {table}")

    connection.executemany(
        "INSERT INTO users(id, username, password_hash,name,role, department) VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("u1", "linxiao", hash_password("LabOps@2026"), "林晓", "研发工程师", "材料研发部"),
            ("u2", "chenmo", hash_password("LabOps@2026"), "陈默", "高级实验员", "实验室运营部"),
            ("u3", "zhouning", hash_password("LabOps@2026"), "周宁", "EHS 安全管理员", "安全与合规部"),
        ],
    )
    connection.executemany(
        "INSERT INTO equipment(id, name, category, location, required_cert, status, description) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            (
                "eq-microscope",
                "荧光显微镜",
                "显微成像",
                "A-201",
                "microscope",
                "available",
                "用于细胞与组织样本的荧光观察，使用前需通过显微成像安全培训。",
            ),
            (
                "eq-centrifuge",
                "高速离心机",
                "样品处理",
                "B-102",
                "centrifuge",
                "available",
                "离心样品使用，转速最高 12000 rpm，使用前需完成离心机培训。",
            ),
            (
                "eq-3dprinter",
                "光固化 3D 打印机",
                "加工",
                "C-103",
                "3d_printer",
                "maintenance",
                "树脂打印设备，当前在维护中，暂不接受预约。",
            ),
            (
                "eq-balance",
                "分析天平",
                "称量",
                "B-101",
                "balance",
                "available",
                "万分之一分析天平，称量前需确认防风罩和水平仪状态。",
            ),
            (
                "eq-imaging",
                "凝胶成像仪",
                "分析",
                "A-203",
                "imaging",
                "available",
                "用于核酸和蛋白凝胶成像，使用前需完成成像仪培训。",
            ),
        ],
    )
    connection.executemany(
        "INSERT INTO certifications(user_id, cert_code, awarded_at) VALUES (?, ?, ?)",
        [
            ("u1", "microscope", awarded),
            ("u1", "balance", awarded),
            ("u2", "microscope", awarded),
            ("u2", "centrifuge", awarded),
            ("u2", "imaging", awarded),
            ("u2", "3d_printer", awarded),
        ],
    )
    connection.executemany(
        "INSERT INTO bookings(id, user_id, equipment_id, booking_date, start_time, end_time, purpose, status, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                "bk-demo-0001",
                "u2",
                "eq-microscope",
                tomorrow,
                "10:00",
                "12:00",
                "细胞荧光观察",
                "confirmed",
                awarded,
            ),
            (
                "bk-demo-0002",
                "u1",
                "eq-microscope",
                tomorrow,
                "16:00",
                "18:00",
                "预实验",
                "confirmed",
                awarded,
            ),
            (
                "bk-demo-0003",
                "u2",
                "eq-centrifuge",
                tomorrow,
                "10:00",
                "12:00",
                "样品离心",
                "confirmed",
                awarded,
            ),
            (
                "bk-demo-0004",
                "u2",
                "eq-imaging",
                day_after,
                "14:00",
                "16:00",
                "蛋白胶成像",
                "confirmed",
                awarded,
            ),
        ],
    )
    connection.commit()


def ensure_demo(connection: sqlite3.Connection) -> bool:
    init_schema(connection)
    count = connection.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if count == 0:
        reset_demo(connection)
        return True
    return False


def _booking_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "equipment_id": row["equipment_id"],
        "equipment_name": row["equipment_name"],
        "booking_date": row["booking_date"],
        "start_time": row["start_time"],
        "end_time": row["end_time"],
        "purpose": row["purpose"],
        "status": row["status"],
    }


def _validate_slot(booking_date: str, start_time: str) -> tuple[bool, str]:
    try:
        parsed_date = date.fromisoformat(booking_date)
    except ValueError:
        return False, "日期格式应为 YYYY-MM-DD"
    if parsed_date < date.today():
        return False, "不能预约或查询过去的日期"
    if start_time not in SLOT_STARTS:
        return False, f"只支持以下开始时间：{'、'.join(SLOT_STARTS)}"
    return True, ""


def list_equipment(connection: sqlite3.Connection, query: str = "", category: str = "") -> dict:
    sql = "SELECT * FROM equipment WHERE 1=1"
    params: list[str] = []
    if query:
        sql += " AND (name LIKE ? OR description LIKE ? OR category LIKE ?)"
        keyword = f"%{query}%"
        params.extend([keyword, keyword, keyword])
    if category:
        sql += " AND category LIKE ?"
        params.append(f"%{category}%")
    sql += " ORDER BY id"
    rows = connection.execute(sql, params).fetchall()
    return {"ok": True, "items": [dict(row) for row in rows], "count": len(rows)}


def get_equipment(connection: sqlite3.Connection, equipment_id: str) -> dict:
    row = connection.execute(
        "SELECT * FROM equipment WHERE id = ?", (equipment_id,)
    ).fetchone()
    if row is None:
        return {"ok": False, "error": "设备不存在", "code": "equipment_not_found"}
    return {"ok": True, "equipment": dict(row)}


def get_user(connection: sqlite3.Connection, user_id: str) -> dict:
    row = connection.execute(
        "SELECT id, username, name, role, department, is_active "
        "FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    if row is None:
        return {"ok": False, "error": "用户不存在", "code": "user_not_found"}
    return {"ok": True, "user": dict(row)}


def get_user_by_username(
    connection: sqlite3.Connection, username: str
) -> sqlite3.Row | None:
    """Return the auth record for login; never expose password_hash to API clients."""
    return connection.execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def record_audit(
    connection: sqlite3.Connection,
    actor_user_id: str | None,
    action: str,
    *,
    actor_username: str | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    result: str = "success",
    details: dict | None = None,
    thread_id: str | None = None,
) -> int:
    """Insert an audit row. The caller owns the transaction/commit."""
    if actor_username is None and actor_user_id:
        row = connection.execute(
            "SELECT username FROM users WHERE id = ?", (actor_user_id,)
        ).fetchone()
        actor_username = row["username"] if row else None

    payload = (
        json.dumps(details, ensure_ascii=False, default=str)
        if details is not None
        else None
    )
    cursor = connection.execute(
        "INSERT INTO audit_logs("
        "created_at, actor_user_id, actor_username, action, resource_type, "
        "resource_id, result, details, thread_id"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
            actor_user_id,
            actor_username,
            action,
            resource_type,
            resource_id,
            result,
            payload,
            thread_id,
        ),
    )
    return int(cursor.lastrowid)


def list_audit_logs(
    connection: sqlite3.Connection,
    *,
    actor_user_id: str | None = None,
    include_all: bool = False,
    limit: int = 50,
    action: str | None = None,
) -> list[dict]:
    """Return newest audit rows first, optionally restricted to one actor."""
    limit = max(1, min(int(limit), 200))
    conditions = []
    params: list[object] = []
    if not include_all:
        conditions.append("a.actor_user_id = ?")
        params.append(actor_user_id)
    if action:
        conditions.append("a.action = ?")
        params.append(action)
    where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    rows = connection.execute(
        "SELECT a.*, u.name AS actor_name FROM audit_logs a "
        "LEFT JOIN users u ON u.id = a.actor_user_id"
        f"{where} ORDER BY a.id DESC LIMIT ?",
        (*params, limit),
    ).fetchall()

    logs = []
    for row in rows:
        item = dict(row)
        if item["details"]:
            try:
                item["details"] = json.loads(item["details"])
            except json.JSONDecodeError:
                pass
        created_at = item.get("created_at")
        if created_at:
            try:
                item["created_at_display"] = datetime.fromisoformat(created_at).astimezone().strftime(
                    "%Y-%m-%d %H:%M:%S"
                )
            except ValueError:
                item["created_at_display"] = created_at
        logs.append(item)
    return logs


def check_eligibility(
    connection: sqlite3.Connection, user_id: str, equipment_id: str
) -> dict:
    user = get_user(connection, user_id)
    if not user["ok"]:
        return user
    equipment = get_equipment(connection, equipment_id)
    if not equipment["ok"]:
        return equipment
    item = equipment["equipment"]
    if item["status"] != "available":
        return {
            "ok": True,
            "eligible": False,
            "user_id": user_id,
            "equipment_id": equipment_id,
            "required_cert": item["required_cert"],
            "certifications": [],
            "missing_certifications": [item["required_cert"]],
            "message": f"设备当前状态为 {item['status']}，暂不可预约",
        }
    certifications = [
        row["cert_code"]
        for row in connection.execute(
            "SELECT cert_code FROM certifications WHERE user_id = ?", (user_id,)
        ).fetchall()
    ]
    missing = [] if item["required_cert"] in certifications else [item["required_cert"]]
    return {
        "ok": True,
        "eligible": not missing,
        "user_id": user_id,
        "equipment_id": equipment_id,
        "required_cert": item["required_cert"],
        "certifications": certifications,
        "missing_certifications": missing,
        "message": (
            "已具备使用该设备的培训资质"
            if not missing
            else f"缺少培训资质：{item['required_cert']}"
        ),
    }


def list_available_slots(
    connection: sqlite3.Connection,
    equipment_id: str,
    booking_date: str,
    user_id: str | None = None,
) -> dict:
    equipment = get_equipment(connection, equipment_id)
    if not equipment["ok"]:
        return equipment
    item = equipment["equipment"]
    if item["status"] != "available":
        return {"ok": False, "error": "设备当前不可预约", "code": "equipment_unavailable"}
    valid, message = _validate_slot(booking_date, SLOT_STARTS[0])
    if not valid:
        return {"ok": False, "error": message, "code": "invalid_date"}

    bookings = connection.execute(
        "SELECT start_time, end_time FROM bookings "
        "WHERE equipment_id = ? AND booking_date = ? AND status = 'confirmed'",
        (equipment_id, booking_date),
    ).fetchall()
    slots = []
    for start in SLOT_STARTS:
        end = _slot_end(start)
        occupied = any(
            row["start_time"] < end and row["end_time"] > start for row in bookings
        )
        slots.append({"start": start, "end": end, "available": not occupied})

    result = {
        "ok": True,
        "equipment_id": equipment_id,
        "equipment_name": item["name"],
        "date": booking_date,
        "slot_minutes": SLOT_MINUTES,
        "slots": slots,
    }
    if user_id:
        result["eligibility"] = check_eligibility(connection, user_id, equipment_id)
    return result


def _overlap(
    connection: sqlite3.Connection,
    equipment_id: str,
    booking_date: str,
    start_time: str,
    end_time: str,
    exclude_booking_id: str | None = None,
) -> bool:
    sql = (
        "SELECT 1 FROM bookings WHERE equipment_id = ? AND booking_date = ? "
        "AND status = 'confirmed' AND start_time < ? AND end_time > ?"
    )
    params: list[str] = [equipment_id, booking_date, end_time, start_time]
    if exclude_booking_id:
        sql += " AND id <> ?"
        params.append(exclude_booking_id)
    return connection.execute(sql, params).fetchone() is not None


def list_user_bookings(connection: sqlite3.Connection, user_id: str) -> dict:
    rows = connection.execute(
        "SELECT b.*, e.name AS equipment_name FROM bookings b "
        "JOIN equipment e ON e.id = b.equipment_id "
        "WHERE b.user_id = ? ORDER BY b.booking_date, b.start_time",
        (user_id,),
    ).fetchall()
    return {"ok": True, "items": [_booking_dict(row) for row in rows]}


def create_booking(
    connection: sqlite3.Connection,
    user_id: str,
    equipment_id: str,
    booking_date: str,
    start_time: str,
    purpose: str,
) -> dict:
    equipment = get_equipment(connection, equipment_id)
    if not equipment["ok"]:
        return equipment
    item = equipment["equipment"]
    if item["status"] != "available":
        return {
            "ok": False,
            "error": f"设备当前状态为 {item['status']}，不能预约",
            "code": "equipment_unavailable",
        }
    eligibility = check_eligibility(connection, user_id, equipment_id)
    if not eligibility.get("ok"):
        return eligibility
    if not eligibility["eligible"]:
        return {
            "ok": False,
            "error": eligibility["message"],
            "code": "not_eligible",
            "missing_certifications": eligibility["missing_certifications"],
        }
    valid, message = _validate_slot(booking_date, start_time)
    if not valid:
        return {"ok": False, "error": message, "code": "invalid_slot"}
    end_time = _slot_end(start_time)
    if _overlap(connection, equipment_id, booking_date, start_time, end_time):
        return {"ok": False, "error": "该时段已被预约，请换一个可用时段", "code": "slot_conflict"}

    booking_id = f"bk-{uuid4().hex[:8]}"
    connection.execute(
        "INSERT INTO bookings(id, user_id, equipment_id, booking_date, start_time, end_time, purpose, status, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 'confirmed', ?)",
        (
            booking_id,
            user_id,
            equipment_id,
            booking_date,
            start_time,
            end_time,
            purpose,
            date.today().isoformat(),
        ),
    )
    record_audit(
        connection,
        user_id,
        "booking.created",
        resource_type="booking",
        resource_id=booking_id,
        details={
            "equipment_id": equipment_id,
            "equipment_name": item["name"],
            "booking_date": booking_date,
            "start_time": start_time,
            "end_time": end_time,
            "purpose": purpose,
        },
    )
    connection.commit()
    row = connection.execute(
        "SELECT b.*, e.name AS equipment_name FROM bookings b "
        "JOIN equipment e ON e.id = b.equipment_id WHERE b.id = ?",
        (booking_id,),
    ).fetchone()
    return {"ok": True, "booking": _booking_dict(row)}


def cancel_booking(
    connection: sqlite3.Connection, user_id: str, booking_id: str
) -> dict:
    row = connection.execute(
        "SELECT b.*, e.name AS equipment_name FROM bookings b "
        "JOIN equipment e ON e.id = b.equipment_id WHERE b.id = ?",
        (booking_id,),
    ).fetchone()
    if row is None:
        return {"ok": False, "error": "预约不存在", "code": "booking_not_found"}
    if row["user_id"] != user_id:
        return {"ok": False, "error": "不能取消其他用户的预约", "code": "forbidden"}
    if row["status"] != "confirmed":
        return {"ok": False, "error": "该预约当前不能取消", "code": "invalid_status"}
    connection.execute(
        "UPDATE bookings SET status = 'cancelled' WHERE id = ? AND user_id = ?",
        (booking_id, user_id),
    )
    record_audit(
        connection,
        user_id,
        "booking.cancelled",
        resource_type="booking",
        resource_id=booking_id,
        details={
            "equipment_id": row["equipment_id"],
            "equipment_name": row["equipment_name"],
            "booking_date": row["booking_date"],
            "start_time": row["start_time"],
            "end_time": row["end_time"],
        },
    )
    connection.commit()
    row = connection.execute(
        "SELECT b.*, e.name AS equipment_name FROM bookings b "
        "JOIN equipment e ON e.id = b.equipment_id WHERE b.id = ?",
        (booking_id,),
    ).fetchone()
    return {"ok": True, "booking": _booking_dict(row)}


def reschedule_booking(
    connection: sqlite3.Connection,
    user_id: str,
    booking_id: str,
    booking_date: str,
    start_time: str,
) -> dict:
    row = connection.execute(
        "SELECT * FROM bookings WHERE id = ?", (booking_id,)
    ).fetchone()
    if row is None:
        return {"ok": False, "error": "预约不存在", "code": "booking_not_found"}
    if row["user_id"] != user_id:
        return {"ok": False, "error": "不能修改其他用户的预约", "code": "forbidden"}
    if row["status"] != "confirmed":
        return {"ok": False, "error": "该预约当前不能改期", "code": "invalid_status"}
    valid, message = _validate_slot(booking_date, start_time)
    if not valid:
        return {"ok": False, "error": message, "code": "invalid_slot"}
    end_time = _slot_end(start_time)
    if _overlap(
        connection,
        row["equipment_id"],
        booking_date,
        start_time,
        end_time,
        exclude_booking_id=booking_id,
    ):
        return {"ok": False, "error": "新时段已被占用，请换一个可用时段", "code": "slot_conflict"}
    connection.execute(
        "UPDATE bookings SET booking_date = ?, start_time = ?, end_time = ? "
        "WHERE id = ? AND user_id = ? AND status = 'confirmed'",
        (booking_date, start_time, end_time, booking_id, user_id),
    )
    record_audit(
        connection,
        user_id,
        "booking.rescheduled",
        resource_type="booking",
        resource_id=booking_id,
        details={
            "equipment_id": row["equipment_id"],
            "old_date": row["booking_date"],
            "old_start_time": row["start_time"],
            "old_end_time": row["end_time"],
            "new_date": booking_date,
            "new_start_time": start_time,
            "new_end_time": end_time,
        },
    )
    connection.commit()
    updated = connection.execute(
        "SELECT b.*, e.name AS equipment_name FROM bookings b "
        "JOIN equipment e ON e.id = b.equipment_id WHERE b.id = ?",
        (booking_id,),
    ).fetchone()
    return {"ok": True, "booking": _booking_dict(updated)}
