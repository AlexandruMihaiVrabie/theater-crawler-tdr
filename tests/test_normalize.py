from datetime import date, datetime

import pytest

from theater.crawler.normalize import (
    build_title_index,
    clean_text,
    match_title,
    normalize_title,
    normalize_url,
    parse_age,
    parse_duration_minutes,
    parse_event_title,
    parse_iso_local,
    parse_ro_date,
    poster_candidates,
    strip_size_suffix,
    url_hash,
)


def test_clean_text_strips_html_and_keeps_diacritics() -> None:
    raw = "<p><strong>IONA</strong>&nbsp;de  Marin&#160;Sorescu<br/>ă â î ș ț Ă Â Î Ș Ț</p>"
    assert clean_text(raw) == "IONA de Marin Sorescu\nă â î ș ț Ă Â Î Ș Ț"


def test_clean_text_empty_is_none() -> None:
    assert clean_text(None) is None
    assert clean_text("   <p> </p> ") is None


@pytest.mark.parametrize(
    ("raw", "time", "title", "venue"),
    [
        ("19:00 IONA (sala „Iosif Naghiu”)", "19:00", "IONA", "Sala „Iosif Naghiu”"),
        ("19:00 A MURIT BUBI! (Sala Dalles)", "19:00", "A MURIT BUBI!", "Sala Dalles"),
        ("IONA", None, "IONA", None),
        ("18.30 MATCA", "18:30", "MATCA", None),
    ],
)
def test_parse_event_title(raw: str, time: str | None, title: str, venue: str | None) -> None:
    parts = parse_event_title(raw)
    assert (parts.time, parts.title, parts.venue) == (time, title, venue)


def test_normalize_title_ignores_case_diacritics_punctuation_time_and_venue() -> None:
    assert normalize_title("19:00 OBERDÖBLING. O IARNĂ LA VIENA (sala „Ion Băieșu”)") == (
        "oberdobling o iarna la viena"
    )
    assert normalize_title("Oberdöbling. O iarnă la Viena") == "oberdobling o iarna la viena"
    assert normalize_title("STOP THE TEMPO!") == normalize_title("19:00 STOP THE TEMPO")
    # s-comma (ș) and s-cedilla (ş) are both used on Romanian sites
    assert normalize_title("ȘEVALETUL") == normalize_title("ŞEVALETUL") == "sevaletul"


@pytest.mark.parametrize(
    ("text", "minutes"),
    [
        ("1h 10 (fără pauză)", 70),
        ("1h 30 (fără pauză)", 90),
        ("1h 45", 105),
        ("1h45", 105),
        ("2h", 120),
        ("90 min", 90),
        ("2 ore", 120),
        ("Spectacol fără pauză", None),
        ("19", None),
        (None, None),
    ],
)
def test_parse_duration_minutes(text: str | None, minutes: int | None) -> None:
    assert parse_duration_minutes(text) == minutes


def test_parse_ro_date_full_dates_only() -> None:
    assert parse_ro_date("18 februarie 2018") == date(2018, 2, 18)
    assert parse_ro_date("27 martie 2023") == date(2023, 3, 27)
    assert parse_ro_date("octombrie 2019") is None  # month only: never invent a day
    assert parse_ro_date("31 februarie 2020") is None
    assert parse_ro_date(None) is None


def test_parse_iso_local_keeps_wall_clock_time() -> None:
    # The site sends +03:00 in December; the published local time is 19:00.
    assert parse_iso_local("2026-12-03T19:00:00+03:00") == datetime(2026, 12, 3, 19, 0)
    assert parse_iso_local("not a date") is None


def test_parse_age() -> None:
    assert parse_age("+ 14 ani") == "+ 14 ani"
    assert parse_age("16+") == "16+"
    assert parse_age("Recomandat pentru vârsta de 12 ani") == "12 ani"
    assert parse_age("1h 10 (fără pauză)") is None


def test_url_normalization_and_hash() -> None:
    a = "HTTPS://TeatrulDramaturgilor.ro/iona?utm_source=x#top"
    b = "https://teatruldramaturgilor.ro/iona/"
    assert normalize_url(a) == b
    assert url_hash(a) == url_hash(b)
    assert len(url_hash(b)) == 64


def test_poster_web_sized_preferred_then_original() -> None:
    src = "https://x.ro/wp-content/uploads/Afis-IONA-723x1024.jpg"
    srcset = (
        "https://x.ro/wp-content/uploads/Afis-IONA-723x1024.jpg 723w, "
        "https://x.ro/wp-content/uploads/Afis-IONA-212x300.jpg 212w, "
        "https://x.ro/wp-content/uploads/Afis-IONA-1446x2048.jpg 1446w"
    )
    assert strip_size_suffix(src) == "https://x.ro/wp-content/uploads/Afis-IONA.jpg"
    assert poster_candidates(src, srcset) == [
        "https://x.ro/wp-content/uploads/Afis-IONA-723x1024.jpg",  # web-sized first
        "https://x.ro/wp-content/uploads/Afis-IONA.jpg",  # then the original
        "https://x.ro/wp-content/uploads/Afis-IONA-1446x2048.jpg",
        "https://x.ro/wp-content/uploads/Afis-IONA-212x300.jpg",
    ]
    assert poster_candidates(None) == []


def test_match_title_exact_prefix_and_none() -> None:
    index = build_title_index(
        [
            ("/stop-the-tempo/", ["STOP THE TEMPO!"]),
            ("/povestea/", ["POVESTEA PERSONAJELOR MELE PIERDUTE"]),
            ("/trilogia-flori/", ["TRILOGIA MINELOR. FLORI"]),
            ("/trilogia-apa/", ["TRILOGIA MINELOR. APĂ"]),
        ]
    )
    assert match_title("19:00 STOP THE TEMPO (sala „Iosif Naghiu”)", index).method == "exact"
    prefix = match_title("POVESTEA PERSONAJELOR MELE", index)
    assert (prefix.show_key, prefix.method) == ("/povestea/", "prefix")
    # Ambiguous prefix (two trilogy parts) must not be guessed.
    assert match_title("TRILOGIA MINELOR", index).show_key is None
    assert match_title("UN SPECTACOL NECUNOSCUT", index).method == "none"
