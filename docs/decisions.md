# Decisions log

Short record of design decisions and the reason for each (useful for the oral exam).

| # | Decision | Why |
|---|---|---|
| 1 | MySQL 8 installed locally, no Docker | Simplest setup for a single-machine university project; course script targets MySQL 8. |
| 2 | PyMySQL with plain SQL, no ORM | Two tables only; `INSERT ... ON DUPLICATE KEY UPDATE` gives idempotent upserts directly and keeps the SQL visible. |
| 3 | Server-rendered Flask + Jinja, plain CSS | Data is read-only and page-based; no need for a JS framework. |
| 4 | HTTPX + BeautifulSoup (lxml) | Site is server-rendered WordPress, so no browser automation is needed. |
| 5 | `start_at`, `end_at`, `last_seen_at` as DATETIME (not TIMESTAMP) | TIMESTAMP converts through the session time zone; DATETIME stores the local Bucharest time exactly as published. |
| 6 | `shows.source_url_hash` (SHA-256, UNIQUE) | A VARCHAR(2048) URL is too long for a unique index in utf8mb4; a fixed 64-char hash is a stable dedup key. |
| 7 | `performances.venue NOT NULL DEFAULT ''` + UNIQUE (show_id, start_at, venue) | MySQL allows several NULLs in a unique index, which would let duplicates in. |
| 8 | `sql/schema.sql` has no CREATE DATABASE / USE; `python -m theater.setup_db` creates both databases | The same schema is applied to the main and the test database. |
| 9 | Package installed in editable mode (`-e .` in requirements.txt), `src/` layout | `import theater` works for the crawler, the app and the tests without PYTHONPATH hacks. |
| 10 | Database names from `.env` validated (letters, digits, underscore) | They are interpolated into `CREATE DATABASE`, which cannot use query parameters. |
| 11 | Schema applied with `mysql -u <user> -p <db> < sql/schema.sql` (setup_db.py kept as an alternative and used by tests) | Owner's choice: plain, visible SQL step. |
| 12 | venv lives in `.venv.nosync`, `.venv` is a symlink | The project is on an iCloud-synced Desktop; iCloud hides files in `.venv`, and Python 3.12+ ignores hidden `.pth` files (breaks the editable install). |
| 13 | One worker, fixed delay measured from the end of the previous request; robots.txt `Crawl-delay` used if larger | Simplest way to guarantee the total request rate; no concurrency to coordinate. |
| 14 | robots.txt: 4xx = no rules, 5xx or unreachable = disallow everything | Common convention (also used by Google); when unsure, do not crawl. |
| 15 | 404/410 raise `PageNotFound` and do not count toward the failure streak; 429/5xx/timeouts retry with exponential backoff (2, 4, 8 s) and honour `Retry-After` | A missing page is a normal answer; overload signals deserve waiting, not hammering. |
| 16 | Stop the whole crawl (`CrawlBlocked`) on 401/403, a redirect to `wp-login.php`, a bot-challenge page, `Retry-After` above 300 s, or 5 consecutive failed pages | The brief forbids bypassing blocks; stopping and reporting is the only acceptable reaction. |
| 17 | Fixtures are verbatim pages, saved once; tests never touch the network | Repeatable tests and no load on the site; derived (edited) fixtures will be labeled as such. |
| 18 | Crawl all 74 shows (current + archive) and store `shows.is_current` (migration `sql/migrations/001_shows_is_current.sql`) | Owner's choice: the archive is part of the theater's repertoire; the flag lets the frontend separate the two. |
| 19 | Calendar window = current month + `CRAWLER_MONTHS_AHEAD` (default 3, max 12); a 404 month counts as empty, not an error | Owner's choice (fixed window): predictable request count; unpublished future months return 404. |
| 20 | Performances come from the month-view JSON-LD; event pages are not fetched | It holds every field we need (title, URL, start/end, image, status); 1 request per month instead of 1 per event. |
| 21 | Wall-clock time from JSON-LD is kept, the `+03:00` offset is dropped | The offset is wrong in winter; the time shown on the site is the real local time. |
| 22 | Month-only premiere (`octombrie 2019`): `premiere_text` kept, `premiere_date` NULL | A DATE needs a day; inventing day 1 would be invented data. |
| 23 | Events are linked to shows by normalized title: exact match first, else a unique word-prefix match; others are reported as unmatched | Event slugs differ from show slugs; a prefix match handles `STOP THE TEMPO` vs `STOP THE TEMPO!` without guessing between several shows. |
| 24 | `un spectacol de`, `direcția de scenă`, `coordonare scenică` set the director when no `regia` is published | These are the site's wording for the person who directed the show. |
| 25 | Review quotes, ticket widgets, galleries and testimonial boxes are excluded from descriptions; a blockquote is used only when it is the page's own text | The brief excludes review quotes; when a page publishes no presentation, the description stays NULL. |
| 26 | Poster fallback: use the repertoire card image when the show page has no portrait poster (owner approved in Stage 3) | 4 archive shows have only the card image; it is still the theater's published poster. |
| 27 | Detail parsing is a line-based state machine with label sets, not one regex per page | The site's editors use many formats (see `site-notes.md`); one set of rules covers all 74 pages and each rule has a test. |
| 28 | Future performances in the crawled window that were not seen in this run are deleted, only when every month was read and every event matched a show; past rows are never deleted | Owner's choice: the database mirrors the site (cancelled or moved performances disappear) without risking valid rows after a partial crawl. |
| 29 | Poster files are named `<sha256>.<ext>`; the type comes from the file's magic bytes; max 10 MB; written to a temp file then renamed | Same image stored once, no name clashes, an HTML error page is never saved as a poster, no half-written files. |
| 30 | A poster is downloaded again only if its source URL changed or the file is missing / does not match `poster_hash` | Re-runs cost ~80 requests instead of ~155. |
| 31 | One transaction per show page; a failed page is reported and skipped; `CrawlBlocked` or a missing repertoire stops the run | The brief: failed pages must not stop the run, but a block must never be worked around. |
| 32 | Upserts use the MySQL 8 row alias (`INSERT ... AS new ON DUPLICATE KEY UPDATE col = new.col`) and `id = LAST_INSERT_ID(id)` | `VALUES()` in that clause is deprecated since 8.0.20; the id trick returns the existing row id without a second query. |
| 33 | `run.py` exit codes: 0 clean, 1 completed with page errors, 2 stopped | Usable from a scheduler or a script without parsing the output. |
| 34 | Posters: prefer the WordPress web-sized variant (longest side 600-1100 px), then the original, then other sizes | Owner's choice: the 74 originals were 157 MB (some are 12-34 MB print files); the frontend needs web-sized images and no new dependency (Pillow) is required. |
| 35 | After a run without errors, poster files that no show references are deleted (only `<sha256>.<ext>` files) | Owner's choice: they are a regenerable, gitignored cache; files added by hand are never touched. |
| 36 | Interface in English (labels, dates formatted without the system locale); show content stays as published in Romanian | Project rule (English everywhere) without translating the theater's data. |
| 37 | `/schedule` defaults to today onwards; the month filter also shows past days of a month | Owner's choice: visitors want what is coming; past months stay reachable. |
| 38 | Title search uses SQL `LIKE` on the `utf8mb4_unicode_ci` column, wildcards escaped | The collation ignores case and diacritics (`iarna` finds "iarnă"), with no extra column or library. |
| 39 | Server-rendered pages, plain CSS, no JavaScript, no CDN or web fonts | Works with the network off (the app reads only from MySQL) and stays fast on phones. |
| 40 | The frontend is branded "Theater Crawler", marked as an unofficial student project, and credits the source on every page | It must not look like, or be mistaken for, the theater's official site. |
| 41 | Fixtures trimmed before the repo goes public (scripts except JSON-LD, styles, meta, forms, `data-*`/`style` attributes removed) | Owner's choice: less copied third-party content (2.8 MB -> 1.1 MB) while tests still run on the real page structure; all tests pass unchanged. |
