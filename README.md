<div align="center">

# Theater Crawler

**The repertoire and schedule of Teatrul Dramaturgilor Români, crawled politely into MySQL
and served by a fast, responsive Flask website.**

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.1-000000?logo=flask&logoColor=white)
![MySQL](https://img.shields.io/badge/MySQL-8.4-4479A1?logo=mysql&logoColor=white)
![Tests](https://img.shields.io/badge/tests-128%20passed-2E7D32)
![Coverage](https://img.shields.io/badge/coverage-91%25-2E7D32)
![Code style](https://img.shields.io/badge/code%20style-ruff-D7FF64)

[Features](#features) · [Results](#results) · [Architecture](#architecture) ·
[Getting started](#getting-started) · [Testing](#testing) · [Documentation](#documentation)

</div>

---

## Overview

[Teatrul Dramaturgilor Români](https://teatruldramaturgilor.ro) is a Bucharest theater that
publishes its shows and performance calendar as hand-formatted web pages. This project turns them
into structured data:

1. a **polite crawler** discovers every show and scheduled performance and extracts the details;
2. a **MySQL database** stores them, so every new crawl updates the data instead of duplicating it;
3. a **Flask website** lets visitors browse, search and filter, reading **only from the database**.

> **In one line:** Built a polite Python web crawler (robots.txt, 2 s rate limit, retry/backoff,
> block detection) that collects all 74 shows and the published performance schedule of a theater's
> WordPress site into MySQL with idempotent upserts (re-runs: 0 duplicates, 0 errors), plus a Flask
> frontend with search and filters; 128 automated tests, 91% coverage.

University project (Web Technologies, project 11). Unofficial: not affiliated with the theater.

## Features

<table>
<tr>
<td width="50%" valign="top">

### Polite crawling
- Checks `robots.txt` before any request (Protego)
- One worker, at least **2 s** between requests
- Identifies itself with a User-Agent and contact email
- Retries 429 / 5xx / timeouts with exponential backoff, honours `Retry-After`
- **Stops** on 401/403, login redirects or bot challenges instead of working around them

</td>
<td width="50%" valign="top">

### Reliable extraction
- Reads the calendar's **JSON-LD** (schema.org `Event`): one request per month
- Parses hand-made show pages with a tested **line-based state machine**
- Links events to shows by normalized title, and reports any event it can't match
- **Never invents data**: unpublished fields stay `NULL`

</td>
</tr>
<tr>
<td width="50%" valign="top">

### Safe storage
- Plain SQL upserts (`INSERT … ON DUPLICATE KEY UPDATE`): **re-runs create no duplicates**
- Posters stored as files named by their **SHA-256**, type checked from the file bytes
- Cancelled or moved performances removed only after a complete crawl
- Local Bucharest time stored exactly as published

</td>
<td width="50%" valign="top">

### Clean frontend
- Show grid, show pages and a day-by-day schedule
- Title search that ignores case and diacritics (`iarna` finds *iarnă*)
- Month and venue filters
- Responsive plain CSS with dark mode; no JavaScript, no CDN: **works offline**

</td>
</tr>
</table>

## Results

Measured on 2026-12-05 against the live site. Every number comes from a real run recorded in
[VERIFICATION.md](VERIFICATION.md).

| Metric | Value |
|---|---|
| Shows collected | **74 / 74** (31 current, 43 archive), 0 page errors |
| Performances collected | **12 / 12** published at crawl time, all linked to their show |
| Posters | **74 / 74** stored, every file matches its SHA-256 (21 MB in total) |
| Full crawl | 157 requests in 472 s the first time; **80 requests in 224 s** on re-runs |
| Re-run effect | row counts unchanged, 0 duplicates, 0 posters downloaded again |
| Politeness | smallest gap between two requests **2.08 s**; 0 disallowed requests |
| Accuracy | hand comparison with the live pages: **5 / 5 shows, 12 / 12 performances** match |
| Quality | **128 tests passed**, 91% line + branch coverage, `ruff` clean |

## Architecture

```mermaid
flowchart LR
    site(["teatruldramaturgilor.ro"])
    subgraph crawler["Crawler: python -m theater.crawler.run"]
        direction LR
        fetcher["fetcher<br/>robots.txt · 2 s delay · retries"]
        discovery["discovery<br/>repertoire · calendar months"]
        parsers["parsers + normalize<br/>HTML / JSON-LD to records"]
        posters["posters<br/>SHA-256 files"]
        repo["repository<br/>plain-SQL upserts"]
        fetcher --> discovery --> parsers --> repo
        parsers --> posters --> repo
    end
    db[("MySQL 8<br/>shows · performances")]
    web["Flask + Jinja<br/>/ · /shows · /shows/:id · /schedule"]
    site --> fetcher
    repo --> db --> web
```

| Layer | Technology | Why |
|---|---|---|
| HTTP | HTTPX, Protego | timeouts, connection reuse, standards-based robots.txt rules |
| Parsing | Beautiful Soup + lxml | fast, tolerant of real-world HTML, CSS selectors |
| Storage | MySQL 8, PyMySQL, plain SQL | two tables; the upsert logic stays visible |
| Web | Flask, Jinja, plain CSS | server-rendered, read-only pages; no build step |
| Quality | pytest, pytest-cov, ruff | offline tests, coverage, one formatter and linter |

<details>
<summary><b>Project structure</b></summary>

```
sql/schema.sql                 tables shows + performances (unique keys, FK with cascade)
src/theater/
  config.py · db.py            settings from .env, MySQL connections
  repository.py                upserts and cleanup queries
  setup_db.py                  creates the databases and applies the schema
  crawler/
    fetcher.py                 polite HTTP client
    discovery.py               which pages and months to visit, event-to-show linking
    parsers.py · normalize.py  extraction and cleaning
    posters.py                 poster download and storage
    run.py                     command-line crawl with a summary report
  web/
    app.py · routes.py         Flask app factory and pages
    queries.py                 read-only SQL
    templates/ · static/css/   Jinja templates and stylesheet
tests/                         128 tests; fixtures/ holds trimmed copies of real pages
docs/                          site notes, decisions log, project documentation
```

</details>

## Getting started

**Requirements:** Python 3.12+, MySQL 8 running locally, Git.

```bash
git clone https://github.com/AlexandruMihaiVrabie/theater-crawler-tdr.git
cd theater-crawler-tdr
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt      # also installs the project itself (editable)
```

<details>
<summary><b>Create the MySQL databases and user</b> (once, as MySQL root)</summary>

```sql
CREATE DATABASE theater_crawler      CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE theater_crawler_test CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'theater'@'localhost' IDENTIFIED BY 'choose-a-password';
GRANT ALL PRIVILEGES ON theater_crawler.*      TO 'theater'@'localhost';
GRANT ALL PRIVILEGES ON theater_crawler_test.* TO 'theater'@'localhost';
```

</details>

Configure, create the tables, crawl and start the site:

```bash
cp .env.example .env                  # set DB_USER, DB_PASSWORD and CRAWLER_CONTACT_EMAIL
python -m theater.setup_db            # applies sql/schema.sql to both databases
python -m theater.crawler.run         # full crawl, about 4-8 min; prints a summary
flask --app theater.web.app run       # open http://127.0.0.1:5000
```

| Command / setting | Meaning |
|---|---|
| `python -m theater.crawler.run --skip-posters` | faster crawl, data only |
| exit code `0` / `1` / `2` | clean run / finished with page errors / stopped (blocked or misconfigured) |
| `CRAWLER_CONTACT_EMAIL` | required: goes into the User-Agent so the site owner can reach you |
| `CRAWLER_DELAY_SECONDS` | delay between requests, default `2` |
| `CRAWLER_MONTHS_AHEAD` | calendar months after the current one, default `3` (0-12) |

<details>
<summary><b>macOS: project inside an iCloud-synced folder</b></summary>

iCloud may hide files inside `.venv`, and Python 3.12+ then ignores the editable install. Create
the environment as `.venv.nosync` (iCloud skips it) and link it:

```bash
python3 -m venv .venv.nosync && ln -s .venv.nosync .venv
```

</details>

## Testing

```bash
ruff format --check . && ruff check .
pytest --cov=src/theater          # tests marked `db` are skipped if MySQL is not reachable
```

The tests never touch the network. The crawler runs against mocked HTTP responses and saved
pages; the database code and a complete crawl run against `theater_crawler_test`; every page of
the site is tested with Flask's test client.

## Documentation

| Document | Content |
|---|---|
| [VERIFICATION.md](VERIFICATION.md) | 17 checks with real command output |
| [docs/documentation.md](docs/documentation.md) | project documentation: theory, technologies, AI tools, installation, conclusions |
| [docs/decisions.md](docs/decisions.md) | every design decision and the reason for it |
| [docs/site-notes.md](docs/site-notes.md) | how the theater's site is structured |

## Limits

- The parsers fit the site's HTML as of December 2026; pages they can't read are reported, not guessed.
- Genre and language are not published by the site; author, age and premiere date only for part
  of the shows (61, 19 and 50 of 74).
- Tickets, prices and availability are out of scope.

## Data and credits

Repertoire, schedule and posters © Teatrul Dramaturgilor Români, collected from their public
website for an educational project, with `robots.txt` respected and a 2 s delay between requests.
Posters are stored locally and are not part of this repository.
