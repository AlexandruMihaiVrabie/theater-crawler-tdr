# Verification report

All checks of `VERIFICATION_PLAN.md`, run on **2026-12-05** on macOS (Apple Silicon), Python 3.12.13,
MySQL 8.4.4. Outputs below are copied from the real runs (shortened where marked `…`). The crawler's
contact email is replaced by `<contact email>`.

## Summary

| # | Check | Result |
|---|---|---|
| 1 | `ruff format --check`, `ruff check` | ✅ pass |
| 2 | `pytest --cov=src/theater` | ✅ 128 passed, 91% coverage |
| 3 | Fetcher behaviour (mocked HTTP) | ✅ pass |
| 4 | Parsers on saved pages | ✅ pass |
| 5 | Edge cases | ✅ pass |
| 6 | Event-to-show matching | ✅ pass |
| 7 | Idempotency on the real site | ✅ pass: 74 / 12 rows after every run |
| 8 | Update of an existing row | ✅ pass |
| 9 | Posters | ✅ pass: 74 / 74 files, 0 hash mismatches |
| 10 | Hand comparison with the live site | ✅ pass: 5 / 5 shows, 12 / 12 performances, 0 mismatches |
| 11 | Data sanity SQL | ✅ pass |
| 12 | Rate and politeness | ✅ pass: min gap 2.08 s, 0 disallowed requests |
| 13 | Frontend routes on a running server | ✅ pass |
| 14 | Search and filters | ✅ pass |
| 15 | Frontend works from MySQL only | ✅ pass (owner test with Wi-Fi off + code check) |
| 16 | Responsive layout | ✅ pass (owner check in the browser) |
| 17 | Fresh clone following only the README | ✅ pass |

No check failed in this final run. Problems found and fixed during development are listed at the end.

---

## 1. Code style

```
$ ruff format --check . && ruff check .
33 files already formatted
All checks passed!
```

## 2. Tests and coverage

```
$ pytest --cov=src/theater
Name                               Stmts   Miss Branch BrPart  Cover
--------------------------------------------------------------------
src/theater/__init__.py                3      0      0      0   100%
src/theater/config.py                 46      0      8      0   100%
src/theater/crawler/__init__.py        0      0      0      0   100%
src/theater/crawler/discovery.py      72      3     10      0    96%
src/theater/crawler/fetcher.py       165      9     44      1    95%
src/theater/crawler/normalize.py     165      9     60     11    91%
src/theater/crawler/parsers.py       497     51    248     41    87%
src/theater/crawler/posters.py        76      0     24      0   100%
src/theater/crawler/run.py           165     25     26      5    83%
src/theater/db.py                     19      3      0      0    84%
src/theater/repository.py             42      0      2      0   100%
src/theater/setup_db.py               31      5      6      1    78%
src/theater/web/__init__.py            0      0      0      0   100%
src/theater/web/app.py                53      0      6      0   100%
src/theater/web/queries.py            76      0     14      1    99%
src/theater/web/routes.py             32      0      4      0   100%
--------------------------------------------------------------------
TOTAL                               1442    105    452     60    91%
128 passed
```

Coverage counts lines and branches. Core logic: fetcher 95%, parsers 87%, normalize 91%,
repository 100% (target: about 70%). The tests marked `db` ran against `theater_crawler_test`.

## 3. Fetcher (mocked HTTP, `tests/test_fetcher.py`)

```
test_robots_disallow_is_respected_without_requesting PASSED
test_robots_allow_exception_and_cache PASSED
test_real_robots_fixture_rules PASSED
test_robots_404_allows_everything PASSED
test_robots_5xx_disallows_everything PASSED
test_robots_crawl_delay_raises_our_delay PASSED
test_404_raises_page_not_found_without_retry PASSED
test_429_honours_retry_after_then_succeeds PASSED
test_retry_after_too_long_stops_the_crawl PASSED
test_500_retries_with_exponential_backoff_then_gives_up PASSED
test_500_then_success PASSED
test_timeout_retries_then_raises_fetch_error PASSED
test_timeout_then_success PASSED
test_parse_retry_after_seconds_and_date PASSED
…
```

