"""SQLite persistence for SupportPilot (full schema aligned with PDF Section 9)."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from .config import DB_PATH


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS tickets (
                ticket_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                subject TEXT NOT NULL,
                body TEXT NOT NULL,
                language TEXT,
                queue TEXT,
                priority TEXT,
                ticket_type TEXT,
                tags_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'classified',
                workflow_status TEXT NOT NULL DEFAULT 'Open',
                escalated INTEGER NOT NULL DEFAULT 0,
                response_draft TEXT,
                sources_json TEXT NOT NULL DEFAULT '[]',
                predictions_json TEXT NOT NULL DEFAULT '{}',
                model_status TEXT,
                requester_name TEXT,
                requester_email TEXT,
                business_impact TEXT NOT NULL DEFAULT 'medium',
                contact_method TEXT NOT NULL DEFAULT 'Email',
                confidence_score REAL DEFAULT 0.0,
                agent_trace_json TEXT NOT NULL DEFAULT '[]',
                processing_time_ms REAL DEFAULT 0.0
            )
        """)

        # Migrate databases created by earlier SupportPilot versions without losing tickets.
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(tickets)")}
        migrations = {
            "workflow_status": "TEXT NOT NULL DEFAULT 'Open'",
            "predictions_json": "TEXT NOT NULL DEFAULT '{}'",
            "requester_name": "TEXT",
            "requester_email": "TEXT",
            "business_impact": "TEXT NOT NULL DEFAULT 'medium'",
            "contact_method": "TEXT NOT NULL DEFAULT 'Email'",
            "confidence_score": "REAL DEFAULT 0.0",
            "agent_trace_json": "TEXT NOT NULL DEFAULT '[]'",
            "processing_time_ms": "REAL DEFAULT 0.0",
        }
        for column, definition in migrations.items():
            if column not in existing:
                conn.execute(f"ALTER TABLE tickets ADD COLUMN {column} {definition}")

        # PDF Section 9: Ticket_Responses
        conn.execute("""
            CREATE TABLE IF NOT EXISTS ticket_responses (
                response_id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticket_id TEXT NOT NULL,
                generated_response TEXT NOT NULL,
                confidence_score REAL NOT NULL DEFAULT 0.0,
                agent_trace_json TEXT NOT NULL DEFAULT '[]',
                generated_at TEXT NOT NULL,
                FOREIGN KEY (ticket_id) REFERENCES tickets(ticket_id) ON DELETE CASCADE
            )
        """)

        # PDF Section 9: Jira_Tickets
        conn.execute("""
            CREATE TABLE IF NOT EXISTS jira_tickets (
                jira_id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticket_id TEXT NOT NULL UNIQUE,
                jira_issue_key TEXT NOT NULL UNIQUE,
                jira_issue_id TEXT,
                jira_status TEXT NOT NULL DEFAULT 'To Do',
                jira_url TEXT,
                assignee TEXT,
                priority TEXT,
                last_updated TEXT NOT NULL,
                FOREIGN KEY (ticket_id) REFERENCES tickets(ticket_id) ON DELETE CASCADE
            )
        """)

        # PDF Section 9: Escalations
        conn.execute("""
            CREATE TABLE IF NOT EXISTS escalations (
                escalation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticket_id TEXT NOT NULL,
                assigned_team TEXT NOT NULL,
                escalation_reason TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Open',
                created_at TEXT NOT NULL,
                FOREIGN KEY (ticket_id) REFERENCES tickets(ticket_id) ON DELETE CASCADE
            )
        """)

        # PDF Section 9: Activity_Logs
        conn.execute("""
            CREATE TABLE IF NOT EXISTS activity_logs (
                log_id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticket_id TEXT NOT NULL,
                action TEXT NOT NULL,
                performed_by TEXT NOT NULL,
                details_json TEXT NOT NULL DEFAULT '{}',
                timestamp TEXT NOT NULL,
                FOREIGN KEY (ticket_id) REFERENCES tickets(ticket_id) ON DELETE CASCADE
            )
        """)

        # Email automation audit log
        conn.execute("""
            CREATE TABLE IF NOT EXISTS email_logs (
                email_id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticket_id TEXT NOT NULL,
                recipient TEXT NOT NULL,
                subject TEXT NOT NULL,
                event_type TEXT NOT NULL DEFAULT 'manual',
                status TEXT NOT NULL DEFAULT 'sent',
                error_message TEXT,
                sent_at TEXT NOT NULL,
                FOREIGN KEY (ticket_id) REFERENCES tickets(ticket_id) ON DELETE CASCADE
            )
        """)

        conn.execute("CREATE INDEX IF NOT EXISTS idx_tickets_created_at ON tickets(created_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tickets_queue ON tickets(queue)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tickets_workflow_status ON tickets(workflow_status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_jira_ticket_id ON jira_tickets(ticket_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_jira_issue_key ON jira_tickets(jira_issue_key)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_escalations_ticket_id ON escalations(ticket_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_activity_ticket_id ON activity_logs(ticket_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_email_logs_ticket_id ON email_logs(ticket_id)")
        # Milestone 4: User Satisfaction Feedback
        conn.execute("""
            CREATE TABLE IF NOT EXISTS ticket_feedback (
                feedback_id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticket_id TEXT NOT NULL,
                rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
                satisfied INTEGER NOT NULL DEFAULT 1,
                comment TEXT,
                submitted_at TEXT NOT NULL,
                FOREIGN KEY (ticket_id) REFERENCES tickets(ticket_id) ON DELETE CASCADE
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_feedback_ticket_id ON ticket_feedback(ticket_id)")



def save_ticket(ticket: dict[str, Any]) -> None:
    now = _utc_now()
    init_db()
    with connect() as conn:
        conn.execute("""
            INSERT INTO tickets (
                ticket_id, created_at, subject, body, language, queue, priority,
                ticket_type, tags_json, status, workflow_status, escalated,
                response_draft, sources_json, predictions_json, model_status,
                requester_name, requester_email, business_impact, contact_method,
                confidence_score, agent_trace_json, processing_time_ms
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(ticket_id) DO UPDATE SET
                subject=excluded.subject,
                body=excluded.body,
                language=excluded.language,
                queue=excluded.queue,
                priority=excluded.priority,
                ticket_type=excluded.ticket_type,
                tags_json=excluded.tags_json,
                status=excluded.status,
                escalated=excluded.escalated,
                response_draft=COALESCE(excluded.response_draft, tickets.response_draft),
                sources_json=excluded.sources_json,
                predictions_json=excluded.predictions_json,
                model_status=excluded.model_status,
                requester_name=COALESCE(excluded.requester_name, tickets.requester_name),
                requester_email=COALESCE(excluded.requester_email, tickets.requester_email),
                business_impact=excluded.business_impact,
                contact_method=excluded.contact_method,
                confidence_score=excluded.confidence_score,
                agent_trace_json=excluded.agent_trace_json,
                processing_time_ms=excluded.processing_time_ms
        """, (
            ticket["ticket_id"],
            ticket.get("created_at", now),
            ticket.get("subject", ""),
            ticket.get("body", ""),
            ticket.get("language", "auto"),
            ticket.get("queue"),
            ticket.get("priority"),
            ticket.get("type"),
            json.dumps(ticket.get("tags", []), ensure_ascii=False),
            ticket.get("status", "classified"),
            ticket.get("workflow_status", "Open"),
            int(bool(ticket.get("escalated", False))),
            ticket.get("response_draft"),
            json.dumps(ticket.get("sources", []), ensure_ascii=False),
            json.dumps(ticket.get("predictions", {}), ensure_ascii=False),
            ticket.get("model_status", "unknown"),
            ticket.get("requester_name"),
            ticket.get("requester_email"),
            ticket.get("business_impact", "medium"),
            ticket.get("contact_method", "Email"),
            float(ticket.get("confidence_score") or 0.0),
            json.dumps(ticket.get("agent_trace", []), ensure_ascii=False),
            float(ticket.get("processing_time_ms") or 0.0),
        ))


def _decode_ticket(row: sqlite3.Row, conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    result = dict(row)
    result["tags"] = json.loads(result.pop("tags_json", "[]") or "[]")
    result["sources"] = json.loads(result.pop("sources_json", "[]") or "[]")
    result["predictions"] = json.loads(result.pop("predictions_json", "{}") or "{}")
    result["agent_trace"] = json.loads(result.pop("agent_trace_json", "[]") or "[]")
    result["escalated"] = bool(result.get("escalated"))
    if conn is not None:
        jira_row = conn.execute(
            "SELECT * FROM jira_tickets WHERE ticket_id=?", (result["ticket_id"],)
        ).fetchone()
        result["jira_ticket"] = dict(jira_row) if jira_row else None
        esc_row = conn.execute(
            "SELECT * FROM escalations WHERE ticket_id=? ORDER BY created_at DESC LIMIT 1",
            (result["ticket_id"],),
        ).fetchone()
        result["escalation"] = dict(esc_row) if esc_row else None
    return result


def get_ticket(ticket_id: str) -> dict[str, Any] | None:
    init_db()
    with connect() as conn:
        row = conn.execute("SELECT * FROM tickets WHERE ticket_id=?", (ticket_id,)).fetchone()
        return _decode_ticket(row, conn) if row else None


def list_tickets(limit: int = 250) -> list[dict[str, Any]]:
    init_db()
    limit = max(1, min(int(limit), 1000))
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM tickets ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [_decode_ticket(row, conn) for row in rows]


def update_workflow_status(ticket_id: str, status: str) -> bool:
    init_db()
    with connect() as conn:
        cursor = conn.execute(
            "UPDATE tickets SET workflow_status=? WHERE ticket_id=?", (status, ticket_id)
        )
    return cursor.rowcount > 0


# ---------------------------------------------------------------------------
# Ticket Responses (PDF Section 9)
# ---------------------------------------------------------------------------
def save_ticket_response(
    ticket_id: str,
    generated_response: str,
    confidence_score: float = 0.0,
    agent_trace: list[dict[str, Any]] | None = None,
) -> int:
    init_db()
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO ticket_responses (ticket_id, generated_response, confidence_score, agent_trace_json, generated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                ticket_id,
                generated_response,
                float(confidence_score),
                json.dumps(agent_trace or [], ensure_ascii=False),
                _utc_now(),
            ),
        )
        return int(cur.lastrowid)


# ---------------------------------------------------------------------------
# Jira Tickets (PDF Section 9)
# ---------------------------------------------------------------------------
def save_jira_ticket(
    ticket_id: str,
    jira_issue_key: str,
    jira_status: str = "To Do",
    jira_url: str | None = None,
    jira_issue_id: str | None = None,
    assignee: str | None = None,
    priority: str | None = None,
) -> dict[str, Any]:
    init_db()
    now = _utc_now()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO jira_tickets (
                ticket_id, jira_issue_key, jira_issue_id, jira_status, jira_url, assignee, priority, last_updated
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(ticket_id) DO UPDATE SET
                jira_issue_key=excluded.jira_issue_key,
                jira_issue_id=COALESCE(excluded.jira_issue_id, jira_tickets.jira_issue_id),
                jira_status=excluded.jira_status,
                jira_url=COALESCE(excluded.jira_url, jira_tickets.jira_url),
                assignee=COALESCE(excluded.assignee, jira_tickets.assignee),
                priority=COALESCE(excluded.priority, jira_tickets.priority),
                last_updated=excluded.last_updated
            """,
            (ticket_id, jira_issue_key, jira_issue_id, jira_status, jira_url, assignee, priority, now),
        )
        row = conn.execute(
            "SELECT * FROM jira_tickets WHERE ticket_id=?", (ticket_id,)
        ).fetchone()
    return dict(row)


def get_jira_by_ticket_id(ticket_id: str) -> dict[str, Any] | None:
    init_db()
    with connect() as conn:
        row = conn.execute("SELECT * FROM jira_tickets WHERE ticket_id=?", (ticket_id,)).fetchone()
    return dict(row) if row else None


def get_jira_by_issue_key(jira_issue_key: str) -> dict[str, Any] | None:
    init_db()
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM jira_tickets WHERE jira_issue_key=?", (jira_issue_key,)
        ).fetchone()
    return dict(row) if row else None


