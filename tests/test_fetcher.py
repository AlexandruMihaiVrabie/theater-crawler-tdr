from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from theater.config import settings_from_mapping
from theater.crawler.fetcher import (
    CrawlBlocked,
    FetchError,
    PageNotFound,
    PoliteFetcher,
    RobotsDisallowed,
    build_user_agent,
    parse_retry_after,
)

BASE = "https://teatruldramaturgilor.ro"
ROBOTS = (
    "User-agent: *\nDisallow: /wp-admin/\nAllow: /wp-admin/admin-ajax.php\n"
    "Sitemap: https://teatruldramaturgilor.ro/wp-sitemap.xml\n"
)
UA = build_user_agent("tester@example.com")

Handler = Callable[[httpx.Request], httpx.Response]


class FakeTime:
    """Deterministic clock + sleep: sleeping advances the clock and records the wait."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(round(seconds, 3))
        self.now += seconds


def make_fetcher(
    routes: dict[str, Handler | list[Handler]],
    *,
    robots: str | int = ROBOTS,
    delay: float = 2.0,
    **kwargs: object,
) -> tuple[PoliteFetcher, FakeTime, list[httpx.Request]]:
    """Fetcher wired to a MockTransport; list values are consumed one response per call."""
    seen: list[httpx.Request] = []
    fake = FakeTime()

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.path
        if path == "/robots.txt":
            if isinstance(robots, int):
                return httpx.Response(robots)
            return httpx.Response(200, text=robots)
        route = routes.get(path)
        if route is None:
            return httpx.Response(404, text="not found")
        if isinstance(route, list):
            route = route.pop(0) if len(route) > 1 else route[0]
        return route(request)

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    fetcher = PoliteFetcher(UA, delay, client=client, sleep=fake.sleep, clock=fake.clock, **kwargs)
    return fetcher, fake, seen


def ok(text: str = "<html>ok</html>") -> Handler:
    return lambda r: httpx.Response(200, text=text)


def status(code: int, headers: dict[str, str] | None = None) -> Handler:
    return lambda r: httpx.Response(code, headers=headers or {})


def timeout() -> Handler:
    def raise_timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    return raise_timeout


# ---- basics -----------------------------------------------------------------


def test_user_agent_contains_contact_and_is_sent() -> None:
    fetcher, _, seen = make_fetcher({"/iona/": ok()})
    fetcher.get(f"{BASE}/iona/")
    assert "tester@example.com" in UA
    assert all(r.headers["User-Agent"] == UA for r in seen)


def test_from_settings_uses_contact_and_delay() -> None:
    settings = settings_from_mapping(
        {
            "DB_USER": "u",
            "DB_NAME": "a",
            "DB_TEST_NAME": "b",
            "BASE_URL": BASE,
            "CRAWLER_CONTACT_EMAIL": "c@example.com",
            "CRAWLER_DELAY_SECONDS": "3",
        }
    )
    fetcher = PoliteFetcher.from_settings(settings)
    assert "c@example.com" in fetcher.user_agent
    assert fetcher.delay_seconds == 3.0
    fetcher.close()


def test_200_returns_content_and_text() -> None:
    fetcher, _, _ = make_fetcher({"/iona/": ok("<h1>IONA – ă î ș ț</h1>")})
    result = fetcher.get(f"{BASE}/iona/")
    assert result.status_code == 200
    assert "ă î ș ț" in result.text


def test_fixed_delay_between_requests() -> None:
    fetcher, fake, _ = make_fetcher({"/a/": ok(), "/b/": ok()}, delay=2.0)
    fetcher.get(f"{BASE}/a/")  # robots.txt first, then /a/ after 2 s
    fetcher.get(f"{BASE}/b/")  # another 2 s
    assert fake.sleeps == [2.0, 2.0]
    assert fetcher.request_count == 3


# ---- robots.txt -------------------------------------------------------------


def test_robots_disallow_is_respected_without_requesting() -> None:
    fetcher, _, seen = make_fetcher({"/wp-admin/options.php": ok()})
    with pytest.raises(RobotsDisallowed):
        fetcher.get(f"{BASE}/wp-admin/options.php")
    assert [r.url.path for r in seen] == ["/robots.txt"]


def test_robots_allow_exception_and_cache() -> None:
    fetcher, _, seen = make_fetcher({})
    assert fetcher.is_allowed(f"{BASE}/wp-admin/admin-ajax.php")
    assert fetcher.is_allowed(f"{BASE}/repertoriu/")
    assert not fetcher.is_allowed(f"{BASE}/wp-admin/")
    assert [r.url.path for r in seen] == ["/robots.txt"]  # fetched once


def test_real_robots_fixture_rules() -> None:
    """The site's real robots.txt (saved 2026-12-05) applied to the URLs we plan to crawl."""
    real = (Path(__file__).parent / "fixtures" / "robots.txt").read_text(encoding="utf-8")
    fetcher, _, _ = make_fetcher({}, robots=real)
    for allowed in (
        "/repertoriu/",
        "/iona/",
        "/evenimente/luna/2026-12/",
        "/eveniment/iona-3decembrie/",
        "/wp-content/uploads/Afis-IONA-WEB-2024.jpg",
        "/wp-admin/admin-ajax.php",
    ):
        assert fetcher.is_allowed(BASE + allowed), allowed
    for blocked in ("/wp-admin/", "/wp-admin/edit.php"):
        assert not fetcher.is_allowed(BASE + blocked), blocked