The file has 24 tests, all passed (also 401/403, login redirect and bot-challenge detection, and
the 5-failures-in-a-row stop).

## 4. Parsers on saved pages (`tests/test_parsers.py`)

Fixtures: the real repertoire page, the December calendar and 9 show pages, trimmed (scripts,
styles and attributes the parsers do not read were removed; see `tests/fixtures/README.md`).

```
test_repertoire_finds_current_and_archive_shows_only PASSED      74 shows, 31 current
test_month_parses_all_december_events PASSED                    12 events
test_month_event_fields PASSED                                   time, venue, status, type, poster
test_show_iona PASSED                                            title, author, director, duration 70 min,
                                                                 cast + characters, team roles, poster
test_show_names_only_cast_with_alternates PASSED
test_show_character_colon_name_cast_and_age PASSED
test_show_labels_without_colons_and_full_premiere_date PASSED
test_archive_show_with_missing_fields PASSED                     genre/language None, age None
test_show_role_and_name_on_one_line_without_colon PASSED
test_show_performer_who_is_also_the_author PASSED
test_show_characters_named_like_team_roles_stay_in_cast PASSED
test_show_description_excludes_reviews_tickets_and_gallery PASSED
test_show_description_from_introduced_blockquote_not_reviews PASSED
…                                                                21 tests, all passed
```

Missing fields are `None` (stored as `NULL`): e.g. a month-only premiere ("octombrie 2019") gives
`premiere_date = None` and keeps the text.

## 5. Edge cases

| Case | Test | Result |
|---|---|---|
| Show without poster | `test_derived_show_without_poster_has_no_candidates` (poster removed from a real page) | ✅ |
| Show without cast / details | `test_derived_show_without_cast_or_details` | ✅ |
| One show, several venues and event URLs | `test_same_show_two_event_slugs_two_venues` | ✅ |
| Event with unknown show | `test_link_events_several_slugs_same_show_and_unmatched`, `test_derived_month_event_missing_from_json_ld_is_reported` | ✅ reported |
| HTML inside text, diacritics ă â î ș ț | `test_clean_text_strips_html_and_keeps_diacritics`, `test_upsert_show_stores_json_with_diacritics` | ✅ |
| Malformed pages | `test_show_page_without_content_raises`, `test_month_view_missing_raises`, `test_repertoire_without_grids_raises` | ✅ |
| Wrong JSON-LD time-zone offset | `test_parse_iso_local_keeps_wall_clock_time` | ✅ |

## 6. Event-to-show matching

`test_match_title_exact_prefix_and_none` (exact, unique prefix `STOP THE TEMPO` → `STOP THE TEMPO!`,
ambiguous → none) and `test_link_events_several_slugs_same_show_and_unmatched` (two event slugs →
one show; an unmatched event is returned in `unmatched` and logged). On the real site 12 / 12
events were linked (check 7).

## 7. Idempotency on the real site

Four full crawls of the live site into `theater_crawler` (summary printed by `run.py`):

```
== real run 1
  shows:         74/74 saved
  posters:       74 downloaded, 0 unchanged, 0 missing
  performances:  12 saved from 12 events, 0 removed (no longer listed)
  errors:        0   warnings: 0
  requests:      157 in 471.6 s
  database rows: {'shows': 74, 'performances': 12}
== real run 2
  shows:         74/74 saved
  posters:       0 downloaded, 74 unchanged, 0 missing
  performances:  12 saved from 12 events, 0 removed (no longer listed)
  errors:        0   warnings: 0
  requests:      80 in 223.6 s
  database rows: {'shows': 74, 'performances': 12}
== real run 3
  …  requests: 80 in 222.4 s   database rows: {'shows': 74, 'performances': 12}
== real run 4 (after switching to web-sized posters)
  posters:       61 downloaded, 13 unchanged, 0 missing, 61 unused files removed
  …  requests: 141 in 360.4 s  database rows: {'shows': 74, 'performances': 12}
```

