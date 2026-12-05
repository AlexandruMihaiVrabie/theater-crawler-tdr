"""Polite HTTP fetcher: robots.txt, identifiable User-Agent, fixed delay, retry with backoff."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import httpx
from protego import Protego

from theater.config import Settings

logger = logging.getLogger(__name__)

USER_AGENT_TOKEN = "TheaterCrawler"
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
NOT_FOUND_STATUSES = frozenset({404, 410})
# Markers of a bot challenge or login wall. We never try to get past these; we stop.
CHALLENGE_MARKERS = (
    "<title>just a moment...</title>",
    "<title>attention required! | cloudflare</title>",
    "cf-challenge",
    "/cdn-cgi/challenge-platform/",
)


class FetchError(Exception):
    """A page could not be fetched; the crawl can continue with other pages."""


class PageNotFound(FetchError):
    """The server answered 404 or 410."""


class RobotsDisallowed(FetchError):
    """robots.txt does not allow this URL; it was not requested."""


class CrawlBlocked(Exception):
    """The site is blocking us (login, CAPTCHA, 403, too many errors): stop the whole crawl."""


@dataclass
class FetchResult:
    """A successful (2xx) response."""

    url: str
    status_code: int
    content: bytes
    headers: dict[str, str] = field(default_factory=dict)
    encoding: str = "utf-8"

    @property
    def text(self) -> str:
        """Body decoded as text."""
        return self.content.decode(self.encoding or "utf-8", errors="replace")


def build_user_agent(contact_email: str) -> str:
    """Identifiable User-Agent string with a contact address."""
    contact = contact_email or "no-contact-configured"
    return f"{USER_AGENT_TOKEN}/0.1 (university project; respects robots.txt; contact: {contact})"


def parse_retry_after(value: str | None, now: datetime | None = None) -> float | None:
    """Parse a Retry-After header (seconds or HTTP date) into seconds to wait."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    now = now or datetime.now(UTC)
    return max(0.0, (when - now).total_seconds())


