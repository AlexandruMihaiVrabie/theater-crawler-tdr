# Theater Crawler — Project Documentation

Web Technologies, project 11: crawler and scraper for the repertoire and schedule of
Teatrul Dramaturgilor Români (https://teatruldramaturgilor.ro).

Contents

1. Introduction
2. Theoretical background and technologies used
3. Use of AI tools
4. Installation and running
5. Conclusions and future development
6. Bibliography

---

## 1. Introduction

Teatrul Dramaturgilor Români (TDR) is a Bucharest theater dedicated to Romanian playwrights. Its
website publishes the repertoire (each show with its authors, creative team, cast, duration,
premiere and poster) and a monthly calendar of performances. The information is meant for human
readers: every show page is laid out by hand, and the calendar is a WordPress plugin.

The goal of the project is to turn that information into structured data and to serve it again
in a simple website:

- a **crawler** visits the site politely, discovers every show and every scheduled performance,
  and extracts their details;
- a **MySQL database** stores the shows and performances, so that running the crawler again
  updates the data instead of duplicating it;
- a **Flask frontend** lets a visitor browse the repertoire, search a show by title, read a show's
  details and see the schedule filtered by month and venue. The frontend reads **only** from the
  database; it never contacts the theater's website.

Scope: shows (current repertoire and archive) and performances. Tickets, prices and seat
availability are deliberately excluded, as are review quotes and photo galleries.

Results on 2026-12-05: 74 shows (31 current, 43 archive), 74 posters and the 12 performances
published at that time, collected with 0 page errors; 128 automated tests with 91% coverage. All
numbers and the commands that produced them are in `VERIFICATION.md`.

## 2. Theoretical background and technologies used

### Architecture

```
fetcher ──► discovery ──► parsers ──► normalize ──► repository ──► MySQL ──► Flask + Jinja
(HTTP,       (which pages   (HTML ->      (dates, titles,   (upserts)          (/, /shows,
 robots.txt)  to visit)      records)      URLs, durations)                     /shows/<id>, /schedule)
                                   └─► posters (download, SHA-256 files)
```

Language and tooling: Python 3.12, pip + venv, `ruff` (formatting and linting), `pytest` and
`pytest-cov` (tests and coverage), `python-dotenv` (configuration from a `.env` file that is never
committed).

### 2.a Crawling

**Crawling** is the automated discovery and download of web pages: starting from known URLs, the
crawler fetches pages and follows links to new ones. A focused crawler, like this one, visits only
the pages it needs.

Discovery in this project uses two entry points found during the site analysis
(`docs/site-notes.md`):

- the repertoire page `/repertoriu/`, which lists all 74 shows in two grids, "REPERTORIU CURENT"
  and "ARHIVA". Selecting only the grid items excludes the menu and editorial links on the same page;
- the calendar `/evenimente/luna/YYYY-MM/`, visited for the current month and the next three
  (configurable). A month that has not been published yet answers HTTP 404, which the crawler
  treats as "no events", not as an error.

**Politeness** means the crawler must not burden the site or ignore its owner's wishes:

- **robots.txt** (the Robots Exclusion Protocol, RFC 9309) is downloaded first and every URL is
  checked against it with the **Protego** library. A missing robots.txt (4xx) allows everything;
  a server error (5xx) disallows everything, because the safe choice when unsure is not to crawl.
- **Rate limiting:** one request at a time and at least 2 s between the end of one request and the
  start of the next (a larger `Crawl-delay` in robots.txt would win). The measured minimum gap over
  458 real requests was 2.08 s.
- **Identification:** the User-Agent names the project and contains a contact email.
- **Retries:** HTTP 429 and 5xx responses and timeouts are retried with exponential backoff
  (2, 4, 8 s); a `Retry-After` header (RFC 9110) is honoured up to 300 s.
- **No circumvention:** 401/403 responses, redirects to a login page, bot-challenge pages, a
  `Retry-After` over 300 s, or 5 failed pages in a row stop the whole crawl. Blocks are reported,
  never worked around.

HTTP is handled by **HTTPX**, a modern Python HTTP client with timeouts and connection reuse. The
fetcher accepts an injected client, clock and sleep function, so all of the above is tested with
mocked responses and no real waiting.

### 2.b Scraping

**Scraping** is extracting specific data from pages that were made for people. Two sources were
used on this site:

- **Structured data:** the calendar embeds every event of the month as **JSON-LD** using the
  schema.org `Event` type (`name`, `url`, `startDate`, `endDate`, `image`, `eventStatus`).
  Reading it is more reliable than reading the visual calendar, and it made separate requests to
  each event page unnecessary (one request per month instead of one per event). One defect had to
  be handled: the time-zone offset is always `+03:00`, even in winter, so the crawler keeps the
  wall-clock time shown on the site.
- **HTML:** show pages have no structured data. Title, credits ("de Marin Sorescu | regia …"),
  description, duration, age recommendation, premiere, cast, creative team and poster are read
  from the page layout.

Linking a performance to its show is not trivial: event URLs differ from show URLs (`/iona/` vs.
`/eveniment/iona-3decembrie/`), and one show can have several event URLs and venues. The crawler
normalizes titles (lower case, no diacritics, no punctuation, no time prefix or venue suffix) and
matches exactly, then by a unique word prefix (`STOP THE TEMPO` vs. `STOP THE TEMPO!`). An event
that matches no show is reported, never silently dropped. On the real data 12 of 12 events matched.

Posters are downloaded as files. The crawler prefers the web-sized image WordPress already
publishes (about 723×1024 px) over the original, because some originals are 12–34 MB print files;
this reduced the poster storage from about 150 MB to 21 MB. The file type is checked from the
file's first bytes (an HTML error page is never stored as an image) and each file is named by its
SHA-256 hash, so identical images are stored once.

Ethical and legal limits were respected: only public pages, robots.txt honoured, low request rate,
an identifiable crawler, data used for an educational project, and no personal data beyond the
artists' names the theater itself publishes.

### 2.c Parsing

**Parsing** turns the HTML text into a tree (the DOM) that a program can navigate. The project uses
**Beautiful Soup** with the **lxml** parser: lxml is fast and tolerant of imperfect HTML, and
Beautiful Soup offers simple navigation and CSS selectors such as
`div.vc_grid-item a.vc_gitem-link`.

The difficult part was the show pages. They are built with a WordPress page builder and each was
formatted by hand, so the same information appears in many forms, for example:

- labels with or without a colon (`Regie:` / `regie`), on their own line or followed by the name;
- cast written as `Character: NAME`, `NAME (Character)`, `Character – NAME`, or names only;
- alternating actors (`A / B`), combined roles (`text și regie`), characters whose names look
  like roles (`Asistent regie` as a character in a play about a theater);
- review quotes, ticket widgets and galleries mixed into the description area.

A fixed regular expression per field could not cover this. The details column is therefore read
line by line by a small **state machine**: a label line switches the current mode (cast, team,
author, premiere, …) and the following lines are interpreted in that mode until the next label.
Every rule was added for a real page and is covered by a test on a saved copy of that page.

**Normalization** produces clean, comparable values: HTML entities and tags removed, Unicode NFC
(Romanian diacritics ă, â, î, ș, ț preserved), Romanian dates (`18 februarie 2018`, `03.03.2023`)
converted to `DATE`, durations (`1h 10 (fără pauză)`) to minutes, and URLs to a canonical form
whose SHA-256 is the deduplication key. When a value is not published (for example a premiere
given only as "octombrie 2019", without a day), the database field stays `NULL`: data is never
invented.

### 2.d Database

The data is stored in **MySQL 8** (InnoDB, `utf8mb4`), accessed with **PyMySQL** and plain SQL,
without an ORM: with only two tables, explicit SQL keeps the behaviour easy to see and explain.

- `shows`: title, author, director, description, duration, age, premiere date, a `is_current`
  flag, cast and team as JSON, poster fields (path, SHA-256, MIME type, source URL), source URL and
  `source_url_hash` (UNIQUE), `last_seen_at`, `created_at`, `updated_at`.
- `performances`: `show_id` (foreign key with `ON DELETE CASCADE`), `start_at`, `end_at`, venue,
  type, status, source URL, `last_seen_at`; UNIQUE (`show_id`, `start_at`, `venue`).

Design points:

- **Idempotent upserts** with `INSERT … ON DUPLICATE KEY UPDATE`: the unique keys decide whether a
  row is new or an update. Running the crawler twice on the real site left the row counts
  unchanged (74 and 12).
- The URL is too long to be a unique key in `utf8mb4`, so a fixed-length SHA-256 of the normalized
  URL is used instead.
- `venue` is `NOT NULL DEFAULT ''`, because MySQL allows several `NULL`s in a unique index, which
  would let duplicates in.
- Times are `DATETIME` (not `TIMESTAMP`), so they are stored exactly as the local time published,
  with no time-zone conversion.
- Performances removed from the site (cancelled or moved) are deleted only when they are in the
  future, inside the crawled months, and only if the whole calendar was read and every event
  matched a show; past performances are never deleted.
- The `utf8mb4_unicode_ci` collation compares text ignoring case and diacritics, which gives the
  frontend's search (`iarna` finds "iarnă") for free.

### 2.e Frontend

The frontend uses **Flask** with **Jinja** templates: pages are rendered on the server, which suits
read-only, page-based data and needs no JavaScript framework.

| Route | Content |
|---|---|
| `/` | number of current, archived and upcoming items; the next performances |
| `/shows` | poster grid (current repertoire, then archive) with title search |
| `/shows/<id>` | details, description, cast, team, upcoming performances, link to the source page; 404 for an unknown id |
| `/schedule` | performances grouped by day; filters by month and venue; from today onward by default |

Other points: an application factory (`create_app`) so the tests can point the app at the test
database and a fixed clock; one database connection per request; parameterized SQL everywhere
(including escaped `LIKE` wildcards in the search); Jinja auto-escaping of all output; plain,
responsive CSS (CSS grid, a phone layout under 640 px, dark mode from the system setting); images
loaded lazily; no CDN or external fonts, so every page works with the network turned off. The site
is labelled as an unofficial student project and credits the theater as the source on every page.

### Testing

`pytest` runs 128 tests (91% line and branch coverage): the fetcher against mocked HTTP responses
(robots.txt, 404, 429 with `Retry-After`, 500, timeouts, blocks), the parsers against 9 saved show
pages and the saved repertoire and calendar pages, the database code and a complete crawl against a
separate test database, and every frontend route with Flask's test client. The tests never use the
network.

## 3. Use of AI tools

**Tool.** Claude Code (Anthropic), an AI coding agent, used inside VS Code. It can read and write
files in the project folder and run terminal commands (tests, the crawler, MySQL queries) when
allowed. The full prompt history is kept in `Jurnal_prompturi_AI.md`.

**How the work was divided.** I used the AI as the implementer and kept the role of project owner.

- **My part (architecture, delegation, decisions):** I wrote the project brief before any code:
  the stack (HTTPX, BeautifulSoup, Protego, PyMySQL with plain SQL, Flask), the module structure,
  six stages with a definition of done for each, and a verification plan. I set hard rules: respect
  robots.txt and a 2 s delay, never invent data (unpublished fields stay `NULL`), never put
  credentials in committed files, and **the AI never runs git commands that write or publish**: I
  made every commit and push myself. At the start of each stage the AI presented the open questions
  with trade-offs and a recommendation, and I decided. Examples of my decisions: crawl all 74 shows
  including the archive (with an `is_current` flag); a fixed calendar window of the current month
  plus 3 (I chose this over the AI's first recommendation because it is more predictable); delete
  future performances that disappear from the site, but only after a complete crawl; store
  web-sized posters instead of the 2–34 MB originals; trim the saved test pages before the repository
  became public. I also did the checks that need a person: the site in a browser at desktop and phone
  width, and the app with Wi-Fi turned off.
- **The AI's part (the repetitive, time-consuming work):** analysing the site's HTML, writing the
  crawler, parsers, SQL, templates and CSS, writing the 128 tests, re-parsing all 74 show pages
  after every parser change to find the cases still wrong, running the real crawls and the 17
  verification checks, and drafting the README and the documentation.

**Prompt examples.** My prompts were short, because the brief already held the context:

- *"ok your recommendations are solid, but i think that option c with the fixed window is the most
  reliable one"*: the AI had explained three options for the calendar window with trade-offs; it
  implemented my choice and made the number of months configurable.
- *"ok, lets disect the problems / continua"*: the AI listed the show pages whose parsed fields
  looked wrong (for example a review quote taken as the description, or a character named
  "Asistent regie" filed under the creative team), fixed the rules one by one, and showed before/after
  results for all 74 pages to prove that nothing else changed.
- *"actually do this, venv.nosync + symlink"*: for a macOS problem (iCloud hid files inside `.venv`,
  which broke the imports) I rejected the AI's first proposal (moving the project out of the Desktop
  folder) and chose this fix instead.

**Problems and critical analysis.**

- **The brief's assumptions were wrong, and the AI's site analysis caught it** before coding:
  about 70 links became 74 shows in two separate grids, and "about 35 events" was in fact the 35 day
  cells of the calendar (12 real events). Checking the real site first was worth it.
- **The AI makes mistakes that only show in real data.** After switching to web-sized posters, a
  real crawl showed that nothing had changed: the AI's skip rule kept the old file. It was caught
  because each stage ended with checks on the database, not only on tests; the AI fixed it and
  added a test for that case. Its time estimates were also optimistic (about 6 minutes predicted,
  8 measured for the first crawl).
- **Parsing hand-made pages risks rules that fit one page and break another.** The AI's answer,
  re-checking all 74 pages after every change and adding a test per rule, worked, but the parsers
  still depend on the site's current HTML.
- **Limits of delegation.** The AI works fast and follows the rules it is given, but it can't
  judge what matters to the user or to the course. Decisions about scope, data and publishing stayed
  with me, and every result I report was measured, not taken from the AI's description (see
  `VERIFICATION.md`).