`COUNT(*)` was identical after every run. Also covered by `test_second_run_changes_no_counts_and_skips_unchanged_posters`.

## 8. Update of an existing row

Upsert of the same show twice with a changed director (test database):

```
run 1: {'id': 1190, 'director': 'Victor Ioan Frunză', 'updated_at': datetime(2026, 12, 5, 21, 43, 12)}
run 2: {'id': 1190, 'director': 'Regizor Nou',        'updated_at': datetime(2026, 12, 5, 21, 43, 14)}
rows: 1 | same id: True | updated_at changed: True
```

Also covered by `test_changed_page_updates_the_row` (a changed copy of a saved page, full crawl) and
`test_upsert_show_inserts_then_updates_same_row`.

## 9. Posters

```
shows with poster: 74/74 | storage='file': 74 | files missing: [] | hash mismatches: []
shows without poster: 0 (all poster fields NULL: True)
files on disk: 74, total 21.0 MB
```

61 posters are WordPress's web-sized variant; 13 pages publish only the full-size file. The four
archive shows without a portrait poster on their page use the repertoire card image. For shows
without any poster all poster fields stay `NULL` (`test_full_crawl_saves_shows_posters_and_performances`,
`test_show_without_poster_cast_or_performances`).

## 10. Hand comparison with the live site

5 show pages and the December calendar fetched live (7 requests with the project's fetcher,
robots.txt included) and compared with MySQL line by line. Shortened:

```
LIVE siciliana       credit ">>> de Aurel Baranga, regia Toma Enache" | 2h (fără pauză) | Premieră: 1 iunie 2024
                     cu: Tatăl, Tache Valsamache: ADRIAN PĂDURARU / TOMI CRISTIN ⏎ Mama, Jeni Valsamache: CORINA DĂNILĂ …
DB                   author='Aurel Baranga' director='Toma Enache' duration='2h (fără pauză)' premiere=2024-06-01
                     cast: ('Tatăl, Tache Valsamache', 'ADRIAN PĂDURARU / TOMI CRISTIN'), ('Mama, Jeni Valsamache', 'CORINA DĂNILĂ') …
LIVE plicul          ">>> după Liviu Rebreanu, regia Dan Tudor" | Premieră: mai 2023 | adaptare scenică și regie: DAN TUDOR …
DB                   author='Liviu Rebreanu' director='Dan Tudor' premiere=None (month only: not invented)
LIVE trauma-kink     "text: Mihaela Drăgan | regie: Gabriel Sandu" | + 18 ani | Cu: ARHANGHELA ⏎ MIHAELA DRĂGAN … | Premieră oficială: 17 noiembrie 2022
DB                   author='Mihaela Drăgan' director='Gabriel Sandu' age='+ 18 ani' premiere=2022-11-17, 5 cast names, 6 team roles
LIVE nunta-in-cer    "de Mircea Eliade, regie Zsuzsánna Kovács" | dramatizare de ANDREI CRĂCIUN ⏎ ZSUZSÁNNA KOVÁCS | Mavrodin: LARI GIORGESCU …
DB                   author='Mircea Eliade' director='Zsuzsánna Kovács' premiere=2022-12-15, cast Mavrodin, Hasnaș
LIVE drumul-damascului  "de Doina Jela, regia Mihai Măniuțiu" | 1h 15 | + 14 ani | D.J.: MAIA MORGENSTERN … | Premieră oficială: 2 iunie 2022
DB                   author='Doina Jela' director='Mihai Măniuțiu' age='+ 14 ani' premiere=2022-06-02

LIVE 2026-12-02T19:00 → 21:00 | 19:00 NUNTĂ ÎN CER (sala „Iosif Naghiu”)
DB   2026-12-02T19:00 → 21:00 | NUNTĂ ÎN CER @ Sala „Iosif Naghiu”
LIVE 2026-12-09T19:00 → 20:00 | 19:00 STOP THE TEMPO (sala „Iosif Naghiu”)
DB   2026-12-09T19:00 → 20:00 | STOP THE TEMPO! @ Sala „Iosif Naghiu”
LIVE 2026-12-09T19:00 → 20:30 | 19:00 A MURIT BUBI! (Sala Dalles)
DB   2026-12-09T19:00 → 20:30 | A MURIT BUBI! @ Sala Dalles
…    (all 12 December events: identical start, end, show and venue)
```

