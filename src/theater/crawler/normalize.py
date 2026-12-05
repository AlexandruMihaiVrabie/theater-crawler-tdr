"""Normalization helpers: text cleaning, dates, durations, titles, URLs, event matching."""

from __future__ import annotations

import hashlib
import html
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from urllib.parse import urlsplit, urlunsplit

from bs4 import BeautifulSoup

RO_MONTHS = {
    "ianuarie": 1,
    "februarie": 2,
    "martie": 3,
    "aprilie": 4,
    "mai": 5,
    "iunie": 6,
    "iulie": 7,
    "august": 8,
    "septembrie": 9,
    "octombrie": 10,
    "noiembrie": 11,
    "decembrie": 12,
}

_WS_RE = re.compile(r"[ \t\r\f\v   ]+")
_EVENT_TITLE_RE = re.compile(
    r"^\s*(?P<time>\d{1,2}[:.]\d{2})?\s*(?P<title>.*?)\s*(?:\((?P<venue>[^()]*)\))?\s*$"
)
_SIZE_SUFFIX_RE = re.compile(r"-(\d{2,5})x(\d{2,5})(?=\.[A-Za-z0-9]+$)")
_DURATION_RE = re.compile(
    r"(?:(?P<h>\d+)\s*(?:h|ore|oră|ora)(?![a-zăâîșț]))?\s*(?:și\s*|si\s*)?"
    r"(?:(?P<m>\d+)\s*(?:min|minute|m)?\b)?",
    re.IGNORECASE,
)


# ---- text -----------------------------------------------------------------


def clean_text(value: str | None) -> str | None:
    """Strip HTML tags and entities, normalize whitespace; None/empty -> None.

    Line breaks are kept (one per line); diacritics are preserved.
    """
    if value is None:
        return None
    if "<" in value and ">" in value:
        soup = BeautifulSoup(value, "lxml")
        for br in soup.find_all("br"):
            br.replace_with("\n")
        value = soup.get_text()
    value = html.unescape(value)
    value = unicodedata.normalize("NFC", value)
    lines = [_WS_RE.sub(" ", line).strip() for line in value.splitlines()]
    text = "\n".join(line for line in lines if line)
    return text or None


def strip_diacritics(value: str) -> str:
    """Remove combining marks (ă -> a, ș/ş -> s, ö -> o)."""
    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def normalize_key(value: str) -> str:
    """Lower-case, no diacritics, punctuation -> spaces, collapsed whitespace."""
    value = strip_diacritics(html.unescape(value)).casefold()
    value = re.sub(r"[^0-9a-z]+", " ", value)
    return value.strip()


# ---- event titles and show titles -------------------------------------------


@dataclass(frozen=True)
class EventTitle:
    """Parts of a calendar event title like `19:00 IONA (sala „Iosif Naghiu”)`."""

    time: str | None
    title: str
    venue: str | None


def parse_event_title(raw: str) -> EventTitle:
    """Split an event title into time prefix, show title and venue suffix."""
    text = clean_text(raw) or ""
    text = " ".join(text.split())
    match = _EVENT_TITLE_RE.match(text)
    assert match is not None  # the pattern matches any string
    time = match.group("time")
    venue = match.group("venue")
    return EventTitle(
        time=time.replace(".", ":") if time else None,
        title=match.group("title").strip(),
        venue=normalize_venue(venue) if venue else None,
    )


def normalize_venue(value: str) -> str | None:
    """Clean a venue name and capitalize its first letter (`sala „X”` -> `Sala „X”`)."""
    text = clean_text(value)
    if not text:
        return None
    text = " ".join(text.split())
    return text[0].upper() + text[1:]


def normalize_title(value: str) -> str:
    """Matching key for a show: no time prefix, venue suffix, case, diacritics, punctuation."""
    return normalize_key(parse_event_title(value).title)


# ---- dates, durations, age ----------------------------------------------------