def test_robots_404_allows_everything() -> None:
    fetcher, _, _ = make_fetcher({}, robots=404)
    assert fetcher.is_allowed(f"{BASE}/wp-admin/")


def test_robots_5xx_disallows_everything() -> None:
    fetcher, _, _ = make_fetcher({"/iona/": ok()}, robots=503)
    with pytest.raises(RobotsDisallowed):
        fetcher.get(f"{BASE}/iona/")


def test_robots_crawl_delay_raises_our_delay() -> None:
    fetcher, _, _ = make_fetcher({}, robots="User-agent: *\nCrawl-delay: 5\n", delay=2.0)
    fetcher.is_allowed(f"{BASE}/x/")
    assert fetcher.delay_seconds == 5.0


# ---- errors and retries -----------------------------------------------------


def test_404_raises_page_not_found_without_retry() -> None:
    fetcher, _, seen = make_fetcher({"/gone/": status(404)})
    with pytest.raises(PageNotFound):
        fetcher.get(f"{BASE}/gone/")
    assert [r.url.path for r in seen].count("/gone/") == 1


def test_429_honours_retry_after_then_succeeds() -> None:
    fetcher, fake, seen = make_fetcher(
        {"/iona/": [status(429, {"Retry-After": "7"}), ok()]}, delay=2.0
    )
    result = fetcher.get(f"{BASE}/iona/")
    assert result.status_code == 200
    # 2 s politeness delay, then 7 s from Retry-After (larger than the 2 s backoff)
    assert fake.sleeps == [2.0, 7.0]
    assert [r.url.path for r in seen].count("/iona/") == 2


def test_retry_after_too_long_stops_the_crawl() -> None:
    fetcher, _, _ = make_fetcher({"/iona/": status(429, {"Retry-After": "3600"})})
    with pytest.raises(CrawlBlocked, match="Retry-After"):
        fetcher.get(f"{BASE}/iona/")


def test_500_retries_with_exponential_backoff_then_gives_up() -> None:
    fetcher, fake, seen = make_fetcher(
        {"/iona/": status(500)}, delay=0.0, max_retries=3, backoff_base=1.0
    )
    with pytest.raises(FetchError, match="gave up after 4 attempts"):
        fetcher.get(f"{BASE}/iona/")
    assert fake.sleeps == [1.0, 2.0, 4.0]
    assert [r.url.path for r in seen].count("/iona/") == 4