Result: **0 mismatches** in 5 shows (title, author, director, duration, age, premiere, cast, team,
description start) and 12 performances. Earlier, during development, 4 other shows (Marele cutremur,
Interesul general, Mazurka, Matca) were compared the same way, also without differences.

## 11. Data sanity (`theater_crawler`)

```
  shows                                         74
  current / archive                             31 / 43
  performances                                  12
  NULL or empty titles                          0
  NULL source_url                               0
  performances without a valid show             0
  end_at before start_at                        0
  duplicate source_url_hash                     0
  duplicate (show, start, venue)                0
  performances with empty venue                 0
  genre / language filled (never published)     0 / 0
  field fill rates: author 61, director 70, description 73, duration 74, age 19,
                    premiere_date 50, cast_json 73, team_json 70   (of 74)
```

The empty fields were checked by hand during development: those pages do not publish the value.

## 12. Rate and politeness

From the timestamps of every HTTP request in the four real crawl logs:

```
User-Agent format: TheaterCrawler/0.1 (university project; respects robots.txt; contact: <contact email>)
run 1: 157 requests | first: https://teatruldramaturgilor.ro/robots.txt | min gap 2.08 s | median gap 2.59 s | statuses {'200': 154, '404': 3} | /wp-admin/ requests: 0
run 2:  80 requests | first: https://teatruldramaturgilor.ro/robots.txt | min gap 2.41 s | median gap 2.82 s | statuses {'200': 77, '404': 3}  | /wp-admin/ requests: 0
run 3:  80 requests | first: https://teatruldramaturgilor.ro/robots.txt | min gap 2.39 s | median gap 2.80 s | statuses {'200': 77, '404': 3}  | /wp-admin/ requests: 0
run 4: 141 requests | first: https://teatruldramaturgilor.ro/robots.txt | min gap 2.09 s | median gap 2.56 s | statuses {'200': 138, '404': 3} | /wp-admin/ requests: 0
total requests over the 4 real runs: 458
```

The 404s are the three calendar months not yet published (2027-01 to 2027-03). `/wp-admin/` is
the only path disallowed by robots.txt.

## 13. Frontend routes (real server: `flask --app theater.web.app run --port 5055`)

```
/                            200 4363B 0.013959s
/shows                       200 30044B 0.017704s
/shows/30                    200 3623B 0.017176s      (IONA)
/schedule                    200 4895B 0.019646s
/shows/999999                404 1129B 0.012047s
/schedule?month=bad          400 167B 0.008708s
/static/css/style.css        200 6693B 0.003579s
IONA page contains DB values: 4 matching lines   (Marin Sorescu, Victor Ioan Frunză, LARI GIORGESCU)
```

Plus 14 route tests with Flask's test client (`tests/test_web.py`).

## 14. Search and filters (same server)

```
/shows?q=iarna   -> Oberdöbling. O iarnă la Viena;        (no diacritics typed)
/shows?q=bubi    -> A MURIT BUBI!;
/shows?q=hamlet  -> No show title matches “hamlet”.
/schedule                         -> 9 performances from today
/schedule?month=2026-12           -> 12 performances in December 2026
month=2026-12&venue=Sala Dalles   -> 1 performance in December 2026 at Sala Dalles
month=2026-12&venue=Sala „Ion Băieșu” -> 7 performances in December 2026 at Sala „Ion Băieșu”
/schedule?month=2027-01           -> No performances match these filters.
```