def parse_ro_date(value: str | None) -> date | None:
    """Parse a full date (`18 februarie 2018`, `03.03.2023`); month-only dates return None."""
    if not value:
        return None
    numeric = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b", value)
    if numeric:
        day, month, year = (int(g) for g in numeric.groups())
    else:
        match = re.search(r"\b(\d{1,2}) ([a-z]+) (\d{4})\b", normalize_key(value))
        if not match or match.group(2) not in RO_MONTHS:
            return None
        day, month, year = int(match.group(1)), RO_MONTHS[match.group(2)], int(match.group(3))
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_iso_local(value: str | None) -> datetime | None:
    """Parse an ISO datetime and keep the wall-clock time (the site's offset is unreliable)."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return parsed.replace(tzinfo=None)


def looks_like_duration(line: str) -> bool:
    """True for lines like `1h 10 (fără pauză)`, `1h 45`, `90 min`, `2 ore`."""
    return bool(re.match(r"^\s*\d+\s*(?:(?:h|ore|oră|ora)(?![a-zăâîșț])|min)", line, re.IGNORECASE))


def parse_duration_minutes(value: str | None) -> int | None:
    """Convert a duration text to minutes when possible (`1h 10` -> 70, `90 min` -> 90)."""
    if not value or not looks_like_duration(value):
        return None
    head = re.split(r"[(,;]", value, maxsplit=1)[0]
    match = _DURATION_RE.match(head.strip())
    if not match or not (match.group("h") or match.group("m")):
        return None
    hours = int(match.group("h") or 0)
    minutes = int(match.group("m") or 0)
    if match.group("h") is None and not re.search(r"min", head, re.IGNORECASE):
        return None  # a bare number is not a duration
    total = hours * 60 + minutes
    return total or None


def parse_age(line: str) -> str | None:
    """Return the age text if the line is an age recommendation.

    `+ 14 ani` and `16+` are returned as published (a trailing note in parentheses is
    dropped); restriction sentences such as `NU au acces în sală persoanele sub 14 ani!`
    are returned whole, because rewriting them would change what the site says.
    """
    text = " ".join(line.split())
    short = re.sub(r"\s*\([^()]*\)\s*$", "", text)  # "+ 18 ani (conține scene ...)"
    if re.fullmatch(r"\+\s*\d{1,2}\s*(ani)?", short, re.IGNORECASE) or re.fullmatch(
        r"\d{1,2}\s*\+", short
    ):
        return short
    match = re.search(
        r"(?:recomandat|varsta|vârsta)[^0-9+]*(\+?\s*\d{1,2}\s*\+?\s*ani)", text, re.I
    )
    if match:
        return match.group(1).strip()
    if re.search(r"\bsub\s+\d{1,2}\s+ani\b", text, re.IGNORECASE) and len(text) <= 120:
        return text
    return None


# ---- URLs and posters ---------------------------------------------------------


def normalize_url(url: str) -> str:
    """Canonical form used for deduplication: https, lower-case host, no query/fragment."""
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    if parts.port and parts.port not in (80, 443):
        host = f"{host}:{parts.port}"
    path = parts.path or "/"
    if not path.endswith("/") and "." not in path.rsplit("/", 1)[-1]:
        path += "/"
    return urlunsplit(("https", host, path, "", ""))


def url_hash(url: str) -> str:
    """SHA-256 hex digest of the normalized URL."""
    return hashlib.sha256(normalize_url(url).encode("utf-8")).hexdigest()


def strip_size_suffix(url: str) -> str:
    """`Afis-IONA-723x1024.jpg` -> `Afis-IONA.jpg` (WordPress resized variant -> original)."""
    return _SIZE_SUFFIX_RE.sub("", url)


# A "web-sized" poster: WordPress variant whose longest side is in this range (px).
WEB_POSTER_SIDE = (600, 1100)


def poster_candidates(src: str | None, srcset: str | None = None) -> list[str]:
    """Poster URLs in order of preference.

    1. web-sized WordPress variants (longest side 600-1100 px), largest first: originals are
       often print files of 10-30 MB;
    2. the original (no `-WxH` suffix);
    3. every other variant, largest first.
    """
    found: list[tuple[int, str]] = []
    if srcset:
        for part in srcset.split(","):
            pieces = part.strip().split()
            if not pieces:
                continue
            width = 0
            if len(pieces) > 1 and pieces[1].endswith("w") and pieces[1][:-1].isdigit():
                width = int(pieces[1][:-1])
            found.append((width, pieces[0]))
    ordered: list[str] = []
    for url in [src, *(u for _, u in sorted(found, reverse=True))]:
        if url:
            original = strip_size_suffix(url)
            for candidate in (original, url):
                if candidate not in ordered:
                    ordered.append(candidate)
    originals = [u for u in ordered if not _SIZE_SUFFIX_RE.search(u)]
    resized = sorted(
        (u for u in ordered if _SIZE_SUFFIX_RE.search(u)), key=lambda u: -_longest_side(u)
    )
    low, high = WEB_POSTER_SIDE
    web = [u for u in resized if low <= _longest_side(u) <= high]
    return web + originals + [u for u in resized if u not in web]


def _longest_side(url: str) -> int:
    match = _SIZE_SUFFIX_RE.search(url)
    return max(int(match.group(1)), int(match.group(2))) if match else 0


# ---- matching events to shows -------------------------------------------------


@dataclass(frozen=True)
class MatchResult:
    """Outcome of matching one event title against the known shows."""

    show_key: str | None
    method: str  # "exact", "prefix" or "none"


def build_title_index(shows: Iterable[tuple[str, Iterable[str]]]) -> dict[str, str]:
    """Map normalized title variants to a show key (e.g. its URL)."""
    index: dict[str, str] = {}
    for show_key, titles in shows:
        for title in titles:
            if title:
                index.setdefault(normalize_title(title), show_key)
    return index


def match_title(event_title: str, index: dict[str, str]) -> MatchResult:
    """Match an event title: exact normalized title, else a unique word-prefix match."""
    key = normalize_title(event_title)
    if not key:
        return MatchResult(None, "none")
    if key in index:
        return MatchResult(index[key], "exact")
    candidates = {
        show
        for title, show in index.items()
        if title.startswith(key + " ") or key.startswith(title + " ")
    }
    if len(candidates) == 1:
        return MatchResult(candidates.pop(), "prefix")
    return MatchResult(None, "none")
