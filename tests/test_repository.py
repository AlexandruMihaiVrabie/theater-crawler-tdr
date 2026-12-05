"""Upserts against the test database (skipped when MySQL is not reachable)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime

import pytest
from pymysql.connections import Connection

from theater.config import Settings
from theater.crawler.parsers import EventData, ShowData
from theater.crawler.posters import StoredPoster
from theater.db import connect
from theater.repository import (
    delete_unseen_performances,
    set_poster,
    show_id_by_url,
    show_poster,
    table_counts,
    upsert_performance,
    upsert_show,
)
from theater.setup_db import setup_database

pytestmark = pytest.mark.db

SEEN_1 = datetime(2026, 12, 1, 10, 0)
SEEN_2 = datetime(2026, 12, 2, 10, 0)


@pytest.fixture
def conn(db_settings: Settings) -> Iterator[Connection]:
    """Empty test database tables (schema applied if missing)."""
    setup_database(db_settings, db_settings.db_test_name)
    connection = connect(db_settings, db_settings.db_test_name)
    with connection.cursor() as cur:
        cur.execute("DELETE FROM performances")
        cur.execute("DELETE FROM shows")
    connection.commit()
    yield connection
    connection.close()


def a_show(**changes: object) -> ShowData:
    show = ShowData(
        url="https://teatruldramaturgilor.ro/iona/",
        title="IONA",
        author="Marin Sorescu",
        director="Victor Ioan Frunză",
        duration_text="1h 10 (fără pauză)",
        duration_minutes=70,
        premiere_text="octombrie 2019",
        cast=[{"name": "LARI GIORGESCU", "character": "Iona"}],
    )
    return replace(show, **changes)


def an_event(**changes: object) -> EventData:
    event = EventData(
        url="https://teatruldramaturgilor.ro/eveniment/iona-3decembrie/",
        raw_title="19:00 IONA (sala „Iosif Naghiu”)",
        show_title="IONA",
        venue="Sala „Iosif Naghiu”",
        start_at=datetime(2026, 12, 3, 19, 0),
        end_at=datetime(2026, 12, 3, 20, 15),
        status="scheduled",
        performance_type="TeatruTDR",
        poster_url=None,
    )
    return replace(event, **changes)


def fetch_show(conn: Connection, show_id: int) -> dict:
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM shows WHERE id = %s", (show_id,))
        return cur.fetchone()


def test_upsert_show_inserts_then_updates_same_row(conn: Connection) -> None:
    first = upsert_show(conn, a_show(), True, SEEN_1)
    # Same URL (different spelling) with changed content -> same row, new values.
    second = upsert_show(
        conn,
        a_show(url="http://TeatrulDramaturgilor.ro/iona", director="Alt Regizor", cast=[]),
        False,
        SEEN_2,
    )
    conn.commit()
    assert first == second
    assert table_counts(conn) == {"shows": 1, "performances": 0}
    row = fetch_show(conn, first)
    assert row["director"] == "Alt Regizor"
    assert row["is_current"] == 0
    assert row["cast_json"] is None  # empty list = not published = NULL
    assert row["last_seen_at"] == SEEN_2
    assert row["genre"] is None and row["language"] is None
    assert row["premiere_date"] is None  # month-only premiere stays NULL


def test_upsert_show_stores_json_with_diacritics(conn: Connection) -> None:
    show_id = upsert_show(conn, a_show(), True, SEEN_1)
    row = fetch_show(conn, show_id)
    assert json.loads(row["cast_json"]) == [{"name": "LARI GIORGESCU", "character": "Iona"}]
    assert "Frunză" in row["director"]
    assert show_id_by_url(conn, "https://teatruldramaturgilor.ro/iona/") == show_id
    assert show_id_by_url(conn, "https://teatruldramaturgilor.ro/nu-exista/") is None


def test_poster_columns_survive_show_updates(conn: Connection) -> None:
    show_id = upsert_show(conn, a_show(), True, SEEN_1)
    poster = StoredPoster("posters/abc.jpg", "image/jpeg", "a" * 64, "https://t.ro/Afis.jpg")
    set_poster(conn, show_id, poster)
    upsert_show(conn, a_show(title="IONA (nou)"), True, SEEN_2)
    assert show_poster(conn, show_id) == {
        "poster_path": "posters/abc.jpg",
        "poster_hash": "a" * 64,
        "poster_source_url": "https://t.ro/Afis.jpg",
    }
    assert fetch_show(conn, show_id)["poster_storage"] == "file"


def test_upsert_performance_is_idempotent(conn: Connection) -> None:
    show_id = upsert_show(conn, a_show(), True, SEEN_1)
    upsert_performance(conn, show_id, an_event(), SEEN_1)
    upsert_performance(conn, show_id, an_event(status="cancelled"), SEEN_2)
    upsert_performance(conn, show_id, an_event(venue=None), SEEN_2)  # stored as ''
    conn.commit()
    with conn.cursor() as cur:
        cur.execute("SELECT venue, status, last_seen_at FROM performances ORDER BY venue")
        rows = cur.fetchall()
    assert [r["venue"] for r in rows] == ["", "Sala „Iosif Naghiu”"]
    assert rows[1]["status"] == "cancelled" and rows[1]["last_seen_at"] == SEEN_2


def test_delete_unseen_removes_only_future_rows_in_window(conn: Connection) -> None:
    show_id = upsert_show(conn, a_show(), True, SEEN_1)
    past = an_event(start_at=datetime(2026, 11, 20, 19, 0))
    moved = an_event(start_at=datetime(2026, 12, 10, 19, 0))
    still_listed = an_event(start_at=datetime(2026, 12, 20, 19, 0))
    outside = an_event(start_at=datetime(2027, 6, 1, 19, 0))
    for event in (past, moved, still_listed, outside):
        upsert_performance(conn, show_id, event, SEEN_1)
    upsert_performance(conn, show_id, still_listed, SEEN_2)  # seen again in run 2

    removed = delete_unseen_performances(
        conn, datetime(2026, 12, 2, 10, 0), datetime(2027, 4, 1), SEEN_2
    )
    conn.commit()
    assert removed == 1  # only "moved": the past row and the row outside the window stay
    with conn.cursor() as cur:
        cur.execute("SELECT start_at FROM performances ORDER BY start_at")
        left = [r["start_at"] for r in cur.fetchall()]
    assert left == [past.start_at, still_listed.start_at, outside.start_at]


def test_deleting_a_show_cascades_to_performances(conn: Connection) -> None:
    show_id = upsert_show(conn, a_show(), True, SEEN_1)
    upsert_performance(conn, show_id, an_event(), SEEN_1)
    with conn.cursor() as cur:
        cur.execute("DELETE FROM shows WHERE id = %s", (show_id,))
    assert table_counts(conn) == {"shows": 0, "performances": 0}