## 4. Installation and running

Requirements: Python 3.12 or newer, MySQL 8 running locally, Git.

1. Get the code and install the dependencies:

   ```bash
   git clone https://github.com/AlexandruMihaiVrabie/theater-crawler-tdr.git
   cd theater-crawler-tdr
   python3 -m venv .venv
   source .venv/bin/activate            # Windows: .venv\Scripts\activate
   pip install -r requirements.txt
   ```

2. Create the databases and a user (as MySQL root):

   ```sql
   CREATE DATABASE theater_crawler      CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
   CREATE DATABASE theater_crawler_test CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
   CREATE USER 'theater'@'localhost' IDENTIFIED BY 'choose-a-password';
   GRANT ALL PRIVILEGES ON theater_crawler.*      TO 'theater'@'localhost';
   GRANT ALL PRIVILEGES ON theater_crawler_test.* TO 'theater'@'localhost';
   ```

3. Configure and create the tables:

   ```bash
   cp .env.example .env         # DB_USER, DB_PASSWORD, CRAWLER_CONTACT_EMAIL
   python -m theater.setup_db   # applies sql/schema.sql to both databases
   ```

   Settings: `CRAWLER_DELAY_SECONDS` (default 2) and `CRAWLER_MONTHS_AHEAD` (default 3, range 0–12).

