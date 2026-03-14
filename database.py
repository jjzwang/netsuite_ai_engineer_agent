# =============================================================================
# Database — SQLite Interview State
# =============================================================================
# Replaces the Slack Datastore with a local SQLite database for simplicity.
# One record per Slack thread (thread_id = primary key).
#
# Status lifecycle:
#   INTERVIEW → VERIFY → PROCESSING → READY
#                 ↓                      ↗
#               (Edit) → INTERVIEW ────→
#                 ↓
#              ESCALATED

import json
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

DB_PATH = "interview_state.db"

# Thread-local storage for connections (SQLite is not thread-safe by default)
_local = threading.local()


def _get_conn() -> sqlite3.Connection:
    """Get a thread-local SQLite connection."""
    if not hasattr(_local, "conn") or _local.conn is None:
        _local.conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _local.conn.row_factory = sqlite3.Row
        _local.conn.execute("PRAGMA journal_mode=WAL")
    return _local.conn


def init_db() -> None:
    """Create the interview_state table if it doesn't exist."""
    conn = _get_conn()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS interview_state (
            thread_id       TEXT PRIMARY KEY,
            channel_id      TEXT NOT NULL,
            user_id         TEXT NOT NULL,
            user_email      TEXT DEFAULT '',
            user_jira_id    TEXT DEFAULT '',
            user_display_name TEXT DEFAULT 'Unknown User',
            status          TEXT NOT NULL DEFAULT 'INTERVIEW',
            pillars_json    TEXT DEFAULT '{}',
            message_history TEXT DEFAULT '[]',
            attempts        INTEGER DEFAULT 0,
            created_at      TEXT NOT NULL,
            updated_at      TEXT NOT NULL
        )
    """)
    conn.commit()


# ─── Data Class ──────────────────────────────────────────────────────────────

@dataclass
class InterviewState:
    thread_id: str
    channel_id: str
    user_id: str
    user_email: str = ""
    user_jira_id: str = ""
    user_display_name: str = "Unknown User"
    status: str = "INTERVIEW"
    pillars_json: str = "{}"
    message_history: str = "[]"
    attempts: int = 0
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def get_history(self) -> list[dict]:
        """Parse message_history JSON into a list of dicts."""
        try:
            return json.loads(self.message_history)
        except (json.JSONDecodeError, TypeError):
            return []

    def set_history(self, history: list[dict]) -> None:
        """Serialize conversation history to JSON."""
        self.message_history = json.dumps(history)

    def get_pillars(self) -> dict:
        try:
            return json.loads(self.pillars_json)
        except (json.JSONDecodeError, TypeError):
            return {}

    def set_pillars(self, pillars: dict) -> None:
        self.pillars_json = json.dumps(pillars)


# ─── CRUD Operations ────────────────────────────────────────────────────────

def get_state(thread_id: str) -> Optional[InterviewState]:
    """Retrieve interview state by thread_id."""
    conn = _get_conn()
    row = conn.execute(
        "SELECT * FROM interview_state WHERE thread_id = ?", (thread_id,)
    ).fetchone()
    if row is None:
        return None
    return InterviewState(**dict(row))


def create_state(state: InterviewState) -> None:
    """Insert a new interview state record."""
    conn = _get_conn()
    conn.execute(
        """
        INSERT INTO interview_state
            (thread_id, channel_id, user_id, user_email, user_jira_id,
             user_display_name, status, pillars_json, message_history,
             attempts, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            state.thread_id,
            state.channel_id,
            state.user_id,
            state.user_email,
            state.user_jira_id,
            state.user_display_name,
            state.status,
            state.pillars_json,
            state.message_history,
            state.attempts,
            state.created_at,
            state.updated_at,
        ),
    )
    conn.commit()


def update_state(thread_id: str, **updates) -> None:
    """Update specific fields on an existing interview state record."""
    if not updates:
        return
    updates["updated_at"] = datetime.now(timezone.utc).isoformat()
    set_clause = ", ".join(f"{k} = ?" for k in updates)
    values = list(updates.values()) + [thread_id]
    conn = _get_conn()
    conn.execute(
        f"UPDATE interview_state SET {set_clause} WHERE thread_id = ?",
        values,
    )
    conn.commit()