class PoliteFetcher:
    """Single-worker fetcher that enforces robots.txt and a fixed delay between requests."""

    def __init__(
        self,
        user_agent: str,
        delay_seconds: float = 2.0,
        *,
        max_retries: int = 3,
        backoff_base: float = 2.0,
        max_retry_after: float = 300.0,
        max_consecutive_failures: int = 5,
        timeout: float = 20.0,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.user_agent = user_agent
        self.delay_seconds = delay_seconds
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.max_retry_after = max_retry_after
        self.max_consecutive_failures = max_consecutive_failures
        self._client = client or httpx.Client(timeout=timeout, follow_redirects=True)
        self._client.headers["User-Agent"] = user_agent
        self._sleep = sleep
        self._clock = clock
        self._last_request_at: float | None = None
        self._robots: dict[str, Protego | None] = {}  # None = disallow everything
        self._consecutive_failures = 0
        self.request_count = 0

    @classmethod
    def from_settings(cls, settings: Settings, **kwargs: object) -> PoliteFetcher:
        """Build a fetcher from application settings."""
        return cls(
            build_user_agent(settings.crawler_contact_email),
            settings.crawler_delay_seconds,
            **kwargs,  # type: ignore[arg-type]
        )

    def close(self) -> None:
        """Close the underlying HTTP client."""
        self._client.close()

    def __enter__(self) -> PoliteFetcher:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ---- robots.txt -------------------------------------------------------

    def _origin(self, url: str) -> str:
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.netloc}"

    def _load_robots(self, origin: str) -> Protego | None:
        robots_url = f"{origin}/robots.txt"
        try:
            response = self._request(robots_url)
        except httpx.HTTPError as exc:
            logger.warning("robots.txt unavailable (%s): treating %s as disallowed", exc, origin)
            return None
        if response.status_code >= 500:
            # Conservative: a server error on robots.txt means "do not crawl".
            logger.warning(
                "robots.txt returned %s: treating %s as disallowed", response.status_code, origin
            )
            return None
        if response.status_code >= 400:
            logger.info("robots.txt returned %s: no rules for %s", response.status_code, origin)
            return Protego.parse("")
        robots = Protego.parse(response.text)
        crawl_delay = robots.crawl_delay(self.user_agent)
        if crawl_delay and crawl_delay > self.delay_seconds:
            logger.info("robots.txt Crawl-delay %.1fs is above our delay; using it", crawl_delay)
            self.delay_seconds = float(crawl_delay)
        return robots

    def is_allowed(self, url: str) -> bool:
        """Return True if robots.txt for the URL's host allows our User-Agent to fetch it."""
        origin = self._origin(url)
        if origin not in self._robots:
            self._robots[origin] = self._load_robots(origin)
        robots = self._robots[origin]
        return robots is not None and robots.can_fetch(url, self.user_agent)

    # ---- requests -----------------------------------------------------------

    def _wait_for_slot(self) -> None:
        if self._last_request_at is not None:
            remaining = self.delay_seconds - (self._clock() - self._last_request_at)
            if remaining > 0:
                self._sleep(remaining)

    def _request(self, url: str) -> httpx.Response:
        self._wait_for_slot()
        self._last_request_at = self._clock()
        self.request_count += 1
        logger.info("GET %s (delay %.1fs, UA %r)", url, self.delay_seconds, self.user_agent)
        try:
            return self._client.get(url)
        finally:
            self._last_request_at = self._clock()

    def _record_failure(self, url: str, reason: str) -> None:
        self._consecutive_failures += 1
        logger.warning("Failed %s: %s (%d in a row)", url, reason, self._consecutive_failures)
        if self._consecutive_failures >= self.max_consecutive_failures:
            raise CrawlBlocked(
                f"{self._consecutive_failures} consecutive failures, last: {url} ({reason})"
            )

    @staticmethod
    def _looks_blocked(response: httpx.Response) -> str | None:
        if "wp-login.php" in response.url.path:
            return "redirected to a login page"
        head = response.content[:20000].decode("utf-8", errors="ignore").lower()
        for marker in CHALLENGE_MARKERS:
            if marker in head:
                return f"bot challenge detected ({marker!r})"
        return None

    def get(self, url: str) -> FetchResult:
        """Fetch a URL politely, retrying 429/5xx/timeouts; raise FetchError subclasses."""
        if not self.is_allowed(url):
            logger.info("Skipped by robots.txt: %s", url)
            raise RobotsDisallowed(url)

        last_reason = "unknown error"
        for attempt in range(self.max_retries + 1):
            try:
                response = self._request(url)
            except httpx.TimeoutException:
                last_reason = "timeout"
                wait = self.backoff_base * 2**attempt
            except httpx.TransportError as exc:
                last_reason = f"transport error: {exc}"
                wait = self.backoff_base * 2**attempt
            else:
                blocked = self._looks_blocked(response)
                if blocked or response.status_code in (401, 403):
                    raise CrawlBlocked(f"{url}: {blocked or f'HTTP {response.status_code}'}")
                if response.is_success:
                    self._consecutive_failures = 0
                    return FetchResult(
                        url=str(response.url),
                        status_code=response.status_code,
                        content=response.content,
                        headers=dict(response.headers),
                        encoding=response.encoding or "utf-8",
                    )
                if response.status_code in NOT_FOUND_STATUSES:
                    # A missing page is an answer, not a sign of trouble: no failure streak.
                    logger.info("Not found (%s): %s", response.status_code, url)
                    raise PageNotFound(f"{url}: HTTP {response.status_code}")
                if response.status_code not in RETRY_STATUSES:
                    self._record_failure(url, f"HTTP {response.status_code}")
                    raise FetchError(f"{url}: HTTP {response.status_code}")

                last_reason = f"HTTP {response.status_code}"
                wait = self.backoff_base * 2**attempt
                retry_after = parse_retry_after(response.headers.get("Retry-After"))
                if retry_after is not None:
                    if retry_after > self.max_retry_after:
                        raise CrawlBlocked(
                            f"{url}: Retry-After {retry_after:.0f}s exceeds the "
                            f"{self.max_retry_after:.0f}s limit"
                        )
                    wait = max(wait, retry_after)

            if attempt < self.max_retries:
                logger.info("Retrying %s in %.1fs (%s)", url, wait, last_reason)
                self._sleep(wait)

        self._record_failure(url, last_reason)
        raise FetchError(f"{url}: gave up after {self.max_retries + 1} attempts ({last_reason})")
