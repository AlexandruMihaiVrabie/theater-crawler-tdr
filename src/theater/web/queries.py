"""Read-only SQL used by the frontend (the app never writes and never calls the website)."""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import date, datetime
from typing import Any

from pymysql.connections import Connection

MONTH_RE = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")

_PERFORMANCE_COLUMNS = """
    p.id, p.show_id, p.start_at, p.end_at, p.venue, p.performance_type, p.status,
    s.title, s.poster_path
"""


def _rows(conn: Connection, sql: str, params: tuple | dict = ()) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return list(cur.fetchall())


def month_bounds(month: str) -> tuple[datetime, datetime]:
    """`2026-12` -> (2026-12-01 00:00, 2027-01-01 00:00); ValueError if malformed."""
    match = MONTH_RE.match(month)
    if not match:
        raise ValueError(f"invalid month: {month!r}")
    year, mon = int(match.group(1)), int(match.group(2))
    end = date(year + 1, 1, 1) if mon == 12 else date(year, mon + 1, 1)
    return datetime(year, mon, 1), datetime.combine(end, datetime.min.time())


def stats(conn: Connection, now: datetime) -> dict[str, Any]:
    """Counts for the home page and the date of the last crawl."""
    row = _rows(
        conn,
        """
        SELECT COUNT(*) AS shows, COALESCE(SUM(is_current), 0) AS current_shows,
               MAX(last_seen_at) AS last_crawl
        FROM shows
        """,
    )[0]
    upcoming = _rows(
        conn, "SELECT COUNT(*) AS n FROM performances WHERE start_at >= %s", (_day_start(now),)
    )[0]["n"]
    return {
        "shows": int(row["shows"]),
        "current_shows": int(row["current_shows"]),
        "archive_shows": int(row["shows"]) - int(row["current_shows"]),
        "upcoming_performances": int(upcoming),
        "last_crawl": row["last_crawl"],
    }


def last_crawl(conn: Connection) -> datetime | None:
    """When the crawler last saw any show (shown in the footer)."""
    return _rows(conn, "SELECT MAX(last_seen_at) AS t FROM shows")[0]["t"]


def upcoming_performances(conn: Connection, now: datetime, limit: int) -> list[dict[str, Any]]:
    """The next performances from today on, earliest first."""
    return _rows(
        conn,
        f"""
        SELECT {_PERFORMANCE_COLUMNS}
        FROM performances p JOIN shows s ON s.id = p.show_id
        WHERE p.start_at >= %s
        ORDER BY p.start_at, s.title
        LIMIT %s
        """,
        (_day_start(now), limit),
    )


def _like_pattern(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def list_shows(conn: Connection, query: str | None = None) -> list[dict[str, Any]]:
    """All shows (current first, then by title); `query` filters titles.

    The column collation (utf8mb4_unicode_ci) ignores case and diacritics, so `iarna`
    finds "iarnă".
    """
    sql = """
        SELECT id, title, author, director, is_current, poster_path
        FROM shows
    """
    params: tuple = ()
    if query:
        sql += " WHERE title LIKE %s"
        params = (_like_pattern(unicodedata.normalize("NFC", query)),)
    sql += " ORDER BY is_current DESC, title"
    return _rows(conn, sql, params)


def get_show(conn: Connection, show_id: int) -> dict[str, Any] | None:
    """One show with cast and team decoded from JSON (empty lists when not published)."""
    rows = _rows(conn, "SELECT * FROM shows WHERE id = %s", (show_id,))
    if not rows:
        return None
    show = rows[0]
    show["cast"] = json.loads(show["cast_json"]) if show["cast_json"] else []
    show["team"] = json.loads(show["team_json"]) if show["team_json"] else []
    paragraphs = (show["description"] or "").split("\n\n")
    show["description_paragraphs"] = [p for p in paragraphs if p.strip()]
    return show


def show_performances(conn: Connection, show_id: int, now: datetime) -> list[dict[str, Any]]:
    """Upcoming performances of one show."""
    return _rows(
        conn,
        f"""
        SELECT {_PERFORMANCE_COLUMNS}
        FROM performances p JOIN shows s ON s.id = p.show_id
        WHERE p.show_id = %s AND p.start_at >= %s
        ORDER BY p.start_at
        """,
        (show_id, _day_start(now)),
    )


def schedule(
    conn: Connection, now: datetime, month: str | None = None, venue: str | None = None
) -> list[dict[str, Any]]:
    """Performances of a month (default: from today on), optionally at one venue."""
    if month:
        start, end = month_bounds(month)
        where, params = ["p.start_at >= %s", "p.start_at < %s"], [start, end]
    else:
        where, params = ["p.start_at >= %s"], [_day_start(now)]
    if venue:
        where.append("p.venue = %s")
        params.append(venue)
    return _rows(
        conn,
        f"""
        SELECT {_PERFORMANCE_COLUMNS}
        FROM performances p JOIN shows s ON s.id = p.show_id
        WHERE {" AND ".join(where)}
        ORDER BY p.start_at, s.title
        """,
        tuple(params),
    )


def schedule_months(conn: Connection) -> list[str]:
    """Months (`YYYY-MM`) that have at least one performance, in order."""
    rows = _rows(
        conn,
        "SELECT DISTINCT DATE_FORMAT(start_at, '%%Y-%%m') AS month FROM performances ORDER BY 1",
    )
    return [r["month"] for r in rows]


def venues(conn: Connection) -> list[str]:
    """Distinct non-empty venues, alphabetically."""
    rows = _rows(conn, "SELECT DISTINCT venue FROM performances WHERE venue <> '' ORDER BY venue")
    return [r["venue"] for r in rows]


def _day_start(now: datetime) -> datetime:
    return datetime.combine(now.date(), datetime.min.time())


def group_by_day(performances: list[dict[str, Any]]) -> list[tuple[date, list[dict[str, Any]]]]:
    """[(day, performances of that day)] in order (input must be sorted by start_at)."""
    days: list[tuple[date, list[dict[str, Any]]]] = []
    for perf in performances:
        day = perf["start_at"].date()
        if not days or days[-1][0] != day:
            days.append((day, []))
        days[-1][1].append(perf)
    return days