def update_jira_status(jira_issue_key: str, jira_status: str, assignee: str | None = None) -> dict[str, Any] | None:
    init_db()
    now = _utc_now()
    with connect() as conn:
        if assignee is not None:
            conn.execute(
                "UPDATE jira_tickets SET jira_status=?, assignee=?, last_updated=? WHERE jira_issue_key=?",
                (jira_status, assignee, now, jira_issue_key),
            )
        else:
            conn.execute(
                "UPDATE jira_tickets SET jira_status=?, last_updated=? WHERE jira_issue_key=?",
                (jira_status, now, jira_issue_key),
            )
        row = conn.execute(
            "SELECT * FROM jira_tickets WHERE jira_issue_key=?", (jira_issue_key,)
        ).fetchone()
    return dict(row) if row else None


def list_jira_tickets(limit: int = 100) -> list[dict[str, Any]]:
    init_db()
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT j.*, t.subject, t.workflow_status, t.queue
            FROM jira_tickets j
            JOIN tickets t ON t.ticket_id = j.ticket_id
            ORDER BY j.last_updated DESC LIMIT ?
            """,
            (max(1, min(int(limit), 500)),),
        ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Escalations (PDF Section 9)
# ---------------------------------------------------------------------------
def save_escalation(
    ticket_id: str,
    assigned_team: str,
    escalation_reason: str,
    status: str = "Open",
) -> dict[str, Any]:
    init_db()
    now = _utc_now()
    with connect() as conn:
        existing = conn.execute(
            "SELECT * FROM escalations WHERE ticket_id=? AND status!='Resolved' ORDER BY created_at DESC LIMIT 1",
            (ticket_id,),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE escalations SET assigned_team=?, escalation_reason=?, status=? WHERE escalation_id=?",
                (assigned_team, escalation_reason, status, existing["escalation_id"]),
            )
            esc_id = existing["escalation_id"]
        else:
            cur = conn.execute(
                """
                INSERT INTO escalations (ticket_id, assigned_team, escalation_reason, status, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (ticket_id, assigned_team, escalation_reason, status, now),
            )
            esc_id = cur.lastrowid
        row = conn.execute("SELECT * FROM escalations WHERE escalation_id=?", (esc_id,)).fetchone()
    return dict(row)