def test_500_then_success() -> None:
    fetcher, _, _ = make_fetcher({"/iona/": [status(503), ok()]}, delay=0.0)
    assert fetcher.get(f"{BASE}/iona/").status_code == 200


def test_timeout_retries_then_raises_fetch_error() -> None:
    fetcher, _, seen = make_fetcher({"/slow/": timeout()}, delay=0.0, max_retries=2)
    with pytest.raises(FetchError, match="timeout"):
        fetcher.get(f"{BASE}/slow/")
    assert [r.url.path for r in seen].count("/slow/") == 3


def test_timeout_then_success() -> None:
    fetcher, _, _ = make_fetcher({"/slow/": [timeout(), ok()]}, delay=0.0)
    assert fetcher.get(f"{BASE}/slow/").status_code == 200


def test_other_4xx_is_a_page_error_not_retried() -> None:
    fetcher, _, seen = make_fetcher({"/bad/": status(400)})
    with pytest.raises(FetchError, match="HTTP 400"):
        fetcher.get(f"{BASE}/bad/")
    assert [r.url.path for r in seen].count("/bad/") == 1


# ---- stop conditions --------------------------------------------------------


def test_403_stops_the_crawl() -> None:
    fetcher, _, _ = make_fetcher({"/iona/": status(403)})
    with pytest.raises(CrawlBlocked, match="403"):
        fetcher.get(f"{BASE}/iona/")


def test_redirect_to_login_stops_the_crawl() -> None:
    routes: dict[str, Handler | list[Handler]] = {
        "/private/": lambda r: httpx.Response(302, headers={"Location": "/wp-login.php"}),
        "/wp-login.php": ok("<form>login</form>"),
    }
    fetcher, _, _ = make_fetcher(routes)
    with pytest.raises(CrawlBlocked, match="login"):
        fetcher.get(f"{BASE}/private/")


def test_bot_challenge_page_stops_the_crawl() -> None:
    challenge = "<html><head><title>Just a moment...</title></head></html>"
    fetcher, _, _ = make_fetcher({"/iona/": ok(challenge)})
    with pytest.raises(CrawlBlocked, match="challenge"):
        fetcher.get(f"{BASE}/iona/")


def test_repeated_failures_stop_the_crawl() -> None:
    fetcher, _, _ = make_fetcher(
        {f"/p{i}/": status(500) for i in range(3)},
        delay=0.0,
        max_retries=0,
        max_consecutive_failures=3,
    )
    for i in range(2):
        with pytest.raises(FetchError):
            fetcher.get(f"{BASE}/p{i}/")
    with pytest.raises(CrawlBlocked, match="3 consecutive failures"):
        fetcher.get(f"{BASE}/p2/")


def test_success_resets_failure_streak() -> None:
    routes: dict[str, Handler | list[Handler]] = {"/bad/": status(500), "/good/": ok()}
    fetcher, _, _ = make_fetcher(routes, delay=0.0, max_retries=0, max_consecutive_failures=2)
    with pytest.raises(FetchError):
        fetcher.get(f"{BASE}/bad/")
    fetcher.get(f"{BASE}/good/")
    with pytest.raises(FetchError):  # streak restarted, so no CrawlBlocked yet
        fetcher.get(f"{BASE}/bad/")


# ---- Retry-After parsing ----------------------------------------------------


def test_parse_retry_after_seconds_and_date() -> None:
    now = datetime(2026, 12, 5, 12, 0, 0, tzinfo=UTC)
    assert parse_retry_after("120") == 120.0
    assert parse_retry_after("Sat, 05 Dec 2026 12:00:30 GMT", now=now) == 30.0
    assert parse_retry_after("Sat, 05 Dec 2026 11:00:00 GMT", now=now) == 0.0
    assert parse_retry_after("soon") is None
    assert parse_retry_after(None) is None
