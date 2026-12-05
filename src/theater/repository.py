"""Persistence: idempotent upserts for shows and performances (plain SQL, PyMySQL)."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from pymysql.connections import Connection

from theater.crawler.normalize import normalize_url, url_hash
from theater.crawler.parsers import EventData, ShowData
from theater.crawler.posters import StoredPoster

# MySQL 8.0.19+ row alias (`AS new`) instead of the deprecated VALUES() function.
_UPSERT_SHOW = """
INSERT INTO shows (
    title, author, director, description, genre, language,
    duration_minutes, duration_text, age_recommendation, premiere_date, is_current,
    cast_json, team_json, source_url, source_url_hash, last_seen_at
) VALUES (
    %(title)s, %(author)s, %(director)s, %(description)s, %(genre)s, %(language)s,
    %(duration_minutes)s, %(duration_text)s, %(age_recommendation)s, %(premiere_date)s,
    %(is_current)s, %(cast_json)s, %(team_json)s, %(source_url)s, %(source_url_hash)s,
    %(last_seen_at)s
) AS new
ON DUPLICATE KEY UPDATE
    id = LAST_INSERT_ID(shows.id),
    title = new.title,
    author = new.author,
    director = new.director,
    description = new.description,
    genre = new.genre,
    language = new.language,
    duration_minutes = new.duration_minutes,
    duration_text = new.duration_text,
    age_recommendation = new.age_recommendation,
    premiere_date = new.premiere_date,
    is_current = new.is_current,
    cast_json = new.cast_json,
    team_json = new.team_json,
    source_url = new.source_url,
    last_seen_at = new.last_seen_at
"""

_UPSERT_PERFORMANCE = """
INSERT INTO performances (
    show_id, start_at, end_at, venue, performance_type, status, source_url, last_seen_at
) VALUES (
    %(show_id)s, %(start_at)s, %(end_at)s, %(venue)s, %(performance_type)s, %(status)s,
    %(source_url)s, %(last_seen_at)s
) AS new
ON DUPLICATE KEY UPDATE
    end_at = new.end_at,
    performance_type = new.performance_type,
    status = new.status,
    source_url = new.source_url,
    last_seen_at = new.last_seen_at
"""


def _json_or_none(items: list[dict[str, str]]) -> str | None:
    # An empty list means "not published": store NULL, not "[]".
    return json.dumps(items, ensure_ascii=False) if items else None


def upsert_show(conn: Connection, show: ShowData, is_current: bool, seen_at: datetime) -> int:
    """Insert or update a show by its URL hash; return its id. Poster columns are untouched."""
    params = {
        "title": show.title,
        "author": show.author,
        "director": show.director,
        "description": show.description,
        "genre": show.genre,
        "language": show.language,
        "duration_minutes": show.duration_minutes,
        "duration_text": show.duration_text,
        "age_recommendation": show.age_recommendation,
        "premiere_date": show.premiere_date,
        "is_current": is_current,
        "cast_json": _json_or_none(show.cast),
        "team_json": _json_or_none(show.team),
        "source_url": normalize_url(show.url),
        "source_url_hash": url_hash(show.url),
        "last_seen_at": seen_at,
    }
    with conn.cursor() as cur:
        cur.execute(_UPSERT_SHOW, params)
        return int(cur.lastrowid)


def show_poster(conn: Connection, show_id: int) -> dict[str, Any] | None:
    """Current poster columns of a show (None if the show does not exist)."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT poster_path, poster_hash, poster_source_url FROM shows WHERE id = %s",
            (show_id,),
        )
        return cur.fetchone()


def set_poster(conn: Connection, show_id: int, poster: StoredPoster) -> None:
    """Record a poster stored as a file."""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE shows
            SET poster_storage = 'file', poster_path = %s, poster_base64 = NULL,
                poster_mime_type = %s, poster_source_url = %s, poster_hash = %s
            WHERE id = %s
            """,
            (poster.path, poster.mime_type, poster.source_url, poster.sha256, show_id),
        )


def show_id_by_url(conn: Connection, url: str) -> int | None:
    """Id of a show stored earlier, looked up by its URL hash."""
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM shows WHERE source_url_hash = %s", (url_hash(url),))
        row = cur.fetchone()
    return int(row["id"]) if row else None


def upsert_performance(conn: Connection, show_id: int, event: EventData, seen_at: datetime) -> None:
    """Insert or update a performance by (show_id, start_at, venue)."""
    with conn.cursor() as cur:
        cur.execute(
            _UPSERT_PERFORMANCE,
            {
                "show_id": show_id,
                "start_at": event.start_at,
                "end_at": event.end_at,
                "venue": event.venue or "",  # NOT NULL DEFAULT '' keeps the unique key strict
                "performance_type": event.performance_type,
                "status": event.status,
                "source_url": event.url,
                "last_seen_at": seen_at,
            },
        )


def delete_unseen_performances(
    conn: Connection, window_start: datetime, window_end: datetime, seen_at: datetime
) -> int:
    """Delete performances in [window_start, window_end) not seen in the run at `seen_at`.

    Called only after a calendar crawl without errors, with `window_start` not in the past:
    those rows were removed or moved on the site. Past performances are never deleted.
    """
    with conn.cursor() as cur:
        return cur.execute(
            """
            DELETE FROM performances
            WHERE start_at >= %s AND start_at < %s
              AND (last_seen_at IS NULL OR last_seen_at < %s)
            """,
            (window_start, window_end, seen_at),
        )


def table_counts(conn: Connection) -> dict[str, int]:
    """Row counts of both tables."""
    counts = {}
    with conn.cursor() as cur:
        for table in ("shows", "performances"):
            cur.execute(f"SELECT COUNT(*) AS n FROM {table}")  # fixed table names, no input
            counts[table] = int(cur.fetchone()["n"])
    return counts
