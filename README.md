# Theater Crawler — Teatrul Dramaturgilor Români

A polite web crawler that collects the repertoire and performance schedule of
[Teatrul Dramaturgilor Români](https://teatruldramaturgilor.ro) (a Bucharest theater) into MySQL,
and a responsive Flask website that serves that data **only from the database**.

Built as a university project (Web Technologies, project 11) with Python, MySQL and plain SQL.
Unofficial: not affiliated with the theater.

> **CV bullet:** Built a polite Python web crawler (robots.txt, 2 s rate limit, retry/backoff,
> block detection) that collects all 74 shows and the published performance schedule of a theater's
> WordPress site into MySQL with idempotent upserts (re-runs: 0 duplicates, 0 errors), plus a Flask
> frontend with search and filters; 128 automated tests, 91% coverage.

## What it does

- **Crawls politely:** reads `robots.txt` (Protego), identifies itself with a User-Agent that
  includes a contact email, waits at least 2 s between requests (one worker), retries 429/5xx and
  timeouts with exponential backoff, honours `Retry-After`, and **stops** on 401/403, login
  redirects or bot challenges instead of working around them.
- **Discovers** the 74 shows of the repertoire page (31 current, 43 archive) and the performances of
  the current month plus 3 months ahead from the calendar's JSON-LD data.
- **Parses** show pages whose editors use many different layouts (labels with and without colons,
  `Character: Name`, `NAME (character)`, credits on one line, …) with a tested line-based state
  machine. Fields the site does not publish stay `NULL`; nothing is invented.
- **Stores** shows and performances with `INSERT … ON DUPLICATE KEY UPDATE` (re-running never
  creates duplicates), and posters as local files named by their SHA-256 hash.
- **Serves** a server-rendered website: home, show grid with title search (case- and
  diacritics-insensitive: `iarna` finds "iarnă"), show pages, and a schedule with month and venue
  filters. No JavaScript, no CDN: it works with the network turned off.

## Results (measured on 2026-12-05, details in [VERIFICATION.md](VERIFICATION.md))

| | |
|---|---|
| Shows collected | 74 (31 current, 43 archive), 0 page errors |
| Performances collected | 12 (all events published at crawl time: December 2026; later months not yet published) |
| Events linked to a show | 12 / 12 |
| Posters | 74 / 74 stored, every file's SHA-256 matches the database (21 MB) |
| Full crawl, first run | 157 requests, 472 s (posters included) |
| Re-run | 80 requests, 224 s, row counts unchanged, 0 posters downloaded again |
| Smallest gap between two requests | 2.08 s (configured delay: 2 s) |
| Hand comparison with the live site | 5 / 5 shows and 12 / 12 performances match |
| Tests | 128 passed, 91% line + branch coverage (`pytest --cov`) |

## Architecture

```
teatruldramaturgilor.ro
        │  robots.txt · 2 s delay · retries · stop on block
        ▼
fetcher.py ──► discovery.py ──► parsers.py ──► normalize.py
 (httpx,        (repertoire,      (BeautifulSoup   (dates, durations,
  Protego)       calendar months,  + lxml)          titles, URLs)
                 event→show link)        │
                                         ▼
                 posters.py ──► repository.py ──► MySQL 8 (shows, performances)
                 (SHA-256 files)  (plain-SQL upserts)        │
                                                             ▼
                              Flask + Jinja: /  /shows  /shows/<id>  /schedule
```

| Path | Purpose |
|---|---|
| `sql/schema.sql` | Tables `shows` and `performances` (unique keys, FK with cascade) |
| `src/theater/crawler/` | `fetcher`, `discovery`, `parsers`, `normalize`, `posters`, `run` (CLI) |
| `src/theater/repository.py` | Upserts and cleanup queries |
| `src/theater/web/` | Flask app factory, routes, read-only queries, templates, CSS |
| `tests/` | pytest suite; `tests/fixtures/` holds trimmed copies of real pages |
| `docs/` | [Site notes](docs/site-notes.md), [decisions log](docs/decisions.md), [project documentation](docs/documentation.md) |

## Setup

Requirements: Python 3.12+, MySQL 8 running locally, Git.

```bash
git clone https://github.com/AlexandruMihaiVrabie/theater-crawler-tdr.git
cd theater-crawler-tdr
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt      # also installs the project itself (editable)
```

Create the two databases and a MySQL user (as the MySQL root user, `mysql -u root -p`):

```sql
CREATE DATABASE theater_crawler      CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE theater_crawler_test CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'theater'@'localhost' IDENTIFIED BY 'choose-a-password';
GRANT ALL PRIVILEGES ON theater_crawler.*      TO 'theater'@'localhost';
GRANT ALL PRIVILEGES ON theater_crawler_test.* TO 'theater'@'localhost';
```

Configure and create the tables:

```bash
cp .env.example .env      # set DB_USER, DB_PASSWORD and CRAWLER_CONTACT_EMAIL
python -m theater.setup_db   # applies sql/schema.sql to both databases
# equivalent: mysql -u theater -p theater_crawler < sql/schema.sql  (and the same for _test)
```

`CRAWLER_CONTACT_EMAIL` is required: it goes into the User-Agent so the site owner can reach you.

## Run

```bash
python -m theater.crawler.run            # full crawl (~4-8 min); prints a summary
python -m theater.crawler.run --skip-posters   # faster, data only
flask --app theater.web.app run          # http://127.0.0.1:5000
```

The crawler's exit code is `0` (clean run), `1` (finished, some pages failed) or `2` (stopped:
blocked by the site, repertoire unavailable, or configuration problem).

## Tests and code quality

```bash
ruff format --check . && ruff check .
pytest --cov=src/theater      # tests marked `db` are skipped if MySQL is not reachable
```

Tests never touch the network: the crawler is tested with mocked HTTP responses and saved pages,
the database code against `theater_crawler_test`.

## Design choices and limits

- Plain SQL with PyMySQL instead of an ORM: two tables, and the upsert logic stays visible.
  Every decision is logged with its reason in [docs/decisions.md](docs/decisions.md).
- Times are stored as the local Bucharest wall-clock time shown on the site (the site's JSON-LD
  carries a wrong `+03:00` offset in winter).
- Genre and language are not published by the site and stay empty. Author, age and premiere date
  are published for only part of the shows (61, 19 and 50 of 74).
- Tickets, prices and availability are out of scope.
- If the site changes its HTML, the parsers may need updating; the crawl summary reports pages it
  could not parse instead of storing guesses.

### macOS note (iCloud Desktop)

If the project sits in an iCloud-synced folder, iCloud may hide files inside `.venv` and Python
3.12+ then ignores the editable install. Create the venv as `.venv.nosync` and link it:
`python3 -m venv .venv.nosync && ln -s .venv.nosync .venv`.

## Data and credits

Repertoire, schedule and posters © Teatrul Dramaturgilor Români, collected from their public
website for an educational project. The crawler respects `robots.txt` and a 2 s delay between
requests. Posters are downloaded locally and are not part of this repository.
