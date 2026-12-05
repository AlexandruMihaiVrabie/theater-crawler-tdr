"""Discovery: which show pages and which calendar months to crawl, and event-to-show linking."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

from theater.crawler.fetcher import FetchError, FetchResult, PageNotFound
from theater.crawler.normalize import build_title_index, match_title
from theater.crawler.parsers import (
    EventData,
    ParseError,
    RepertoireEntry,
    parse_month,
    parse_repertoire,
)

logger = logging.getLogger(__name__)

REPERTOIRE_PATH = "/repertoriu/"


class Fetcher(Protocol):
    """What discovery needs from a fetcher (PoliteFetcher satisfies it)."""

    def get(self, url: str) -> FetchResult: ...


def month_window(today: date, months_ahead: int) -> list[str]:
    """Current month plus `months_ahead` following months, as `YYYY-MM` strings."""
    months = []
    year, month = today.year, today.month
    for _ in range(months_ahead + 1):
        months.append(f"{year:04d}-{month:02d}")
        month += 1
        if month > 12:
            year, month = year + 1, 1
    return months


def month_url(base_url: str, month: str) -> str:
    """Calendar URL of one month (`/evenimente/luna/YYYY-MM/`)."""
    return f"{base_url.rstrip('/')}/evenimente/luna/{month}/"


def discover_shows(fetcher: Fetcher, base_url: str) -> list[RepertoireEntry]:
    """Fetch /repertoriu/ and return the show cards (current and archive)."""
    page = fetcher.get(base_url.rstrip("/") + REPERTOIRE_PATH)
    return parse_repertoire(page.text)


@dataclass
class CalendarResult:
    """All events found in the month window, plus what could not be read."""

    events: list[EventData] = field(default_factory=list)
    months_with_events: list[str] = field(default_factory=list)
    empty_months: list[str] = field(default_factory=list)  # 404 or no events listed
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def discover_events(fetcher: Fetcher, base_url: str, months: Iterable[str]) -> CalendarResult:
    """Fetch every month of the fixed window; 404 months are reported, not treated as errors."""
    result = CalendarResult()
    seen: set[str] = set()
    for month in months:
        url = month_url(base_url, month)
        try:
            page = fetcher.get(url)
        except PageNotFound:
            result.empty_months.append(month)
            logger.info("%s: no events published (404)", month)
            continue
        except FetchError as exc:
            result.errors.append(f"{month}: {exc}")
            continue
        try:
            parsed = parse_month(page.text)
        except ParseError as exc:
            result.errors.append(f"{month}: {exc}")
            continue
        result.warnings.extend(f"{month}: {w}" for w in parsed.warnings)
        new = [e for e in parsed.events if e.url not in seen]
        seen.update(e.url for e in new)
        result.events.extend(new)
        (result.months_with_events if parsed.events else result.empty_months).append(month)
    return result


@dataclass
class LinkResult:
    """Events linked to show URLs, and the events that matched no show."""

    linked: list[tuple[EventData, str, str]] = field(default_factory=list)  # event, url, method
    unmatched: list[EventData] = field(default_factory=list)


def link_events(
    events: Iterable[EventData], show_titles: dict[str, Iterable[str | None]]
) -> LinkResult:
    """Link each event to a show by normalized title; `show_titles` maps show URL -> titles."""
    index = build_title_index(
        (url, [t for t in titles if t]) for url, titles in show_titles.items()
    )
    result = LinkResult()
    for event in events:
        match = match_title(event.show_title, index)
        if match.show_key is None:
            result.unmatched.append(event)
            logger.warning("Unmatched event: %s (%s)", event.raw_title, event.url)
        else:
            result.linked.append((event, match.show_key, match.method))
    return result
