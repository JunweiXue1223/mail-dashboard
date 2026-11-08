"""SQLite storage for emails and their classifications."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS emails (
    id               TEXT PRIMARY KEY,
    thread_id        TEXT,
    sender           TEXT,
    sender_email     TEXT,
    recipient        TEXT,
    subject          TEXT,
    date             TEXT,      -- ISO 8601, UTC
    snippet          TEXT,
    body_text        TEXT,      -- cleaned, truncated, secrets masked
    labels           TEXT,      -- JSON list of Gmail label ids
    list_unsubscribe INTEGER
);
CREATE TABLE IF NOT EXISTS classifications (
    email_id      TEXT PRIMARY KEY REFERENCES emails(id),
    category      TEXT NOT NULL,
    confidence    REAL,
    summary       TEXT,
    details       TEXT,         -- JSON: category-specific fields
    source        TEXT,         -- 'rule' or 'llm'
    model         TEXT,
    classified_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_emails_date ON emails(date);
CREATE INDEX IF NOT EXISTS idx_class_category ON classifications(category);
"""


def connect(path: Path | str = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def existing_ids(conn) -> set[str]:
    return {r["id"] for r in conn.execute("SELECT id FROM emails")}


def upsert_email(conn, e: dict) -> None:
    conn.execute(
        """INSERT OR REPLACE INTO emails
           (id, thread_id, sender, sender_email, recipient, subject, date, snippet,
            body_text, labels, list_unsubscribe)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (
            e["id"], e.get("thread_id"), e.get("sender"), e.get("sender_email"),
            e.get("recipient"), e.get("subject"), e.get("date"), e.get("snippet"),
            e.get("body_text"), json.dumps(e.get("labels", [])), int(e.get("list_unsubscribe", False)),
        ),
    )
    conn.commit()


def unclassified(conn, limit: int = 10_000) -> list[dict]:
    rows = conn.execute(
        """SELECT e.* FROM emails e LEFT JOIN classifications c ON c.email_id = e.id
           WHERE c.email_id IS NULL ORDER BY e.date DESC LIMIT ?""",
        (limit,),
    )
    return [_email_row(r) for r in rows]


def save_classification(conn, email_id: str, category: str, confidence: float,
                        summary: str, details: dict, source: str, model: str | None) -> None:
    conn.execute(
        """INSERT OR REPLACE INTO classifications
           (email_id, category, confidence, summary, details, source, model)
           VALUES (?,?,?,?,?,?,?)""",
        (email_id, category, confidence, summary, json.dumps(details, ensure_ascii=False), source, model),
    )
    conn.commit()


def search(conn, category: str | list[str] | None = None, sender: str | None = None,
           keyword: str | None = None, date_from: str | None = None, date_to: str | None = None,
           min_confidence: float | None = None, limit: int = 50) -> list[dict]:
    """Filtered list of classified emails, newest first. Used by the dashboard and the agent."""
    sql = """SELECT e.id, e.thread_id, e.sender, e.sender_email, e.subject, e.date, e.snippet,
                    c.category, c.confidence, c.summary, c.details, c.source
             FROM emails e JOIN classifications c ON c.email_id = e.id WHERE 1=1"""
    args: list = []
    if category:
        cats = [category] if isinstance(category, str) else list(category)
        sql += f" AND c.category IN ({','.join('?' * len(cats))})"
        args += cats
    if sender:
        sql += " AND (e.sender LIKE ? OR e.sender_email LIKE ?)"
        args += [f"%{sender}%"] * 2
    if keyword:
        sql += " AND (e.subject LIKE ? OR e.body_text LIKE ? OR c.summary LIKE ?)"
        args += [f"%{keyword}%"] * 3
    if date_from:
        sql += " AND e.date >= ?"
        args.append(date_from)
    if date_to:
        sql += " AND e.date < date(?, '+1 day')"
        args.append(date_to)
    if min_confidence is not None:
        sql += " AND c.confidence >= ?"
        args.append(min_confidence)
    sql += " ORDER BY e.date DESC LIMIT ?"
    args.append(limit)
    out = []
    for r in conn.execute(sql, args):
        d = dict(r)
        d["details"] = json.loads(d["details"] or "{}")
        out.append(d)
    return out


def get_email(conn, email_id: str) -> dict | None:
    r = conn.execute(
        """SELECT e.*, c.category, c.confidence, c.summary, c.details
           FROM emails e LEFT JOIN classifications c ON c.email_id = e.id WHERE e.id = ?""",
        (email_id,),
    ).fetchone()
    if not r:
        return None
    d = _email_row(r)
    d["details"] = json.loads(d.get("details") or "{}")
    return d


def category_counts(conn) -> dict[str, int]:
    rows = conn.execute("SELECT category, COUNT(*) n FROM classifications GROUP BY category")
    return {r["category"]: r["n"] for r in rows}


def _email_row(r: sqlite3.Row) -> dict:
    d = dict(r)
    d["labels"] = json.loads(d.get("labels") or "[]")
    return d
