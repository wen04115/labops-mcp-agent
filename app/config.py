from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env", encoding="utf-8-sig")

CHAT_MODEL = os.getenv("CHAT_MODEL", "deepseek-v4-flash")
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL") or None
DEFAULT_USER_ID = os.getenv("LABOPS_USER_ID", "u1")
DANGEROUS_TOOLS = frozenset(
    {"create_booking", "cancel_booking", "reschedule_booking"}
)
