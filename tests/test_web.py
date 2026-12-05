"""Frontend tests: formatting helpers, and every route against a seeded test database."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import date, datetime

import pytest
from flask.testing import FlaskClient

from theater.config import Settings
from theater.crawler.parsers import EventData, ShowData
from theater.crawler.posters import StoredPoster
from theater.db import connect
from theater.repository import set_poster, upsert_performance, upsert_show
from theater.setup_db import setup_database
from theater.web.app import create_app, format_datetime, format_day, format_month
from theater.web.queries import month_bounds

NOW = datetime(2026, 12, 5, 12, 0)
BASE = "https://teatruldramaturgilor.ro"


# ---- helpers without a database -----------------------------------------------


def test_date_formatting_is_english_and_locale_independent() -> None:
    assert format_day(date(2026, 12, 9)) == "Wed 9 Dec 2026"
    assert format_datetime(datetime(2026, 12, 9, 19, 0)) == "Wed 9 Dec 2026, 19:00"
    assert format_month("2027-01") == "January 2027"
    assert format_day(None) == "" and format_datetime(None) == ""


def test_month_bounds() -> None:
    assert month_bounds("2026-12") == (datetime(2026, 12, 1), datetime(2027, 1, 1))
    with pytest.raises(ValueError):
        month_bounds("2026-13")


# ---- routes ---------------------------------------------------------------------


def event(slug: str, start: datetime, venue: str, **changes: object) -> EventData:
    data = EventData(
        url=f"{BASE}/eveniment/{slug}/",
        raw_title=slug,
        show_title=slug,
        venue=venue,
        start_at=start,
        end_at=None,
        status="scheduled",
        performance_type="TeatruTDR",
        poster_url=None,
    )
    return replace(data, **changes)


@pytest.fixture
def seeded(db_settings: Settings) -> dict[str, int]:
    """Three shows and five performances in the test database."""
    setup_database(db_settings, db_settings.db_test_name)
    conn = connect(db_settings, db_settings.db_test_name)
    with conn.cursor() as cur:
        cur.execute("DELETE FROM performances")
        cur.execute("DELETE FROM shows")
    seen = datetime(2026, 12, 5, 9, 30)
    iona = upsert_show(
        conn,
        ShowData(
            url=f"{BASE}/iona/",
            title="IONA",
            author="Marin Sorescu",
            director="Victor Ioan Frunză",
            description="Primul paragraf.\n\nAl doilea paragraf.",
            duration_text="1h 10 (fără pauză)",
            cast=[{"name": "LARI GIORGESCU", "character": "Iona"}],
            team=[{"role": "Decor", "name": "Adrian Nour"}],
        ),
        True,
        seen,
    )
    set_poster(conn, iona, StoredPoster("posters/abc.jpg", "image/jpeg", "a" * 64, "u"))
    viena = upsert_show(
        conn,
        ShowData(url=f"{BASE}/oberdobling/", title="Oberdöbling. O iarnă la Viena"),
        True,
        seen,
    )
    archive = upsert_show(
        conn, ShowData(url=f"{BASE}/autorul-e-in-sala/", title="Autorul e în sală"), False, seen
    )
    naghiu, baiesu = "Sala „Iosif Naghiu”", "Sala „Ion Băieșu”"
    upsert_performance(conn, iona, event("past", datetime(2026, 12, 3, 19), naghiu), seen)
    upsert_performance(conn, iona, event("today", datetime(2026, 12, 5, 19), naghiu), seen)
    upsert_performance(
        conn, viena, event("dec", datetime(2026, 12, 19, 19), baiesu, status="cancelled"), seen
    )
    upsert_performance(conn, viena, event("jan", datetime(2027, 1, 9, 19), baiesu), seen)
    upsert_performance(conn, iona, event("jan2", datetime(2027, 1, 20, 18), naghiu), seen)
    conn.commit()
    conn.close()
    return {"iona": iona, "viena": viena, "archive": archive}


@pytest.fixture
def client(db_settings: Settings, seeded: dict[str, int]) -> Iterator[FlaskClient]:
    app = create_app(db_settings, db_settings.db_test_name, now=lambda: NOW)
    app.testing = True
    with app.test_client() as test_client:
        yield test_client


def page(client: FlaskClient, url: str, status: int = 200) -> str:
    response = client.get(url)
    assert response.status_code == status, url
    return response.get_data(as_text=True)


@pytest.mark.db
def test_home_shows_counts_and_upcoming(client: FlaskClient) -> None:
    html = page(client, "/")
    assert "<strong>2</strong> current shows" in html
    assert "<strong>1</strong> in the archive" in html
    assert "<strong>4</strong> upcoming performances" in html  # today counts, the 3rd does not
    assert "Sat 5 Dec 2026" in html and "Thu 3 Dec 2026" not in html
    assert "Unofficial student project" in html
    assert "Last updated: Sat 5 Dec 2026, 09:30" in html


@pytest.mark.db
def test_shows_lists_current_then_archive(client: FlaskClient) -> None:
    html = page(client, "/shows")
    assert html.index("Current repertoire") < html.index("Archive")
    assert html.index("IONA") < html.index("Autorul e în sală")
    assert "/static/posters/abc.jpg" in html
    assert 'aria-label="No poster published"' in html  # shows without a poster


@pytest.mark.db
@pytest.mark.parametrize(
    ("query", "found", "absent"),
    [
        ("iarna", "Oberdöbling", "IONA"),  # no diacritics typed, still found
        ("IONA", "IONA", "Oberdöbling"),
        ("în sală", "Autorul e în sală", "IONA"),
    ],
)
def test_title_search_ignores_case_and_diacritics(
    client: FlaskClient, query: str, found: str, absent: str
) -> None:
    html = page(client, f"/shows?q={query}")
    assert found in html and f'card-title">{absent}' not in html
    assert "1 result for" in html


@pytest.mark.db
def test_search_without_results_and_like_wildcards(client: FlaskClient) -> None:
    assert "No show title matches" in page(client, "/shows?q=hamlet")
    assert "No show title matches" in page(client, "/shows?q=%25")  # "%" is literal


@pytest.mark.db
def test_show_page(client: FlaskClient, seeded: dict[str, int]) -> None:
    html = page(client, f"/shows/{seeded['iona']}")
    assert "<h1>IONA</h1>" in html
    assert "Victor Ioan Frunză" in html and "1h 10 (fără pauză)" in html
    assert "<p>Primul paragraf.</p>" in html and "<p>Al doilea paragraf.</p>" in html
    assert "LARI GIORGESCU" in html and "Adrian Nour" in html
    assert "Sat 5 Dec 2026, 19:00" in html and "Thu 3 Dec 2026" not in html  # upcoming only
    assert f'href="{BASE}/iona/"' in html  # link to the source page


@pytest.mark.db
def test_show_without_poster_cast_or_performances(
    client: FlaskClient, seeded: dict[str, int]
) -> None:
    html = page(client, f"/shows/{seeded['archive']}")
    assert "No poster published" in html and ">Archive<" in html
    assert "No upcoming performances" in html
    assert "<h2>Cast</h2>" not in html and "<h2>About</h2>" not in html


@pytest.mark.db
def test_unknown_show_is_404(client: FlaskClient) -> None:
    assert "Page not found" in page(client, "/shows/999999", 404)
    page(client, "/shows/abc", 404)


@pytest.mark.db
def test_schedule_defaults_to_today_onwards(client: FlaskClient) -> None:
    html = page(client, "/schedule")
    assert "4 performances from today" in html
    assert "Sat 5 Dec 2026" in html and "Thu 3 Dec 2026" not in html
    assert ">cancelled<" in html  # status shown when not "scheduled"
    assert '<option value="2026-12" >December 2026</option>' in html.replace("  ", " ")


@pytest.mark.db
def test_schedule_month_and_venue_filters(client: FlaskClient) -> None:
    december = page(client, "/schedule?month=2026-12")
    assert "3 performances in December 2026" in december  # past days of the month included
    assert "Thu 3 Dec 2026" in december and "Sat 9 Jan 2027" not in december

    venue = "Sala „Ion Băieșu”"
    january_baiesu = page(client, f"/schedule?month=2027-01&venue={venue}")
    assert f"1 performance in January 2027 at {venue}" in january_baiesu
    assert "Oberdöbling" in january_baiesu and "Wed 20 Jan 2027" not in january_baiesu


@pytest.mark.db
def test_schedule_empty_result_and_bad_month(client: FlaskClient) -> None:
    html = page(client, "/schedule?month=2027-01&venue=Sala+Dalles")
    assert "No performances match these filters." in html
    page(client, "/schedule?month=2027-13", 400)
    page(client, "/schedule?month=x", 400)
