from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path

from theater.crawler.discovery import (
    discover_events,
    discover_shows,
    link_events,
    month_url,
    month_window,
)
from theater.crawler.fetcher import FetchError, FetchResult, PageNotFound

FIXTURES = Path(__file__).parent / "fixtures"
BASE = "https://teatruldramaturgilor.ro"


class FakeFetcher:
    """Serves fixture files by URL; anything else raises the configured error."""

    def __init__(self, pages: dict[str, str], errors: dict[str, Exception] | None = None):
        self.pages = pages
        self.errors = errors or {}
        self.requested: list[str] = []

    def get(self, url: str) -> FetchResult:
        self.requested.append(url)
        if url in self.errors:
            raise self.errors[url]
        if url not in self.pages:
            raise PageNotFound(url)
        content = (FIXTURES / self.pages[url]).read_bytes()
        return FetchResult(url=url, status_code=200, content=content)


def test_month_window_crosses_year_boundary() -> None:
    assert month_window(date(2026, 12, 5), 3) == ["2026-12", "2027-01", "2027-02", "2027-03"]
    assert month_window(date(2026, 5, 31), 0) == ["2026-05"]


def test_month_url() -> None:
    assert month_url(BASE + "/", "2027-01") == f"{BASE}/evenimente/luna/2027-01/"


def test_discover_shows_uses_repertoire_page() -> None:
    fetcher = FakeFetcher({f"{BASE}/repertoriu/": "repertoriu.html"})
    shows = discover_shows(fetcher, BASE)
    assert len(shows) == 74
    assert fetcher.requested == [f"{BASE}/repertoriu/"]


def test_discover_events_fixed_window_reports_404_and_errors() -> None:
    fetcher = FakeFetcher(
        {month_url(BASE, "2026-12"): "evenimente_2026-12.html"},
        errors={month_url(BASE, "2027-02"): FetchError("HTTP 500 after retries")},
    )
    result = discover_events(fetcher, BASE, ["2026-12", "2027-01", "2027-02", "2027-03"])
    assert len(result.events) == 12
    assert result.months_with_events == ["2026-12"]
    assert result.empty_months == ["2027-01", "2027-03"]  # 404 = nothing published
    assert result.errors == ["2027-02: HTTP 500 after retries"]
    assert len(fetcher.requested) == 4  # every month in the window is checked


def test_link_events_several_slugs_same_show_and_unmatched() -> None:
    fetcher = FakeFetcher(
        {
            month_url(BASE, "2026-12"): "evenimente_2026-12.html",
            f"{BASE}/repertoriu/": "repertoriu.html",
        }
    )
    events = discover_events(fetcher, BASE, ["2026-12"]).events
    shows = {e.url: [e.title] for e in discover_shows(fetcher, BASE)}
    # Derived event: a real December event renamed to a title that is not in the repertoire.
    unknown = replace(events[0], show_title="UN SPECTACOL INVENTAT", url=f"{BASE}/eveniment/x/")

    result = link_events([*events, unknown], shows)

    linked = {event.url: show_url for event, show_url, _ in result.linked}
    assert len(result.linked) == 12
    assert linked[f"{BASE}/eveniment/a-murit-bubi-sala-dalles/"] == f"{BASE}/a-murit-bubi/"
    assert linked[f"{BASE}/eveniment/1900-a-murit-bubi-sala-ion-baiesu/"] == f"{BASE}/a-murit-bubi/"
    assert linked[f"{BASE}/eveniment/stopthetempo-9decembrie/"] == f"{BASE}/stop-the-tempo/"
    assert [e.show_title for e in result.unmatched] == ["UN SPECTACOL INVENTAT"]