The counts agree with the database (12 December performances; 9 on or after 5 December; 7 at
Sala „Ion Băieșu”; 1 at Sala Dalles).

## 15. Frontend reads only from MySQL

- **Owner test:** the app was started, Wi-Fi turned off, and `/`, `/shows`, a show page and
  `/schedule` reloaded: all pages and posters were served ("offline OK").
- **Code check:** the web package imports only Flask, PyMySQL and project modules; no HTTP
  library and no crawler module; templates and CSS load no external asset (the only external URL
  is a link to the source site in the footer and on each show page).

```
== network libraries or crawler modules referenced by the web package:
none
== external URLs in templates/CSS (should only be links, no assets):
src/theater/web/templates/base.html:30:href="https://teatruldramaturgilor.ro/"
```

## 16. Responsive layout

Checked by the owner in a browser at desktop width and at phone width (responsive mode, about
375 px) at the end of Stage 4: no horizontal scroll, readable text, posters scale ("everything
looks fine").

## 17. Fresh clone, following only the README

In a new folder outside the project: `git clone` of the repository (commit `9eafa58`) plus this
stage's files, a new virtual environment, `pip install -r requirements.txt`, `.env` from
`.env.example`, `python -m theater.setup_db`, the checks, a full crawl and the app. The app's MySQL
user can only use the two project databases, so `DB_NAME` pointed to `theater_crawler_test`
(emptied first) to leave the real data untouched.

```
theater_crawler_test: tables = performances, shows
33 files already formatted
All checks passed!
128 passed in 6.60s

$ python -m theater.crawler.run
Crawl summary
  shows:         74/74 saved
  posters:       74 downloaded, 0 unchanged, 0 missing, 0 unused files removed
  months:        2026-12, 2027-01, 2027-02, 2027-03 (empty: 2027-01, 2027-02, 2027-03)
  performances:  12 saved from 12 events, 0 removed (no longer listed)
  unmatched:     0
  errors:        0   warnings: 0
  requests:      154 in 390.3 s
  database rows: {'shows': 74, 'performances': 12}
exit=0

$ flask --app theater.web.app run --port 5056
/            200 4385B
/shows       200 30201B
/schedule    200 4920B
```

An earlier attempt of this crawl ran while Wi-Fi was off for check 15. It showed the error
handling working on the real site: one show page failed with a DNS error, was retried 4 times,
reported and skipped, and the crawl continued (73 / 74 shows, exit code 1). The run above was
repeated with the network on.

## Could not be verified

- **Future changes of the site's HTML:** the parsers fit the 74 pages as of 2026-12-05.
- **Months after December 2026:** not published at crawl time (HTTP 404), so only 12 performances
  exist; the month logic for other months is covered by tests only.
- **Cancelled or moved performances on the real site:** none occurred during the project; the
  deletion rule is tested with a modified copy of the December page.
- **Other operating systems:** setup was run only on macOS; the Windows command in the README is
  standard but untested.

## Problems found and fixed during development

- Parser rules added for real page formats found by parsing all 74 pages offline (colon-less
  labels, role-and-name on one line, characters named like team roles, descriptions inside
  blockquotes, review quotes mistaken for descriptions, numeric and month-only premiere dates).
- Original posters were 150 MB (print files up to 34 MB): switched to web-sized variants (21 MB).
- Poster skip rule kept the old poster when a better one was available: fixed and covered by
  `test_poster_is_replaced_when_a_better_candidate_exists`.
- Performance deletion could remove valid rows after a partial crawl: now only after a calendar
  crawl without errors and with every event matched.
- macOS iCloud hid files in `.venv`, breaking imports on Python 3.12: venv moved to `.venv.nosync`.