4. Run the crawler, then the website:

   ```bash
   python -m theater.crawler.run      # prints a summary; exit code 0 / 1 / 2
   flask --app theater.web.app run    # http://127.0.0.1:5000
   ```

   A full crawl takes about 4 minutes when posters are already stored (80 requests) and up to about
   8 minutes the first time. It can be scheduled (for example with `cron`), because re-running it
   only updates the data.

5. Tests and checks:

   ```bash
   ruff format --check . && ruff check .
   pytest --cov=src/theater
   ```

On macOS, if the project folder is synced by iCloud, create the virtual environment as
`.venv.nosync` and link it as `.venv` (iCloud hides files inside `.venv`, which breaks the
editable install on Python 3.12+).

## 5. Conclusions and future development

The project collects the complete repertoire of the theater and its published schedule into a
relational database, keeps that data up to date on every run without duplicates, and serves it
through a fast, responsive website that works without the original site. Verified results are in
`VERIFICATION.md`: 74 of 74 shows and 12 of 12 performances collected with no errors, all events
linked to their show, hand comparison with the live pages without differences, two consecutive
crawls with identical row counts, and a fresh installation that works by following only the README.

The main lessons:

- the site analysis before writing code (`docs/site-notes.md`) changed the design: the calendar's
  JSON-LD replaced dozens of event-page requests, and the real number of shows (74 in two grids)
  differed from the initial estimate;
