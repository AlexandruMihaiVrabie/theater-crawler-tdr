"""HTML parsers for the repertoire list, the monthly calendar and show pages.

Parsers are pure functions (HTML in, dataclasses out); they never invent values:
anything the page does not publish is returned as None or an empty list.
"""

from __future__ import annotations

import html as html_lib
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Tag

from theater.crawler.normalize import (
    clean_text,
    looks_like_duration,
    normalize_key,
    normalize_url,
    parse_age,
    parse_duration_minutes,
    parse_event_title,
    parse_iso_local,
    parse_ro_date,
    poster_candidates,
)

logger = logging.getLogger(__name__)

SITE_HOST = "teatruldramaturgilor.ro"


class ParseError(ValueError):
    """The page does not have the structure the parser expects."""


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "lxml")


def _same_site(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return host == SITE_HOST or host.endswith("." + SITE_HOST)


# =============================================================================
# Repertoire list (/repertoriu/)
# =============================================================================


@dataclass
class RepertoireEntry:
    """One show card from /repertoriu/."""

    url: str
    title: str | None
    is_current: bool
    card_image: str | None = None  # fallback poster when the show page has none


def parse_repertoire(html: str) -> list[RepertoireEntry]:
    """Return the show cards of the "REPERTORIU CURENT" and "ARHIVA" grids (deduplicated)."""
    soup = _soup(html)
    entries: dict[str, RepertoireEntry] = {}
    for container in soup.select("div.vc_grid-container"):
        heading = container.find_previous("h2")
        key = normalize_key(heading.get_text(" ")) if heading else ""
        if "repertoriu curent" in key:
            is_current = True
        elif "arhiva" in key:
            is_current = False
        else:
            logger.warning("Skipping a grid under an unknown heading: %r", key)
            continue
        for link in container.select("div.vc_grid-item a.vc_gitem-link[href]"):
            href = str(link["href"])
            if not _same_site(href):
                continue
            url = normalize_url(href)
            title = clean_text(str(link.get("title") or "")) or clean_text(link.get_text())
            card = link.find_parent("div", class_="vc_grid-item")
            img = card.select_one("img.vc_gitem-zone-img[src]") if card else None
            if url not in entries:
                entries[url] = RepertoireEntry(
                    url=url,
                    title=title,
                    is_current=is_current,
                    card_image=str(img["src"]) if img else None,
                )
            elif is_current:
                entries[url].is_current = True  # listed in both grids: current wins
    if not entries:
        raise ParseError("No show cards found on the repertoire page")
    return list(entries.values())


# =============================================================================
# Monthly calendar (/evenimente/luna/YYYY-MM/)
# =============================================================================

EVENT_STATUS = {
    "eventscheduled": "scheduled",
    "eventcancelled": "cancelled",
    "eventpostponed": "postponed",
    "eventrescheduled": "rescheduled",
    "eventmovedonline": "moved online",
}
# Category slugs (CSS classes) -> labels shown on the site's event pages.
EVENT_CATEGORIES = {"teatrutdr": "TeatruTDR", "eveniment": "Eveniment"}


@dataclass
class EventData:
    """One performance from the calendar."""

    url: str
    raw_title: str
    show_title: str
    venue: str | None
    start_at: datetime
    end_at: datetime | None
    status: str | None
    performance_type: str | None
    poster_url: str | None


@dataclass
class MonthParse:
    """Events of one calendar month plus anything that could not be parsed."""

    events: list[EventData] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _json_ld_events(soup: BeautifulSoup) -> dict[str, dict]:
    found: dict[str, dict] = {}
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except json.JSONDecodeError:
            continue
        for item in data if isinstance(data, list) else [data]:
            if isinstance(item, dict) and item.get("@type") == "Event" and item.get("url"):
                found.setdefault(normalize_url(item["url"]), item)
    return found


def _status(value: str | None) -> str | None:
    if not value:
        return None
    key = value.rstrip("/").rsplit("/", 1)[-1].lower()
    return EVENT_STATUS.get(key, key)


def parse_month(html: str) -> MonthParse:
    """Parse the events shown in a month view (grid for membership, JSON-LD for details)."""
    soup = _soup(html)
    view = soup.select_one(".tribe-events-view--month")
    if view is None:
        raise ParseError("Month view not found")

    grid: dict[str, str | None] = {}
    for article in view.select("article.tribe-events-calendar-month__calendar-event"):
        link = article.select_one("a[href*='/eveniment/']")
        if link is None:
            continue
        slugs = [
            c.removeprefix("tribe_events_cat-")
            for c in article.get("class", [])
            if c.startswith("tribe_events_cat-")
        ]
        category = EVENT_CATEGORIES.get(slugs[0], slugs[0]) if slugs else None
        grid.setdefault(normalize_url(str(link["href"])), category)

    ld = _json_ld_events(soup)
    result = MonthParse()
    for url, category in grid.items():
        item = ld.get(url)
        if item is None:
            result.warnings.append(f"{url}: listed in the grid but missing from JSON-LD")
            continue
        raw_title = clean_text(html_lib.unescape(item.get("name") or "")) or ""
        start_at = parse_iso_local(item.get("startDate"))
        if not raw_title or start_at is None:
            result.warnings.append(f"{url}: missing title or start date")
            continue
        end_at = parse_iso_local(item.get("endDate"))
        if end_at is not None and end_at < start_at:
            result.warnings.append(f"{url}: end before start, end time dropped")
            end_at = None
        parts = parse_event_title(raw_title)
        image = item.get("image")
        result.events.append(
            EventData(
                url=url,
                raw_title=raw_title,
                show_title=parts.title,
                venue=parts.venue,
                start_at=start_at,
                end_at=end_at,
                status=_status(item.get("eventStatus")),
                performance_type=category,
                poster_url=image if isinstance(image, str) else None,
            )
        )
    return result


# =============================================================================
# Show pages (/<slug>/)
# =============================================================================

CAST_LABELS = {
    "distributie",
    "distributia",
    "cu",
    "in distributie",
    "interpreti",
    "interpreteaza",
    "joaca",
}
CAST_LABEL_PREFIXES = (
    "distributie ",
    "distributia ",
    "interpreteaza",
    "interpreti ",
    "cu participarea",
)
AUTHOR_LABELS = {"de", "dupa", "text", "autor"}
# "regie TUDOR LICU": lower-case role and upper-case name on one line, no colon.
ROLE_NAME_LINE_RE = re.compile(
    r"^(?P<role>[a-zăâîșşțţ][a-zăâîșşțţ&,.\- ]*?)\s+(?P<name>[A-ZĂÂÎȘŞȚŢ„\"][^a-zăâîșşțţ]*)$"
)
PREMIERE_PREFIXES = ("premier", "prima reprezentatie")
IGNORED_LABEL_PREFIXES = (
    "coproductie",
    "productie",
    "parteneriat",
    "in parteneriat",
    "atentie",
    "spectacol suspendat",
    "spectacol amanat",
)
# Labels written without a colon (e.g. "regie<br>MARA OPREA"); matched on lower-case lines only.
COLONLESS_TEAM_RE = re.compile(
    r"^(regie|regia|decor|costume|scenografie|scenografia|muzica|coregrafie|coregrafia|"
    r"miscare scenica|sound design|light design|lighting design|lumini|video|traducere|"
    r"adaptare|dramatizare|dramaturgie|asistent regie|versiune scenica|coordonare scenica)\b"
)
# Words that make a label a production role (so it ends a cast list instead of being a
# character name). Matched anywhere in the normalized label.
TEAM_ROLE_WORDS_RE = re.compile(
    r"\b(regie|regia|regizor|decor|costume|scenografi\w*|muzic\w*|coregrafi\w*|lumini|light|"
    r"lighting|sound|video|dramaturg\w*|traducere|adaptare|dramatizare|asistent\w*|miscare|"
    r"grafic\w*|design|consultant\w*|machiaj|foto\w*|productie|coordonare|concept\w*|"
    r"directia|orchestra\w*|orchestratie|univers vizual|versiune)\b"
)
# Team roles that identify the director / the author when the header credit line lacks them.
DIRECTOR_ROLE_RE = re.compile(
    r"\b(regie|regia|regizor|coordonare scenica|directia de scena|un spectacol de)\b"
)
AUTHOR_ROLE_RE = re.compile(r"^(dramaturg|text|autor|de)\b")
DATE_LINE_RE = re.compile(r"^\d{1,2}\.\d{1,2}(\.\d{2,4})?\s*,?\s*\d{1,2}[:.]\d{2}")
INLINE_LABEL_RE = re.compile(r"^(?P<label>[^:]{1,60}):\s*(?P<value>.+)$")
DASH_RE = re.compile(r"\s+[–—-]\s+")
MAX_NAME_WORDS = 5  # per person, after removing "(...)" notes such as "(voce)"
LONG_HEADING_CHARS = 80  # a longer <h2>/<h3> in the main column is description text

# Header credit line: role words (possibly combined: "text și regie") followed by a name.
_CREDIT_ROLES = (
    (r"un spectacol de", "director"),
    (r"direc[țţt]ia de scen[ăa]", "director"),
    (r"coordonare scenic[ăa]", "director"),
    (r"conceptul [șşs]i regia", "director"),
    (r"regia", "director"),
    (r"regie", "director"),
    (r"regizor", "director"),
    (r"text", "author"),
    (r"dup[ăa]", "author"),
    (r"de", "author"),
)
_CREDIT_ROLE_ALT = "|".join(pattern for pattern, _ in _CREDIT_ROLES)
_CREDIT_PART_RE = re.compile(
    rf"^\s*(?P<roles>(?:{_CREDIT_ROLE_ALT})(?:\s*(?:[șşs]i|&)\s*(?:{_CREDIT_ROLE_ALT}))*)"
    rf"\s*:?\s+(?P<name>\S.*)$",
    re.IGNORECASE,
)


@dataclass
class ShowData:
    """Everything a show page publishes (None / empty when not published)."""

    url: str
    title: str
    author: str | None = None
    director: str | None = None
    description: str | None = None
    duration_text: str | None = None
    duration_minutes: int | None = None
    age_recommendation: str | None = None
    premiere_date: date | None = None
    premiere_text: str | None = None
    cast: list[dict[str, str]] = field(default_factory=list)
    team: list[dict[str, str]] = field(default_factory=list)
    poster_candidates: list[str] = field(default_factory=list)
    archive_marker: bool = False
    genre: str | None = None  # not published by the site
    language: str | None = None  # not published by the site


def _in_noise_container(el: Tag, stop: Tag) -> bool:
    """True inside a review `.box` or a ticket widget (class or id containing "ticket")."""
    parent = el.parent
    while parent is not None and parent is not stop:
        classes = parent.get("class", [])
        ident = str(parent.get("id", "")).lower()
        if "box" in classes or "ticket" in ident or any("ticket" in c.lower() for c in classes):
            return True
        parent = parent.parent
    return False


def _is_noise(el: Tag, column: Tag) -> bool:
    """Review quotes, ticket widgets and multi-column review grids are not content."""
    if el.find_parent("blockquote"):
        return True
    if _in_noise_container(el, column):
        return True
    inner_row = el.find_parent(class_="vc_inner")
    return bool(
        inner_row is not None and len(inner_row.find_all(class_="wpb_column", recursive=False)) > 1
    )


def _top_columns(wrapper: Tag) -> list[Tag]:
    return [
        col
        for col in wrapper.find_all(class_="wpb_column")
        if not col.find_parent(class_="wpb_column")
    ]


def _paragraph_lines(p: Tag) -> list[str]:
    text = clean_text(p.decode_contents())
    return text.splitlines() if text else []


def _parse_credit_line(text: str) -> tuple[str | None, str | None]:
    """Header credit line -> (author, director).

    Formats seen: `de A | regia B`, `după A, regia B`, `de A | coordonare scenică B`,
    `text și regie A` (A is both), `direcția de scenă B`, `un spectacol de B`.
    """
    text = " ".join(text.replace(">>>", " ").split())
    authors: list[str] = []
    directors: list[str] = []
    last: list[list[str]] = []
    for part in re.split(r"\s*[|,]\s*", text):
        if not part.strip():
            continue
        match = _CREDIT_PART_RE.match(part)
        if match:
            name = match.group("name").strip()
            kinds = {
                kind
                for token in re.findall(_CREDIT_ROLE_ALT, match.group("roles"), re.IGNORECASE)
                for pattern, kind in _CREDIT_ROLES
                if re.fullmatch(pattern, token, re.IGNORECASE)
            }
            last = []
            if "author" in kinds:
                authors[:] = [name]
                last.append(authors)
            if "director" in kinds:
                directors[:] = [name]
                last.append(directors)
        elif ":" in part or len(part.split()) > MAX_NAME_WORDS:
            last = []  # another credit ("Scenariul: X"): not a continuation
        else:
            for names in last:  # "de A, B": a second name for the previous role
                names.append(part.strip())
    return ", ".join(authors) or None, ", ".join(directors) or None


def _parse_cast_line(
    line: str, cast: list[dict[str, str]], character_hint: str | None = None
) -> bool:
    """Add one cast line to `cast`; return False if the line does not look like cast.

    `character_hint` is a character announced on the previous line ("TANȚI, secretară:").
    """
    key = normalize_key(line)
    if key in {"si", "and"}:
        return True
    paren = re.fullmatch(r"\(\s*([^()]+?)\s*\)", line)
    if paren:
        if cast and "character" not in cast[-1]:
            cast[-1]["character"] = paren.group(1)
        return True
    character = name = None
    inline = INLINE_LABEL_RE.match(line)
    dash = DASH_RE.split(line, maxsplit=1)
    if inline:
        character, name = inline.group("label").strip(), inline.group("value").strip()
    elif len(dash) == 2:
        character, name = dash[0].strip(), dash[1].strip()
    else:
        named = re.fullmatch(r"(.+?)\s*\(\s*([^()]+?)\s*\)", line)  # NAME (character)
        if named:
            name, character = named.group(1).strip(), named.group(2).strip()
        else:
            name = line.strip()
    # Alternating actors ("A / B / C") are kept together; each one must look like a name.
    bare = re.sub(r"\([^()]*\)", " ", name or "")  # notes like "(voce)", "(conf. univ. dr.)"
    people = [p.strip() for p in bare.split("/")]
    if (
        not name
        or any(not p or len(p.split()) > MAX_NAME_WORDS for p in people)
        or bare.strip().endswith((".", "!", "?"))
    ):
        return False
    entry = {"name": name}
    character = character or character_hint
    if character:
        entry["character"] = character
    cast.append(entry)
    return True


def _label_mode(label: str) -> tuple[str, str | None]:
    """Classify a label: ("cast"|"cast_author"|"premiere"|"author"|"ignore"|"team", role)."""
    key = normalize_key(label)
    if key in CAST_LABELS or key.startswith(CAST_LABEL_PREFIXES):
        return "cast", None
    words = set(key.split(" si "))
    if len(words) > 1 and words <= CAST_LABELS | AUTHOR_LABELS and words & CAST_LABELS:
        return "cast_author", None  # "Cu și de: NAME" (performer and author)
    if key.startswith(PREMIERE_PREFIXES):
        return "premiere", None
    if key in AUTHOR_LABELS:
        return "author", None
    if key.startswith(IGNORED_LABEL_PREFIXES):
        return "ignore", None
    if key in {"durata", "durată"}:
        return "duration", None
    return "team", label.strip()


def _is_short_label(text: str) -> bool:
    return 0 < len(text.split()) <= 6 and not re.search(r"\d", text)


def _parse_details(show: ShowData, paragraphs: list[list[str]]) -> None:
    """Line-based state machine over the details column (see docs/site-notes.md)."""
    title_key = normalize_key(show.title)
    mode: str | None = None
    role: str | None = None
    label_paragraph = -1  # index of the paragraph where the current label was set
    got_value = False  # the current label already received a value
    character_hint: str | None = None  # cast: "CHARACTER, description:" on its own line
    cast_is_author = False  # "Cu și de:": the performers are also the authors
    character_paragraph = -1  # paragraph holding "Character: Name" cast lines

    def set_mode(new_mode: str | None, new_role: str | None, paragraph: int) -> None:
        nonlocal mode, role, label_paragraph, character_hint, got_value, cast_is_author
        cast_is_author = new_mode == "cast_author"
        if cast_is_author:
            new_mode = "cast"
        mode, role, label_paragraph, character_hint = new_mode, new_role, paragraph, None
        got_value = False

    def add_cast(line: str, hint: str | None = None) -> bool:
        before = len(show.cast)
        if not _parse_cast_line(line, show.cast, hint):
            return False
        if cast_is_author and len(show.cast) > before and not show.author:
            show.author = show.cast[-1]["name"]
        return True

    def take_value(value: str) -> bool:
        nonlocal got_value
        got_value = True
        if mode == "team" and role:
            if not _looks_like_people(value):
                return False
            show.team.append({"role": role, "name": value})
        elif mode == "author":
            show.author = show.author or value
        elif mode == "premiere":
            show.premiere_text = show.premiere_text or value
            show.premiere_date = show.premiere_date or parse_ro_date(value)
        elif mode == "duration":
            show.duration_text = show.duration_text or value
        return True

    for index, lines in enumerate(paragraphs):
        for line in lines:
            key = normalize_key(line)
            if not key or key.startswith("cumpara bilet"):
                continue
            stripped = line.rstrip()
            # 1. "Label:" alone on a line (in a cast list, an unknown label is a character)
            if stripped.endswith(":"):
                label = stripped[:-1].strip()
                label_mode, label_role = _label_mode(label)
                if mode == "cast" and label_mode == "team" and not _is_team_role(label):
                    character_hint = label
                    continue
                # Cast labels can be long: "Interpretează elevii Colegiului ...:"
                if _is_short_label(label) or label_mode == "cast":
                    set_mode(label_mode, label_role, index)
                    continue
            # 2. "Label: value" on one line (in cast mode: "Character: Name")
            inline = INLINE_LABEL_RE.match(line)
            if inline and _is_short_label(inline.group("label")):
                label_mode, label_role = _label_mode(inline.group("label"))
                value = inline.group("value").strip()
                # In a cast list, "Character: Name" is cast, unless the label is a team role.
                # Inside a paragraph of "Character: Name" lines, a role-like label is still a
                # character (a play with a character called "Asistent regie").
                if (
                    mode == "cast"
                    and label_mode == "team"
                    and (not _is_team_role(inline.group("label")) or character_paragraph == index)
                    and add_cast(line)
                ):
                    character_paragraph = index
                    continue
                if DATE_LINE_RE.match(value):  # "SPECTACOL SUSPENDAT: 11.06, 19:00"
                    continue
                set_mode(label_mode, label_role, index)
                if mode == "cast":
                    add_cast(value)
                else:
                    take_value(value)
                continue
            # 3. Labels written without a colon ("regie", "de", "cu", "DISTRIBUȚIA")
            if key in AUTHOR_LABELS or key in CAST_LABELS or key.startswith(CAST_LABEL_PREFIXES):
                set_mode(*_label_mode(line), index)
                continue
            if _is_colonless_label(line, key):
                set_mode(*_label_mode(line), index)
                continue
            # "regie TUDOR LICU": role and name on one line
            role_name = ROLE_NAME_LINE_RE.match(line.strip())
            if role_name and _is_colonless_label(role_name.group("role"), None):
                credit_role, name = role_name.group("role").strip(), role_name.group("name").strip()
                credit_mode, _ = _label_mode(credit_role)
                if credit_mode == "author":
                    show.author = show.author or name
                elif credit_mode == "cast":
                    set_mode("cast", None, index)
                    add_cast(name)
                    continue
                elif credit_mode == "team":
                    show.team.append({"role": credit_role, "name": name})
                set_mode(None, None, index)
                continue
            # 4. Values for the current label
            if mode == "cast":
                if add_cast(line, character_hint):
                    character_hint = None
                    continue
                set_mode(None, None, index)  # not a cast line: handle it as a free line
            elif mode in {"team", "author", "premiere", "duration"}:
                if take_value(line.strip()):
                    continue
                set_mode(None, None, index)
            elif mode == "ignore":
                continue
            # 5. Free lines before/between labels
            if "spectacol din arhiva" in key:
                show.archive_marker = True
            elif looks_like_duration(line):
                show.duration_text = show.duration_text or line.strip()
            elif parse_age(line):
                show.age_recommendation = show.age_recommendation or parse_age(line)
            elif DATE_LINE_RE.match(line) or key == title_key:
                continue
            elif re.match(r"^(de|dupa)\s", key) and not show.author:
                show.author = re.sub(r"^\s*(de|după|dupa)\s+", "", line, flags=re.I).strip()
        # "Label:<br>value" ends with its paragraph. A label standing alone in its paragraph
        # keeps going: its values follow in separate paragraphs. Cast lists always continue.
        if mode != "cast" and label_paragraph == index and got_value:
            set_mode(None, None, index)


def _is_colonless_label(line: str, key: str | None) -> bool:
    """A short all-lower-case line ("regie", "imagine live action") used as a label."""
    text = line.strip()
    key = key if key is not None else normalize_key(text)
    return (
        text == text.lower()
        and not text.startswith("(")
        and not re.search(r"\d", text)
        and key not in {"", "si", "and"}
        and (bool(COLONLESS_TEAM_RE.match(key)) or len(key.split()) <= 4)
    )


def _is_team_role(label: str) -> bool:
    return bool(TEAM_ROLE_WORDS_RE.search(normalize_key(label)))


def _looks_like_people(value: str) -> bool:
    """Team values are names ("A", "A / B", "A și B"), not sentences."""
    bare = re.sub(r"\([^()]*\)", " ", value).strip()
    return bool(bare) and len(bare.split()) <= 3 * MAX_NAME_WORDS and not bare.endswith((".", "!"))


def _has_external_link(el: Tag) -> bool:
    return any(
        str(a.get("href", "")).startswith("http") and not _same_site(str(a["href"]))
        for a in el.find_all("a", href=True)
    )


def _description(main_columns: list[Tag]) -> str | None:
    """Description paragraphs from the main column(s), without reviews or ticket widgets.

    Some pages put the whole presentation inside a <blockquote> (creators' notes). Review
    quotes always link to an external publication, so blockquotes *without* external links
    are used as a fallback when no plain paragraph exists. A blockquote introduced by a
    "NAME:" line is a statement presented by the page, so it counts as plain text.
    """
    plain: list[str] = []
    quoted: list[str] = []
    introduced: Tag | None = None  # blockquote announced by a "NAME:" line
    expect_intro = False
    for col in main_columns:
        stop = False
        for el in col.find_all(["h2", "h3", "p", "blockquote"]):
            heading_text = el.get_text(" ", strip=True) if el.name in {"h2", "h3"} else ""
            if heading_text and len(heading_text) <= LONG_HEADING_CHARS:
                if _is_noise(el, col) or "cumpara bilet" in normalize_key(heading_text):
                    continue
                if plain or quoted:
                    stop = True  # a new section (author biography, festivals) follows
                    break
                continue  # a short intro heading before the text ("Ștefan Caraman:")
            if el.name in {"h2", "h3"} and not heading_text:
                continue
            if el.find_parent("p"):
                continue
            if el.name == "blockquote":
                if expect_intro and not _has_external_link(el):
                    introduced = el
                    plain.append(clean_text(el.decode_contents()) or "")
                    expect_intro = False
                    continue
                # Text placed directly in a <blockquote> (no <p> or heading inside it).
                if any(c.get_text(strip=True) for c in el.find_all(["p", "h2", "h3"])):
                    continue
                if not _in_noise_container(el, col) and not _has_external_link(el):
                    text = clean_text(el.decode_contents())
                    if text:
                        quoted.append(text)
                continue
            text = clean_text(el.decode_contents())
            if not text:
                continue
            quote = el.find_parent("blockquote")
            if quote is not None and quote is introduced:
                continue  # already taken whole
            if quote is not None and not _in_noise_container(el, col):
                if not _has_external_link(quote):
                    quoted.append(text)
            elif not _is_noise(el, col):
                if _is_attribution(text):
                    expect_intro = text.endswith(":")  # "GIGI CĂCIULEANU:" + blockquote
                    continue
                if text.startswith(">>>") or normalize_key(text).startswith("galeria foto"):
                    continue  # credit line / trailer link / gallery caption
                plain.append(text)
        if stop:
            break
    plain = [p for p in plain if p]
    return "\n\n".join(plain or quoted) or None


def _is_attribution(text: str) -> bool:
    """A lone upper-case name line ("VASILE TOMA", "GIGI CĂCIULEANU:"), not description."""
    bare = text.strip().rstrip(":").strip()
    return (
        bool(bare)
        and bare == bare.upper()
        and any(ch.isalpha() for ch in bare)
        and not re.search(r"\d", bare)
        and len(bare.split()) <= MAX_NAME_WORDS
    )


_BLOCK_TAGS = ["p", "div", "h3", "h4", "h5", "li"]


def _detail_blocks(details: Tag) -> list[list[str]]:
    """Text lines of every leaf text block (p, or div without block children) in order."""
    blocks: list[list[str]] = []
    for el in details.find_all(_BLOCK_TAGS):
        if el.find_parent("p") or _is_noise(el, details):
            continue
        if el.name != "p" and el.find(_BLOCK_TAGS):
            continue  # container: its children are visited on their own
        lines = _paragraph_lines(el)
        if lines:
            blocks.append(lines)
    return blocks


def _details_column(columns: list[Tag], header: Tag) -> Tag | None:
    """The column under the "DETALII" heading; else the narrow (3/12) side column."""
    for col in columns:
        if any(normalize_key(h.get_text(" ")) == "detalii" for h in col.find_all("h2")):
            return col
    for col in columns:
        classes = col.get("class", [])
        if col is not header and ("col-sm-3" in classes or "vc_col-sm-3" in classes):
            return col
    return None


def _find_poster(details: Tag | None) -> list[str]:
    if details is None:
        return []
    for img in details.find_all("img"):
        src = str(img.get("src") or "")
        if "/wp-content/uploads/" not in src:
            continue
        try:
            width, height = int(img.get("width") or 0), int(img.get("height") or 0)
        except ValueError:
            width = height = 0
        size = re.search(r"-(\d+)x(\d+)\.\w+$", src)
        if (not width or not height) and size:
            width, height = int(size.group(1)), int(size.group(2))
        if width and height and height > width:
            return poster_candidates(src, str(img.get("srcset") or "") or None)
    return []


def parse_show(html: str, url: str) -> ShowData:
    """Parse a show page into ShowData (fields the page does not publish stay None)."""
    soup = _soup(html)
    wrapper = soup.select_one("div.wpb-content-wrapper")
    if wrapper is None:
        raise ParseError(f"{url}: show content wrapper not found")
    columns = _top_columns(wrapper)

    header = next(
        (c for c in columns if any(h.get_text(strip=True) for h in c.find_all("h2"))), None
    )
    if header is None:
        raise ParseError(f"{url}: show title not found")
    credit = next((p for p in header.find_all("p") if ">>>" in p.get_text()), None)
    # The title is the <h2> right before the credit line (some pages have a partner banner
    # <h2> first); without a credit line, the first non-empty <h2>.
    title_tag = credit.find_previous("h2") if credit is not None else None
    if title_tag is None or not title_tag.get_text(strip=True):
        title_tag = next(h for h in header.find_all("h2") if h.get_text(strip=True))
    title = clean_text(title_tag.get_text(" "))
    if not title:
        raise ParseError(f"{url}: empty show title")
    show = ShowData(url=normalize_url(url), title=" ".join(title.split()))
    if credit is not None:
        show.author, show.director = _parse_credit_line(credit.get_text(" "))

    details = _details_column(columns, header)
    main_columns: list[Tag] = []
    for col in columns:
        if col is details:
            break
        if col is not header:
            main_columns.append(col)
    show.description = _description(main_columns)

    if details is not None:
        _parse_details(show, _detail_blocks(details))
    show.duration_minutes = parse_duration_minutes(show.duration_text)
    show.poster_candidates = _find_poster(details)

    # Fall back to the team list for author / director when the credit line lacks them.
    for member in show.team:
        role_key = normalize_key(member["role"])
        if show.director is None and DIRECTOR_ROLE_RE.search(role_key):
            show.director = member["name"]
        if show.author is None and AUTHOR_ROLE_RE.match(role_key):
            show.author = member["name"]
    return show