def list_escalations(limit: int = 100) -> list[dict[str, Any]]:
    init_db()
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT e.*, t.subject, t.priority, t.workflow_status, j.jira_issue_key, j.jira_url, j.jira_status
            FROM escalations e
            JOIN tickets t ON t.ticket_id = e.ticket_id
            LEFT JOIN jira_tickets j ON j.ticket_id = e.ticket_id
            ORDER BY e.created_at DESC LIMIT ?
            """,
            (max(1, min(int(limit), 500)),),
        ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Activity Logs (PDF Section 9)
# ---------------------------------------------------------------------------
def log_activity(
    ticket_id: str,
    action: str,
    performed_by: str,
    details: dict[str, Any] | None = None,
) -> int:
    init_db()
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO activity_logs (ticket_id, action, performed_by, details_json, timestamp)
            VALUES (?, ?, ?, ?, ?)
            """,
            (ticket_id, action, performed_by, json.dumps(details or {}, ensure_ascii=False), _utc_now()),
        )
        return int(cur.lastrowid)


def get_activity_logs(ticket_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    init_db()
    limit = max(1, min(int(limit), 500))
    with connect() as conn:
        if ticket_id:
            rows = conn.execute(
                "SELECT * FROM activity_logs WHERE ticket_id=? ORDER BY timestamp DESC LIMIT ?",
                (ticket_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM activity_logs ORDER BY timestamp DESC LIMIT ?",
                (limit,),
            ).fetchall()
    decoded = []
    for r in rows:
        item = dict(r)
        item["details"] = json.loads(item.pop("details_json", "{}") or "{}")
        decoded.append(item)
    return decoded


# ---------------------------------------------------------------------------
# Email Logs (SMTP Automation Audit)
# ---------------------------------------------------------------------------
def log_email(
    ticket_id: str,
    recipient: str,
    subject: str,
    event_type: str = "manual",
    status: str = "sent",
    error_message: str | None = None,
) -> int:
    init_db()
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO email_logs (ticket_id, recipient, subject, event_type, status, error_message, sent_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (ticket_id, recipient, subject, event_type, status, error_message, _utc_now()),
        )
        return int(cur.lastrowid)


def list_email_logs(ticket_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    init_db()
    limit = max(1, min(int(limit), 500))
    with connect() as conn:
        if ticket_id:
            rows = conn.execute(
                "SELECT * FROM email_logs WHERE ticket_id=? ORDER BY sent_at DESC LIMIT ?",
                (ticket_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM email_logs ORDER BY sent_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
    return [dict(r) for r in rows]




# ---------------------------------------------------------------------------
# Milestone 4: Escalation Updates, User Satisfaction Feedback & CSV Export
# ---------------------------------------------------------------------------
def update_escalation_status(escalation_id: int, status: str) -> dict[str, Any] | None:
    init_db()
    with connect() as conn:
        cur = conn.execute(
            "UPDATE escalations SET status=? WHERE escalation_id=?",
            (status, int(escalation_id)),
        )
        if cur.rowcount == 0:
            return None
        row = conn.execute(
            "SELECT * FROM escalations WHERE escalation_id=?", (int(escalation_id),)
        ).fetchone()
    return dict(row) if row else None


def save_feedback(
    ticket_id: str,
    rating: int,
    satisfied: bool | None = None,
    comment: str | None = None,
) -> dict[str, Any]:
    init_db()
    is_satisfied = (rating >= 4) if satisfied is None else bool(satisfied)
    now = _utc_now()
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO ticket_feedback (ticket_id, rating, satisfied, comment, submitted_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (ticket_id, int(rating), int(is_satisfied), comment, now),
        )
        row = conn.execute(
            "SELECT * FROM ticket_feedback WHERE feedback_id=?", (cur.lastrowid,)
        ).fetchone()
    result = dict(row)
    result["satisfied"] = bool(result["satisfied"])
    return result


def list_feedback(ticket_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    init_db()
    limit = max(1, min(int(limit), 500))
    with connect() as conn:
        if ticket_id:
            rows = conn.execute(
                "SELECT * FROM ticket_feedback WHERE ticket_id=? ORDER BY submitted_at DESC LIMIT ?",
                (ticket_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM ticket_feedback ORDER BY submitted_at DESC LIMIT ?", (limit,)
            ).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        item["satisfied"] = bool(item["satisfied"])
        out.append(item)
    return out


def export_tickets_csv() -> str:
    import csv
    import io

    init_db()
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT t.ticket_id, t.created_at, t.subject, t.queue, t.priority,
                   t.business_impact, t.workflow_status, t.escalated,
                   t.confidence_score, t.processing_time_ms,
                   t.requester_name, t.requester_email,
                   j.jira_issue_key, j.jira_status,
                   (SELECT AVG(rating) FROM ticket_feedback f WHERE f.ticket_id = t.ticket_id) AS avg_rating
            FROM tickets t
            LEFT JOIN jira_tickets j ON j.ticket_id = t.ticket_id
            ORDER BY t.created_at DESC
            """
        ).fetchall()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "ticket_id", "created_at", "subject", "queue", "priority",
        "business_impact", "workflow_status", "escalated",
        "confidence_score", "processing_time_ms",
        "requester_name", "requester_email",
        "jira_issue_key", "jira_status", "avg_rating",
    ])
    for r in rows:
        writer.writerow([
            r["ticket_id"], r["created_at"], r["subject"], r["queue"] or "",
            r["priority"] or "", r["business_impact"] or "", r["workflow_status"] or "",
            bool(r["escalated"]), r["confidence_score"] or 0.0, r["processing_time_ms"] or 0.0,
            r["requester_name"] or "", r["requester_email"] or "",
            r["jira_issue_key"] or "", r["jira_status"] or "",
            round(r["avg_rating"], 2) if r["avg_rating"] is not None else "",
        ])
    return buf.getvalue()

# ---------------------------------------------------------------------------
# Analytics (PDF Milestone 4 Dashboard Metrics)
# ---------------------------------------------------------------------------
def get_analytics() -> dict[str, Any]:
    from datetime import timedelta

    init_db()
    now_utc = datetime.now(timezone.utc)
    today_prefix = now_utc.strftime("%Y-%m-%d")
    with connect() as conn:
        total = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
        tickets_today = conn.execute(
            "SELECT COUNT(*) FROM tickets WHERE created_at LIKE ?", (f"{today_prefix}%",)
        ).fetchone()[0]
        resolved_tickets = conn.execute(
            "SELECT COUNT(*) FROM tickets WHERE workflow_status='Resolved'"
        ).fetchone()[0]
        escalated = conn.execute("SELECT COUNT(*) FROM tickets WHERE escalated=1").fetchone()[0]
        ai_resolved = conn.execute(
            "SELECT COUNT(*) FROM tickets WHERE escalated=0 AND response_draft IS NOT NULL AND response_draft != ''"
        ).fetchone()[0]
        avg_ms = conn.execute(
            "SELECT AVG(processing_time_ms) FROM tickets WHERE processing_time_ms > 0"
        ).fetchone()[0] or 0.0
        timed_total = conn.execute(
            "SELECT COUNT(*) FROM tickets WHERE processing_time_ms > 0"
        ).fetchone()[0]
        under_5s = conn.execute(
            "SELECT COUNT(*) FROM tickets WHERE processing_time_ms > 0 AND processing_time_ms < 5000"
        ).fetchone()[0]
        jira_synced = conn.execute("SELECT COUNT(*) FROM jira_tickets").fetchone()[0]
        emails_total = conn.execute("SELECT COUNT(*) FROM email_logs WHERE status='sent'").fetchone()[0]
        emails_today = conn.execute(
            "SELECT COUNT(*) FROM email_logs WHERE status='sent' AND sent_at LIKE ?",
            (f"{today_prefix}%",),
        ).fetchone()[0]
        last_jira_sync = conn.execute(
            "SELECT MAX(last_updated) FROM jira_tickets"
        ).fetchone()[0]
        pending_validation = conn.execute(
            "SELECT COUNT(*) FROM tickets WHERE workflow_status='In Progress'"
        ).fetchone()[0]

        fb_total = conn.execute("SELECT COUNT(*) FROM ticket_feedback").fetchone()[0]
        fb_satisfied = conn.execute(
            "SELECT COUNT(*) FROM ticket_feedback WHERE satisfied=1"
        ).fetchone()[0]
        avg_rating = conn.execute(
            "SELECT AVG(rating) FROM ticket_feedback"
        ).fetchone()[0]

        # 7-day ticket volume & resolution trend
        daily_volume = []
        for offset in range(6, -1, -1):
            day = now_utc - timedelta(days=offset)
            day_str = day.strftime("%Y-%m-%d")
            day_label = day.strftime("%a")
            rec = conn.execute(
                "SELECT COUNT(*) FROM tickets WHERE created_at LIKE ?", (f"{day_str}%",)
            ).fetchone()[0]
            res = conn.execute(
                "SELECT COUNT(*) FROM tickets WHERE created_at LIKE ? AND (workflow_status='Resolved' OR (escalated=0 AND response_draft IS NOT NULL))",
                (f"{day_str}%",),
            ).fetchone()[0]
            daily_volume.append({"date": day_str, "label": day_label, "received": rec, "resolved": res})

        statuses = [dict(r) for r in conn.execute(
            "SELECT workflow_status AS status, COUNT(*) AS count FROM tickets GROUP BY workflow_status ORDER BY count DESC"
        )]
        queues = [dict(r) for r in conn.execute(
            "SELECT COALESCE(queue, 'unavailable') AS queue, COUNT(*) AS count FROM tickets GROUP BY queue ORDER BY count DESC"
        )]
        priorities = [dict(r) for r in conn.execute(
            "SELECT COALESCE(priority, 'unavailable') AS priority, COUNT(*) AS count FROM tickets GROUP BY priority ORDER BY count DESC"
        )]
        recent = [dict(r) for r in conn.execute(
            """
            SELECT t.ticket_id, t.created_at, t.subject, t.queue, t.priority,
                   t.workflow_status AS status, t.escalated, t.confidence_score,
                   j.jira_issue_key, j.jira_status
            FROM tickets t
            LEFT JOIN jira_tickets j ON j.ticket_id = t.ticket_id
            ORDER BY t.created_at DESC LIMIT 25
            """
        )]

    ai_rate = round((ai_resolved / total) * 100, 1) if total > 0 else 0.0
    sla_under_5s_pct = round((under_5s / timed_total) * 100, 1) if timed_total > 0 else 100.0
    satisfaction_pct = round((fb_satisfied / fb_total) * 100, 1) if fb_total > 0 else None
    return {
        "total_tickets": total,
        "tickets_today": tickets_today,
        "resolved_tickets": resolved_tickets,
        "escalated_tickets": escalated,
        "ai_resolved_tickets": ai_resolved,
        "ai_resolution_rate": ai_rate,
        "avg_processing_time_sec": round(avg_ms / 1000.0, 2),
        "sla_under_5s_pct": sla_under_5s_pct,
        "user_satisfaction_pct": satisfaction_pct,
        "avg_rating": round(avg_rating, 2) if avg_rating is not None else None,
        "feedback_count": fb_total,
        "jira_synced_count": jira_synced,
        "last_jira_sync": last_jira_sync,
        "emails_sent_total": emails_total,
        "emails_sent_today": emails_today,
        "daily_volume": daily_volume,
        "escalation_workflow": {
            "ai_classified": total,
            "ai_resolution_attempt": ai_resolved,
            "human_agent_review": escalated,
            "resolution_validation": pending_validation,
        },
        "statuses": statuses,
        "queues": queues,
        "priorities": priorities,
        "recent_tickets": recent,
    }