- hand-made pages need parsing rules tested on many real examples; testing all 74 pages offline
  after every change showed the effect of each rule immediately;
- "never invent data" has to be enforced in code: a month-only premiere stays without a date, a
  description made only of review quotes stays empty.

Limits: the crawler depends on the current HTML of the site and must be adapted if it changes
(unparsable pages are reported, not guessed); the site does not publish genre or language, and
publishes age, author and premiere for only part of the shows; only the months already published
in the calendar can be collected.

Possible developments:

- scheduled crawls with a history of changes (new shows, cancelled or moved performances) and
  notifications;
- a small JSON API next to the HTML pages, and an iCalendar export of the schedule;
- more filters (for example by director or venue on the show list) and full-text search in
  descriptions;
- monitoring of parser health (an alert when the share of empty fields suddenly grows after a site
  update);
- support for more theaters through one parser module per site.

## 6. Bibliography

1. Course material, *Crawlere și scrapere web*, Tehnologii Web (PDF provided by the course).
2. Course material, *Lista proiecte*, Tehnologii Web: project 11 and documentation structure
   (PDF provided by the course).
3. M. Koster, G. Illyes, H. Zeller, L. Sassman, *RFC 9309: Robots Exclusion Protocol*, IETF, 2022.
   https://www.rfc-editor.org/rfc/rfc9309
