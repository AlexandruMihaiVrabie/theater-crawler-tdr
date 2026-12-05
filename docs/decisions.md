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
