"""Parser tests on real pages saved in tests/fixtures (see tests/fixtures/README.md).

Cases the live site does not have (no poster, no cast, bad markup) are *derived*: a copy of a
real fixture is edited in memory inside the test, and the test name says so.
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from theater.crawler.parsers import (
    ParseError,
    ShowData,
    parse_month,
    parse_repertoire,
    parse_show,
)

FIXTURES = Path(__file__).parent / "fixtures"
BASE = "https://teatruldramaturgilor.ro"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def show(slug: str) -> ShowData:
    return parse_show(fixture(f"show_{slug}.html"), f"{BASE}/{slug}/")


# ---- repertoire -------------------------------------------------------------


def test_repertoire_finds_current_and_archive_shows_only() -> None:
    entries = parse_repertoire(fixture("repertoriu.html"))
    urls = {e.url for e in entries}
    assert len(entries) == 74
    assert sum(e.is_current for e in entries) == 31
    assert f"{BASE}/iona/" in urls
    # menu / editorial pages are not shows
    for noise in ("/bilete/", "/contact/", "/revista-drama/", "/evenimente/", "/repertoriu/"):
        assert BASE + noise not in urls


def test_repertoire_flags_and_titles() -> None:
    by_url = {e.url: e for e in parse_repertoire(fixture("repertoriu.html"))}
    assert by_url[f"{BASE}/iona/"].is_current is True
    assert by_url[f"{BASE}/autorul-e-in-sala/"].is_current is False
    assert by_url[f"{BASE}/oberdobling-o-iarna-la-viena/"].title == "OBERDÖBLING. O IARNĂ LA VIENA"


def test_repertoire_without_grids_raises() -> None:
    with pytest.raises(ParseError):
        parse_repertoire("<html><body><h2>REPERTORIU CURENT</h2></body></html>")


# ---- calendar month ---------------------------------------------------------


def test_month_parses_all_december_events() -> None:
    month = parse_month(fixture("evenimente_2026-12.html"))
    assert month.warnings == []
    assert len(month.events) == 12
    assert len({e.url for e in month.events}) == 12  # sidebar widget events are not duplicated


def test_month_event_fields() -> None:
    events = {e.url: e for e in parse_month(fixture("evenimente_2026-12.html")).events}
    iona = events[f"{BASE}/eveniment/iona-3decembrie/"]
    assert iona.show_title == "IONA"
    assert iona.venue == "Sala „Iosif Naghiu”"
    assert iona.start_at == datetime(2026, 12, 3, 19, 0)
    assert iona.end_at == datetime(2026, 12, 3, 20, 15)
    assert iona.status == "scheduled"
    assert iona.performance_type == "TeatruTDR"
    assert iona.poster_url == f"{BASE}/wp-content/uploads/Afis-IONA-WEB-2024.jpg"


def test_same_show_two_event_slugs_two_venues() -> None:
    events = parse_month(fixture("evenimente_2026-12.html")).events
    bubi = sorted((e for e in events if e.show_title == "A MURIT BUBI!"), key=lambda e: e.start_at)
    assert [e.url.rsplit("/", 2)[-2] for e in bubi] == [
        "a-murit-bubi-sala-dalles",
        "1900-a-murit-bubi-sala-ion-baiesu",
    ]
    assert [e.venue for e in bubi] == ["Sala Dalles", "Sala „Ion Băieșu”"]
    assert [e.performance_type for e in bubi] == ["Eveniment", "TeatruTDR"]


def test_month_view_missing_raises() -> None:
    with pytest.raises(ParseError):
        parse_month("<html><body>nothing</body></html>")


def test_derived_month_event_missing_from_json_ld_is_reported() -> None:
    """Derived: the JSON-LD blocks are removed from the real December page."""
    soup = BeautifulSoup(fixture("evenimente_2026-12.html"), "lxml")
    for script in soup.find_all("script", type="application/ld+json"):
        script.decompose()
    month = parse_month(str(soup))
    assert month.events == []
    assert len(month.warnings) == 12


# ---- show pages -------------------------------------------------------------


def test_show_iona() -> None:
    s = show("iona")
    assert s.title == "IONA"
    assert (s.author, s.director) == ("Marin Sorescu", "Victor Ioan Frunză")
    assert (s.duration_text, s.duration_minutes) == ("1h 10 (fără pauză)", 70)
    assert s.age_recommendation is None
    assert (s.premiere_text, s.premiere_date) == ("octombrie 2019", None)  # month only
    assert s.cast == [
        {"name": "LARI GIORGESCU", "character": "Iona"},
        {"name": "ADRIAN NOUR", "character": "Pescarul I"},
        {"name": "LUCIAN MAXIM", "character": "Pescarul II"},
    ]
    assert {"role": "Muzică originală", "name": "Lucian Maxim"} in s.team
    assert [t["role"] for t in s.team] == [
        "Dramaturg",
        "Coordonare scenică",
        "Decor",
        "Muzică originală",
        "Costume",
    ]
    assert s.poster_candidates[:3] == [
        f"{BASE}/wp-content/uploads/Afis-IONA-WEB-2024-768x1088.jpg",  # web-sized first
        f"{BASE}/wp-content/uploads/Afis-IONA-WEB-2024-723x1024.jpg",
        f"{BASE}/wp-content/uploads/Afis-IONA-WEB-2024.jpg",  # original as fallback
    ]
    assert s.archive_marker is False


def test_show_description_excludes_reviews_tickets_and_gallery() -> None:
    s = show("iona")
    assert s.description is not None
    assert s.description.startswith("IONA este un spectacol")
    assert "DAN BOICEA" not in s.description  # review quote
    assert "bilet" not in s.description.lower()  # ticket widget
    assert "Galeria" not in s.description
    assert "<" not in s.description  # no HTML left


def test_show_names_only_cast_with_alternates() -> None:
    s = show("a-murit-bubi")
    assert (s.author, s.director) == ("Tudor Mușatescu", "Daniel Hara")
    assert s.cast[2] == {"name": "Denis Hanganu / Ionuț Ciocia"}
    assert {"name": "Gabriel Fătu"} in s.cast
    assert all("character" not in c for c in s.cast)
    assert not any(c["name"] == "și" for c in s.cast)
    assert s.team[0] == {"role": "Versiune scenică", "name": "Daniel Hara"}
    assert not any("Coproducție" in t["role"] for t in s.team)  # organisations, not people
    assert s.premiere_date is None and s.age_recommendation is None
    assert any(c.endswith("/Afis-A-MURIT-BUBI.png") for c in s.poster_candidates)


def test_show_character_colon_name_cast_and_age() -> None:
    s = show("oberdobling-o-iarna-la-viena")
    assert s.title == "Oberdöbling. O iarnă la Viena"  # diacritics preserved
    assert s.age_recommendation == "+ 14 ani"
    assert s.cast[0] == {"name": "Cătălin Bucur", "character": "Mihai Eminescu"}
    assert {"name": "Corina Moise", "character": "Maria – Clotilde"} in s.cast
    assert {
        "name": "Corina Moise / Lorena Luchian / Ramona Niculae",
        "character": "Veronica Micle",
    } in s.cast
    assert s.team[0] == {"role": "regie și lighting design", "name": "Andrei Măjeri"}
    assert {t["role"] for t in s.team} == {
        "regie și lighting design",
        "scenografie",
        "coregrafie",
        "sound design",
        "consultant psihanalitic",
    }
    # Description is published only as creators' notes in a <blockquote> without review links.
    assert s.description is not None
    assert s.description.startswith("Oberdöbling. O iarnă la Viena propune")


def test_show_labels_without_colons_and_full_premiere_date() -> None:
    s = show("stop-the-tempo")
    assert s.title == "STOP THE TEMPO!"
    assert (s.author, s.director) == ("Gianina Cărbunariu", "Mara Oprea")
    assert s.age_recommendation == "+ 15 ani"
    assert s.premiere_date == date(2023, 3, 27)
    assert s.cast == [
        {"name": "MIHAELA VELICU"},
        {"name": "SILVANA MIHAI"},
        {"name": "VLAD IONUȚ POPESCU"},
    ]
    assert {"role": "muzică & sound design", "name": "ADRIAN PICIOREA"} in s.team
    assert s.description is not None and "RALUCA CÎRCIUMARU" not in s.description


def test_archive_show_with_missing_fields() -> None:
    s = show("autorul-e-in-sala")
    assert s.archive_marker is True
    assert (s.author, s.director) == ("Ion Băieșu", "Dan Tudor")
    assert s.cast[0] == {"name": "Dan Tudor", "character": "Pompiliu"}
    assert {"name": "Luana Lute", "character": "Florica (Nina)"} in s.cast
    assert s.premiere_date == date(2018, 2, 18)
    assert s.duration_minutes == 105
    assert s.age_recommendation is None
    assert s.genre is None and s.language is None  # never published, never invented
    # The author biography after the ticket heading is not part of the description.
    assert s.description is not None and "AMFITEATRU" not in s.description


def test_show_role_and_name_on_one_line_without_colon() -> None:
    s = show("teama-de-a-inota-pe-intuneric")
    assert (s.author, s.director) == ("Gabriela Harabagiu", "Tudor Licu")
    assert s.team[0] == {"role": "regie", "name": "TUDOR LICU"}  # "regie TUDOR LICU"
    assert {"role": "imagine live action", "name": "DAN LUCA"} in s.team
    assert s.cast[0] == {"name": "ALEXANDRA BOB", "character": "Otilia"}
    assert {"name": "REBECA PAVEL"} in s.cast  # "distribuție live action" is a cast label


def test_show_performer_who_is_also_the_author() -> None:
    s = show("brancusi-dragostea-mea")
    assert s.cast == [{"name": "CLAUDIA MOTEA"}]  # "Cu și de:"
    assert s.author == "CLAUDIA MOTEA"
    assert s.director == "Beatrice Rancea"
    assert s.premiere_date == date(2022, 3, 3)


def test_show_characters_named_like_team_roles_stay_in_cast() -> None:
    s = show("calatoarea-si-shakespeare")
    assert {"name": "Gabriel Costan", "character": "Asistent regie"} in s.cast
    assert {"name": "Alexandru Făiniși", "character": "Actor 1"} in s.cast
    assert {"name": "Mihai Bolea", "character": "Polițist 2 / Spectator"} in s.cast
    assert s.team == [
        {"role": "Ilustrația muzicală", "name": "Ruxandra Bălașu"},
        {"role": "Scenografia", "name": "Daniel Divrician"},
    ]
    assert s.archive_marker is True


def test_show_description_from_introduced_blockquote_not_reviews() -> None:
    s = show("junglateve")
    assert s.description is not None
    assert s.description.startswith("De ce „Junglă” ?")  # the director's note after "NAME:"
    assert "MARINA CONSTANTINESCU" not in s.description  # review quotes are left out
    assert "PARTICIPĂRI" not in s.description and "Festivalul" not in s.description
    assert s.author is None  # not published, never invented
    assert s.director == "Gigi Căciuleanu"  # "Un spectacol de" in the credit line


def test_derived_show_without_poster_has_no_candidates() -> None:
    """Derived: the poster <img> is removed from the real IONA page."""
    soup = BeautifulSoup(fixture("show_iona.html"), "lxml")
    for img in soup.select("img[src*='Afis-IONA']"):
        img.decompose()
    s = parse_show(str(soup), f"{BASE}/iona/")
    assert s.poster_candidates == []
    assert s.title == "IONA"  # everything else still parsed


def test_derived_show_without_cast_or_details() -> None:
    """Derived: the whole DETALII column is removed from the real STOP THE TEMPO! page."""
    soup = BeautifulSoup(fixture("show_stop-the-tempo.html"), "lxml")
    heading = next(h for h in soup.find_all("h2") if h.get_text(strip=True) == "DETALII")
    top_column = heading.find_parents(class_="wpb_column")[-1]  # outermost, not the inner one
    top_column.decompose()
    s = parse_show(str(soup), f"{BASE}/stop-the-tempo/")
    assert s.cast == [] and s.team == [] and s.poster_candidates == []
    assert s.duration_text is None and s.duration_minutes is None
    assert s.age_recommendation is None and s.premiere_date is None
    # Author and director still come from the header credit line.
    assert (s.author, s.director) == ("Gianina Cărbunariu", "Mara Oprea")


def test_show_page_without_content_raises() -> None:
    with pytest.raises(ParseError):
        parse_show("<html><body><p>Not a show</p></body></html>", f"{BASE}/x/")