4. R. Fielding, M. Nottingham, J. Reschke (eds.), *RFC 9110: HTTP Semantics*, IETF, 2022
   (status codes, `Retry-After`). https://www.rfc-editor.org/rfc/rfc9110
5. HTTPX documentation. https://www.python-httpx.org/
6. Protego, robots.txt parser (Scrapy project). https://github.com/scrapy/protego
7. Beautiful Soup documentation. https://www.crummy.com/software/BeautifulSoup/bs4/doc/
8. lxml documentation. https://lxml.de/
9. schema.org, *Event* type. https://schema.org/Event
10. JSON-LD. https://json-ld.org/
11. MySQL 8.4 Reference Manual, *INSERT … ON DUPLICATE KEY UPDATE*.
    https://dev.mysql.com/doc/refman/8.4/en/insert-on-duplicate.html
12. MySQL 8.4 Reference Manual, *Unicode Character Sets* (collations).
    https://dev.mysql.com/doc/refman/8.4/en/charset-unicode-sets.html
13. PyMySQL documentation. https://pymysql.readthedocs.io/
14. Flask documentation. https://flask.palletsprojects.com/
15. Jinja documentation. https://jinja.palletsprojects.com/
16. pytest documentation. https://docs.pytest.org/
17. pytest-cov documentation. https://pytest-cov.readthedocs.io/
18. Ruff documentation. https://docs.astral.sh/ruff/
19. python-dotenv. https://github.com/theskumar/python-dotenv
20. Teatrul Dramaturgilor Români, official website (data source). https://teatruldramaturgilor.ro
