"""Full crawl: repertoire -> show pages (+ posters) -> calendar months -> MySQL.

Usage: python -m theater.crawler.run [--skip-posters]
Exit codes: 0 = completed without errors, 1 = completed with page errors,
2 = stopped (blocked by the site, repertoire unavailable, or a configuration problem).
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from pymysql.connections import Connection

from theater.config import ConfigError, Settings, get_settings
from theater.crawler.discovery import (
    Fetcher,
    discover_events,
    discover_shows,
    link_events,
    month_window,
)
from theater.crawler.fetcher import CrawlBlocked, FetchError, PoliteFetcher
from theater.crawler.normalize import poster_candidates
from theater.crawler.parsers import ParseError, parse_show
from theater.crawler.posters import (
    POSTERS_DIR,
    download_poster,
    file_matches,
    remove_unreferenced,
)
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

logger = logging.getLogger(__name__)


@dataclass
class RunSummary:
    """What one crawl did; printed at the end and used by the tests."""

    shows_found: int = 0
    shows_saved: int = 0
    posters_downloaded: int = 0
    posters_unchanged: int = 0
    posters_removed: int = 0
    shows_without_poster: list[str] = field(default_factory=list)
    months: list[str] = field(default_factory=list)
    empty_months: list[str] = field(default_factory=list)
    events_found: int = 0
    performances_saved: int = 0
    performances_removed: int = 0
    unmatched_events: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    blocked: str | None = None
    requests: int = 0
    seconds: float = 0.0
    table_counts: dict[str, int] = field(default_factory=dict)

    @property
    def exit_code(self) -> int:
        """0 = clean run, 1 = completed with errors, 2 = stopped early."""
        if self.blocked:
            return 2
        return 1 if self.errors else 0


def _window_bounds(months: list[str]) -> tuple[datetime, datetime]:
    first_year, first_month = (int(x) for x in months[0].split("-"))
    last_year, last_month = (int(x) for x in months[-1].split("-"))
    end_year, end_month = (last_year + 1, 1) if last_month == 12 else (last_year, last_month + 1)
    return datetime(first_year, first_month, 1), datetime(end_year, end_month, 1)


def crawl(
    settings: Settings,
    fetcher: Fetcher,
    database: str,
    *,
    now: datetime | None = None,
    posters_dir: Path = POSTERS_DIR,
    skip_posters: bool = False,
) -> RunSummary:
    """Run a full crawl into `database`; failed pages are reported, a block stops the run."""
    started = time.monotonic()
    now = (now or datetime.now()).replace(microsecond=0)  # DATETIME has no fractions
    summary = RunSummary()
    conn = connect(settings, database)
    try:
        try:
            aliases = _crawl_shows(
                conn, fetcher, settings.base_url, now, posters_dir, skip_posters, summary
            )
            _crawl_calendar(conn, fetcher, settings, now, aliases, summary)
            if not skip_posters and not summary.errors:
                _remove_unused_posters(conn, posters_dir, summary)
        except CrawlBlocked as exc:
            conn.rollback()
            summary.blocked = str(exc)
            logger.error("Crawl stopped: %s", exc)
        summary.table_counts = table_counts(conn)
    finally:
        conn.close()
    summary.requests = int(getattr(fetcher, "request_count", 0))
    summary.seconds = round(time.monotonic() - started, 1)
    return summary


def _remove_unused_posters(conn: Connection, posters_dir: Path, summary: RunSummary) -> None:
    """Delete poster files no show points to any more (only after a run without errors)."""
    with conn.cursor() as cur:
        cur.execute("SELECT poster_path FROM shows WHERE poster_path IS NOT NULL")
        referenced = {row["poster_path"] for row in cur.fetchall()}
    summary.posters_removed = len(remove_unreferenced(referenced, posters_dir))


def _crawl_shows(
    conn: Connection,
    fetcher: Fetcher,
    base_url: str,
    now: datetime,
    posters_dir: Path,
    skip_posters: bool,
    summary: RunSummary,
) -> dict[str, list[str]]:
    """Save every show page (and poster); return repertoire card titles by show URL."""
    try:
        entries = discover_shows(fetcher, base_url)
    except (FetchError, ParseError) as exc:
        # Without the repertoire there is nothing to crawl: stop instead of guessing.
        raise CrawlBlocked(f"repertoire page unavailable: {exc}") from exc
    summary.shows_found = len(entries)
    aliases = {e.url: [e.title] for e in entries if e.title}

    for entry in entries:
        try:
            page = fetcher.get(entry.url)
            show = parse_show(page.text, entry.url)
        except (FetchError, ParseError) as exc:
            summary.errors.append(f"show {entry.url}: {exc}")
            logger.warning("Show skipped: %s (%s)", entry.url, exc)
            continue
        show_id = upsert_show(conn, show, entry.is_current, now)
        conn.commit()  # one transaction per show: a later failure does not undo it
        summary.shows_saved += 1

        if skip_posters:
            continue
        # The portrait poster from the show page; else the repertoire card image.
        candidates = show.poster_candidates or poster_candidates(entry.card_image)
        if not candidates:
            summary.shows_without_poster.append(entry.url)
            continue
        # Skip only when the stored poster is already the first choice; otherwise retry the
        # list (the preferred size may have become available, or the preference changed).
        current = show_poster(conn, show_id) or {}
        if current.get("poster_source_url") == candidates[0] and file_matches(
            current.get("poster_path"), current.get("poster_hash"), posters_dir
        ):
            summary.posters_unchanged += 1
            continue
        stored = download_poster(fetcher, candidates, posters_dir)
        if stored is None:
            summary.warnings.append(f"poster not downloaded: {entry.url}")
            summary.shows_without_poster.append(entry.url)
            continue
        set_poster(conn, show_id, stored)
        conn.commit()
        summary.posters_downloaded += 1
    return aliases


def _crawl_calendar(
    conn: Connection,
    fetcher: Fetcher,
    settings: Settings,
    now: datetime,
    aliases: dict[str, list[str]],
    summary: RunSummary,
) -> None:
    """Save the performances of the month window and drop the ones no longer listed."""
    months = month_window(now.date(), settings.crawler_months_ahead)
    summary.months = months
    calendar = discover_events(fetcher, settings.base_url, months)
    summary.empty_months = calendar.empty_months
    summary.events_found = len(calendar.events)
    summary.warnings.extend(calendar.warnings)
    summary.errors.extend(f"calendar {e}" for e in calendar.errors)

    # Titles of every show stored so far (this run or earlier) are used for matching.
    with conn.cursor() as cur:
        cur.execute("SELECT id, title, source_url FROM shows")
        rows = cur.fetchall()
    show_titles = {
        row["source_url"]: [row["title"], *aliases.get(row["source_url"], [])] for row in rows
    }
    ids = {row["source_url"]: int(row["id"]) for row in rows}

    links = link_events(calendar.events, show_titles)
    summary.unmatched_events = [f"{e.raw_title} ({e.url})" for e in links.unmatched]
    for event, show_url, _method in links.linked:
        show_id = ids.get(show_url) or show_id_by_url(conn, show_url)
        if show_id is None:
            summary.unmatched_events.append(f"{event.raw_title} ({event.url})")
            continue
        upsert_performance(conn, show_id, event, now)
        summary.performances_saved += 1
    conn.commit()

    # Remove future performances that disappeared from the site, but only when every month
    # was read and every event was matched (otherwise a valid row could look "unseen").
    if calendar.errors or summary.unmatched_events:
        summary.warnings.append("stale performances kept: calendar errors or unmatched events")
    else:
        window_start, window_end = _window_bounds(months)
        summary.performances_removed = delete_unseen_performances(
            conn, max(window_start, now), window_end, now
        )
        conn.commit()


def format_summary(summary: RunSummary) -> str:
    """Human-readable end-of-run report."""
    lines = [
        "Crawl summary",
        f"  shows:         {summary.shows_saved}/{summary.shows_found} saved",
        f"  posters:       {summary.posters_downloaded} downloaded, "
        f"{summary.posters_unchanged} unchanged, {len(summary.shows_without_poster)} missing, "
        f"{summary.posters_removed} unused files removed",
        f"  months:        {', '.join(summary.months) or '-'}"
        f" (empty: {', '.join(summary.empty_months) or 'none'})",
        f"  performances:  {summary.performances_saved} saved from {summary.events_found} events,"
        f" {summary.performances_removed} removed (no longer listed)",
        f"  unmatched:     {len(summary.unmatched_events)}",
        f"  errors:        {len(summary.errors)}   warnings: {len(summary.warnings)}",
        f"  requests:      {summary.requests} in {summary.seconds} s",
        f"  database rows: {summary.table_counts}",
    ]
    lines += [f"    unmatched: {u}" for u in summary.unmatched_events]
    lines += [f"    error: {e}" for e in summary.errors]
    lines += [f"    warning: {w}" for w in summary.warnings]
    if summary.blocked:
        lines.append(f"  STOPPED: {summary.blocked}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description="Crawl teatruldramaturgilor.ro into MySQL.")
    parser.add_argument(
        "--skip-posters", action="store_true", help="do not download or check posters"
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        settings = get_settings()
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    if not settings.crawler_contact_email:
        print("CRAWLER_CONTACT_EMAIL is required for the User-Agent.", file=sys.stderr)
        return 2
    with PoliteFetcher.from_settings(settings) as fetcher:
        summary = crawl(settings, fetcher, settings.db_name, skip_posters=args.skip_posters)
    print(format_summary(summary))
    return summary.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
