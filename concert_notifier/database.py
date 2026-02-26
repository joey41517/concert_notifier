"""SQLite schema and query helpers"""
import sqlite3
import hashlib
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


DB_PATH = Path(__file__).parent.parent / "data" / "concert_notifier.db"


def get_db_path() -> Path:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    return DB_PATH


@contextmanager
def get_conn():
    conn = sqlite3.connect(str(get_db_path()))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS events (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            dedup_key           TEXT    NOT NULL UNIQUE,
            site_id             TEXT    NOT NULL,
            event_url           TEXT,
            title               TEXT,
            artist              TEXT,
            venue               TEXT,
            ticket_sale_date    TEXT,
            event_date          TEXT,
            calendar_event_id   TEXT,
            calendar_created_at TEXT,
            status              TEXT    NOT NULL DEFAULT 'detected',
            skip_reason         TEXT,
            raw_html_snippet    TEXT,
            claude_response     TEXT,
            error_message       TEXT,
            first_seen_at       TEXT    NOT NULL DEFAULT (datetime('now')),
            last_checked_at     TEXT    NOT NULL DEFAULT (datetime('now')),
            updated_at          TEXT    NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS scrape_log (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            site_id             TEXT    NOT NULL,
            run_at              TEXT    NOT NULL DEFAULT (datetime('now')),
            status              TEXT    NOT NULL,
            events_found        INTEGER DEFAULT 0,
            events_new          INTEGER DEFAULT 0,
            events_calendar     INTEGER DEFAULT 0,
            error_message       TEXT,
            duration_ms         INTEGER
        );

        CREATE TABLE IF NOT EXISTS sites (
            site_id             TEXT    PRIMARY KEY,
            enabled             INTEGER NOT NULL DEFAULT 1,
            last_run_at         TEXT,
            last_run_status     TEXT,
            consecutive_errors  INTEGER NOT NULL DEFAULT 0
        );
        """)


def make_dedup_key(site_id: str, event_url: Optional[str], title: Optional[str]) -> str:
    if event_url:
        raw = f"{site_id}::{event_url.strip()}"
    else:
        normalized = re.sub(r"[\s\W]+", "", title or "", flags=re.UNICODE).lower()
        raw = f"{site_id}::title::{normalized}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ── Event helpers ──────────────────────────────────────────────────────────────

def get_event_by_dedup(dedup_key: str) -> Optional[sqlite3.Row]:
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM events WHERE dedup_key = ?", (dedup_key,)
        ).fetchone()


def upsert_event(
    dedup_key: str,
    site_id: str,
    event_url: Optional[str] = None,
    title: Optional[str] = None,
    artist: Optional[str] = None,
    venue: Optional[str] = None,
    ticket_sale_date: Optional[str] = None,
    event_date: Optional[str] = None,
    status: str = "detected",
    skip_reason: Optional[str] = None,
    raw_html_snippet: Optional[str] = None,
    claude_response: Optional[str] = None,
    error_message: Optional[str] = None,
    calendar_event_id: Optional[str] = None,
    calendar_created_at: Optional[str] = None,
) -> int:
    now = now_iso()
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT id FROM events WHERE dedup_key = ?", (dedup_key,)
        ).fetchone()

        if existing:
            conn.execute("""
                UPDATE events SET
                    title = COALESCE(?, title),
                    artist = COALESCE(?, artist),
                    venue = COALESCE(?, venue),
                    ticket_sale_date = COALESCE(?, ticket_sale_date),
                    event_date = COALESCE(?, event_date),
                    status = ?,
                    skip_reason = COALESCE(?, skip_reason),
                    error_message = ?,
                    calendar_event_id = COALESCE(?, calendar_event_id),
                    calendar_created_at = COALESCE(?, calendar_created_at),
                    last_checked_at = ?,
                    updated_at = ?
                WHERE dedup_key = ?
            """, (title, artist, venue, ticket_sale_date, event_date,
                  status, skip_reason, error_message,
                  calendar_event_id, calendar_created_at,
                  now, now, dedup_key))
            return existing["id"]
        else:
            cur = conn.execute("""
                INSERT INTO events (
                    dedup_key, site_id, event_url, title, artist, venue,
                    ticket_sale_date, event_date, status, skip_reason,
                    raw_html_snippet, claude_response, error_message,
                    calendar_event_id, calendar_created_at,
                    first_seen_at, last_checked_at, updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (dedup_key, site_id, event_url, title, artist, venue,
                  ticket_sale_date, event_date, status, skip_reason,
                  raw_html_snippet, claude_response, error_message,
                  calendar_event_id, calendar_created_at,
                  now, now, now))
            return cur.lastrowid


def get_events(page: int = 1, per_page: int = 50, site_id: Optional[str] = None,
               status: Optional[str] = None) -> tuple[list, int]:
    conditions = []
    params = []
    if site_id:
        conditions.append("site_id = ?")
        params.append(site_id)
    if status:
        conditions.append("status = ?")
        params.append(status)

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    offset = (page - 1) * per_page

    with get_conn() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM events {where}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM events {where} ORDER BY first_seen_at DESC LIMIT ? OFFSET ?",
            params + [per_page, offset]
        ).fetchall()
    return [dict(r) for r in rows], total


def get_recent_events(limit: int = 10) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM events ORDER BY first_seen_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


# ── Scrape log helpers ──────────────────────────────────────────────────────────

def log_scrape(site_id: str, status: str, events_found: int = 0,
               events_new: int = 0, events_calendar: int = 0,
               error_message: Optional[str] = None, duration_ms: Optional[int] = None):
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO scrape_log (site_id, status, events_found, events_new,
                                    events_calendar, error_message, duration_ms)
            VALUES (?,?,?,?,?,?,?)
        """, (site_id, status, events_found, events_new, events_calendar,
              error_message, duration_ms))


def get_scrape_logs(limit: int = 50) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM scrape_log ORDER BY run_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


# ── Site helpers ───────────────────────────────────────────────────────────────

def ensure_site(site_id: str, enabled: bool = True):
    with get_conn() as conn:
        conn.execute("""
            INSERT OR IGNORE INTO sites (site_id, enabled) VALUES (?, ?)
        """, (site_id, 1 if enabled else 0))


def update_site_run(site_id: str, status: str, success: bool):
    now = now_iso()
    with get_conn() as conn:
        if success:
            conn.execute("""
                UPDATE sites SET last_run_at=?, last_run_status=?, consecutive_errors=0
                WHERE site_id=?
            """, (now, status, site_id))
        else:
            conn.execute("""
                UPDATE sites SET last_run_at=?, last_run_status=?,
                    consecutive_errors = consecutive_errors + 1
                WHERE site_id=?
            """, (now, status, site_id))


def get_all_sites() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM sites ORDER BY site_id").fetchall()
    return [dict(r) for r in rows]


def set_site_enabled(site_id: str, enabled: bool):
    with get_conn() as conn:
        conn.execute(
            "UPDATE sites SET enabled=? WHERE site_id=?",
            (1 if enabled else 0, site_id)
        )
