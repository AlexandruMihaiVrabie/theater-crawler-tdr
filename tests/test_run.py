"""Full crawl against fixture pages and the test database (skipped without MySQL).

The fake site serves the real repertoire, December calendar and the nine saved show pages;
the other 65 shows in the repertoire answer 404, which also checks that failed pages do not
stop the run. Poster URLs answer with small PNG bytes.
"""

from __future__ import annotations

import dataclasses
import hashlib
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

import pytest
from bs4 import BeautifulSoup
from pymysql.connections import Connection

from theater.config import Settings
from theater.crawler.fetcher import CrawlBlocked, FetchResult, PageNotFound
from theater.crawler.run import crawl, format_summary
from theater.db import connect
from theater.setup_db import setup_database

pytestmark = pytest.mark.db

FIXTURES = Path(__file__).parent / "fixtures"
BASE = "https://teatruldramaturgilor.ro"
NOW = datetime(2026, 12, 1, 10, 0)
SHOW_SLUGS = [p.stem.removeprefix("show_") for p in sorted(FIXTURES.glob("show_*.html"))]  # 9 shows


class FakeSite:
    """Serves fixtures by URL; counts requests like PoliteFetcher does."""

    def __init__(self, overrides: dict[str, bytes] | None = None):
        self.pages = {
            f"{BASE}/repertoriu/": (FIXTURES / "repertoriu.html").read_bytes(),
            f"{BASE}/evenimente/luna/2026-12/": (FIXTURES / "evenimente_2026-12.html").read_bytes(),
        }
        for slug in SHOW_SLUGS:
            self.pages[f"{BASE}/{slug}/"] = (FIXTURES / f"show_{slug}.html").read_bytes()
        self.pages.update(overrides or {})
        self.blocked: set[str] = set()
        self.requested: list[str] = []

    @property
    def request_count(self) -> int:
        return len(self.requested)

    def get(self, url: str) -> FetchResult:
        self.requested.append(url)
        if url in self.blocked:
            raise CrawlBlocked(f"{url}: HTTP 403")
        if "/wp-content/uploads/" in url:
            body = b"\x89PNG\r\n\x1a\n" + url.encode()  # a distinct "image" per URL
            return FetchResult(url=url, status_code=200, content=body)
        if url not in self.pages:
            raise PageNotFound(url)
        return FetchResult(url=url, status_code=200, content=self.pages[url])


@pytest.fixture
def settings(db_settings: Settings) -> Iterator[Settings]:
    setup_database(db_settings, db_settings.db_test_name)
    conn = connect(db_settings, db_settings.db_test_name)
    with conn.cursor() as cur:
        cur.execute("DELETE FROM performances")
        cur.execute("DELETE FROM shows")
    conn.commit()
    conn.close()
    yield dataclasses.replace(db_settings, base_url=BASE, crawler_months_ahead=3)


def run(settings: Settings, site: FakeSite, tmp_path: Path, **kwargs: object):
    return crawl(settings, site, settings.db_test_name, now=NOW, posters_dir=tmp_path, **kwargs)


def query(settings: Settings, sql: str) -> list[dict]:
    conn: Connection = connect(settings, settings.db_test_name)
    try:
        with conn.cursor() as cur:
            cur.execute(sql)
            return list(cur.fetchall())
    finally:
        conn.close()


def test_full_crawl_saves_shows_posters_and_performances(
    settings: Settings, tmp_path: Path
) -> None:
    summary = run(settings, FakeSite(), tmp_path)

    assert summary.blocked is None
    assert summary.shows_found == 74
    assert summary.shows_saved == len(SHOW_SLUGS) == 9
    assert len(summary.errors) == 65  # the 404 show pages, reported, not fatal
    assert summary.exit_code == 1
    assert summary.months == ["2026-12", "2027-01", "2027-02", "2027-03"]
    assert summary.empty_months == ["2027-01", "2027-02", "2027-03"]
    assert summary.events_found == 12
    assert summary.posters_downloaded == 9
    # Events of shows whose page failed cannot be stored (no show row) and are reported.
    assert summary.performances_saved + len(summary.unmatched_events) == 12
    assert summary.performances_saved == 6
    assert len(summary.unmatched_events) == 6
    assert summary.performances_removed == 0  # skipped: some events are unmatched
    assert summary.table_counts == {"shows": 9, "performances": summary.performances_saved}

    iona = query(settings, "SELECT * FROM shows WHERE source_url LIKE '%/iona/'")[0]
    assert iona["is_current"] == 1 and iona["poster_storage"] == "file"
    poster_file = tmp_path / Path(iona["poster_path"]).name
    assert hashlib.sha256(poster_file.read_bytes()).hexdigest() == iona["poster_hash"]
    assert iona["poster_source_url"].endswith("/Afis-IONA-WEB-2024-768x1088.jpg")  # web-sized
    assert iona["poster_mime_type"] == "image/png"  # from the bytes, not the URL
    assert len(list(tmp_path.iterdir())) == 9
    assert "Crawl summary" in format_summary(summary)


def test_second_run_changes_no_counts_and_skips_unchanged_posters(
    settings: Settings, tmp_path: Path
) -> None:
    first = run(settings, FakeSite(), tmp_path)
    site = FakeSite()
    second = run(settings, site, tmp_path)
    assert second.table_counts == first.table_counts
    assert second.posters_downloaded == 0 and second.posters_unchanged == 9
    assert not any("/wp-content/uploads/" in url for url in site.requested)
    ids = query(settings, "SELECT COUNT(DISTINCT id) AS n, MAX(last_seen_at) AS seen FROM shows")
    assert ids[0]["n"] == 9 and ids[0]["seen"] == NOW


def test_changed_page_updates_the_row(settings: Settings, tmp_path: Path) -> None:
    run(settings, FakeSite(), tmp_path)
    html = (FIXTURES / "show_iona.html").read_text(encoding="utf-8")
    changed = html.replace("Victor Ioan Frunză", "Regizor Nou")  # derived: director changed
    assert changed != html
    run(settings, FakeSite({f"{BASE}/iona/": changed.encode()}), tmp_path, skip_posters=True)
    rows = query(settings, "SELECT director FROM shows WHERE source_url LIKE '%/iona/'")
    assert rows == [{"director": "Regizor Nou"}]
    assert query(settings, "SELECT COUNT(*) AS n FROM shows")[0]["n"] == 9


def test_blocked_site_stops_the_run(settings: Settings, tmp_path: Path) -> None:
    site = FakeSite()
    site.blocked.add(f"{BASE}/{SHOW_SLUGS[0]}/")
    summary = run(settings, site, tmp_path)
    assert summary.blocked is not None and summary.exit_code == 2
    assert summary.events_found == 0  # the calendar was never requested
    assert not any("/evenimente/" in url for url in site.requested)


def test_missing_repertoire_stops_the_run(settings: Settings, tmp_path: Path) -> None:
    site = FakeSite()
    del site.pages[f"{BASE}/repertoriu/"]
    summary = run(settings, site, tmp_path)
    assert summary.exit_code == 2 and "repertoire" in (summary.blocked or "")
    assert summary.table_counts == {"shows": 0, "performances": 0}


# Events whose show page is not among the fixtures (404 in FakeSite).
UNSTORED_EVENTS = [
    "nuntaincer-2decembrie",
    "strigatul-din-oglinda-4decembrie",
    "amantanoastra-10decembrie",
    "anticlimax-11decembrie",
    "odataamucisovrabie-16decembrie",
    "furia-care-ma-va-vindeca-17decembrie",
]


def month_without(slugs: list[str]) -> bytes:
    """Derived: the real December page with some events removed from the month grid."""
    soup = BeautifulSoup((FIXTURES / "evenimente_2026-12.html").read_bytes(), "lxml")
    for article in soup.select("article.tribe-events-calendar-month__calendar-event"):
        if any(article.find("a", href=f"{BASE}/eveniment/{slug}/") for slug in slugs):
            article.decompose()
    return str(soup).encode()


def test_performance_removed_from_site_is_deleted(settings: Settings, tmp_path: Path) -> None:
    december = f"{BASE}/evenimente/luna/2026-12/"
    first = run(settings, FakeSite({december: month_without(UNSTORED_EVENTS)}), tmp_path)
    assert first.unmatched_events == [] and first.performances_saved == 6
    assert first.performances_removed == 0

    # Derived: IONA on 3 December disappears from the calendar (cancelled or moved).
    gone = month_without([*UNSTORED_EVENTS, "iona-3decembrie"])
    later = NOW.replace(hour=11)
    second = crawl(
        settings,
        FakeSite({december: gone}),
        settings.db_test_name,
        now=later,
        posters_dir=tmp_path,
    )
    assert second.performances_saved == 5 and second.performances_removed == 1
    rows = query(settings, "SELECT source_url FROM performances")
    assert len(rows) == 5
    assert not any("iona-3decembrie" in r["source_url"] for r in rows)


def test_unused_poster_files_are_removed_after_a_clean_run(
    settings: Settings, tmp_path: Path
) -> None:
    december = f"{BASE}/evenimente/luna/2026-12/"
    stale = tmp_path / ("0" * 64 + ".jpg")
    stale.write_bytes(b"\xff\xd8\xff old poster")
    # With page errors (404 show pages) nothing is removed.
    run(settings, FakeSite(), tmp_path)
    assert stale.exists()
    # A clean run: only the shows that exist, every event matched.
    site = FakeSite({december: month_without(UNSTORED_EVENTS)})
    site.pages[f"{BASE}/repertoriu/"] = repertoire_with_fixture_shows_only()
    summary = run(settings, site, tmp_path)
    assert summary.errors == [] and summary.posters_removed == 1
    assert not stale.exists()
    assert len(list(tmp_path.iterdir())) == 9  # the posters still referenced


def repertoire_with_fixture_shows_only() -> bytes:
    """Derived: the real repertoire page with every card except the 9 fixture shows removed."""
    soup = BeautifulSoup((FIXTURES / "repertoriu.html").read_bytes(), "lxml")
    keep = {f"{BASE}/{slug}/" for slug in SHOW_SLUGS}
    for card in soup.select("div.vc_grid-item"):
        link = card.select_one("a.vc_gitem-link[href]")
        if link is None or link["href"].rstrip("/") + "/" not in keep:
            card.decompose()
    return str(soup).encode()


def test_poster_is_replaced_when_a_better_candidate_exists(
    settings: Settings, tmp_path: Path
) -> None:
    run(settings, FakeSite(), tmp_path)
    conn = connect(settings, settings.db_test_name)
    with conn.cursor() as cur:  # simulate a poster stored under the old order (original first)
        cur.execute(
            "UPDATE shows SET poster_source_url = %s WHERE source_url LIKE %s",
            (f"{BASE}/wp-content/uploads/Afis-IONA-WEB-2024.jpg", "%/iona/"),
        )
    conn.commit()
    conn.close()
    site = FakeSite()
    summary = run(settings, site, tmp_path)
    assert summary.posters_downloaded == 1 and summary.posters_unchanged == 8
    rows = query(settings, "SELECT poster_source_url FROM shows WHERE source_url LIKE '%/iona/'")
    assert rows[0]["poster_source_url"].endswith("-768x1088.jpg")
