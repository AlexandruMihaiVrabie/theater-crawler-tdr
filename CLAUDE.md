# Theater Crawler — Teatrul Dramaturgilor Români

Current stage: Stage 5 — Verification and documentation (done, awaiting the owner's commit and push; then the owner makes the repo public). Results in `VERIFICATION.md`.
Findings about the site are in `docs/site-notes.md`; design decisions in `docs/decisions.md`.

## Purpose
University web project (Tehnologii Web, project 11) and GitHub portfolio project.
A polite crawler collects the repertoire (shows) and schedule (performances) of
https://teatruldramaturgilor.ro into a local MySQL database; a responsive Flask
frontend serves the data **only from MySQL**. Tickets, prices and availability are out of scope.

## Stack
Python 3.12, pip + venv, httpx, beautifulsoup4 + lxml, protego (robots.txt), PyMySQL
(plain SQL, `INSERT ... ON DUPLICATE KEY UPDATE`, no ORM), Flask + Jinja, plain CSS,
python-dotenv. MySQL 8 installed locally (no Docker). Tooling: ruff, pytest, pytest-cov.
Pinned versions are in `requirements.txt`; ask before changing the stack.

## Folder structure
```
sql/schema.sql                     tables shows + performances (no CREATE DATABASE)
sql/migrations/                    ALTER scripts for databases created before a schema change
src/theater/config.py              settings from .env
src/theater/db.py                  PyMySQL connection helpers
src/theater/setup_db.py            creates both databases and applies the schema
src/theater/repository.py          upserts (Stage 3)
src/theater/crawler/               fetcher, discovery, parsers, normalize, posters, run (Stages 1-3)
src/theater/web/                   Flask app, routes, templates, static/css, static/posters (Stage 4)
tests/                             pytest; tests/fixtures/ holds saved real HTML pages
docs/                              technical notes and decisions log
```
Course material (PDFs, `Jurnal_prompturi_AI.md`) and `PLAN_STAGES.md`, `VERIFICATION_PLAN.md`
are owner files: never modify or delete them.

## Setup and run
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt          # also installs this package in editable mode
cp .env.example .env                     # then fill in DB credentials and contact email
mysql -u <user> -p theater_crawler      < sql/schema.sql   # databases created beforehand (README)
mysql -u <user> -p theater_crawler_test < sql/schema.sql
# alternative: python -m theater.setup_db (creates both databases and applies the schema)
python -m theater.crawler.run            # full crawl (Stage 3)
flask --app theater.web.app run          # start the frontend (Stage 4)
```

macOS/iCloud note: this folder is on an iCloud-synced Desktop. iCloud sets the `hidden` flag
on files inside a `.venv` folder, and Python 3.12+ skips hidden `.pth` files, which breaks
`import theater` outside pytest. So the real venv is `.venv.nosync` (iCloud ignores `*.nosync`)
and `.venv` is a symlink to it. To recreate it:
`rm -rf .venv .venv.nosync && python3 -m venv .venv.nosync && ln -s .venv.nosync .venv`
then `source .venv/bin/activate && pip install -r requirements.txt`.

## Tests and lint
```bash
ruff format . && ruff check .
pytest --cov=src/theater
```
Tests marked `db` use `DB_TEST_NAME` and are skipped when MySQL is not reachable.

## Rules
- Respect robots.txt, identifiable User-Agent with contact email, fixed delay (default 2 s).
- Never invent data: fields the site does not publish stay NULL.
- Times are stored as local Bucharest time (DATETIME, no TZ conversion).
- Posters are stored as files under `src/theater/web/static/posters/` (gitignored).

## Git workflow (project-specific)
The owner runs all git write commands. Claude Code never runs `git init`, `git add`, `git commit`, `git push`, `git remote add` or `gh repo create`. At the end of each stage Claude Code runs the checks and the read-only repository check (status, ls-files, check-ignore), then gives the owner the exact commands to run (git add with explicit paths, git commit with a Conventional Commit message, git push) and waits. Before each stage Claude Code gives the owner the manual steps (if any) and waits until they are done. Read-only git commands are allowed. All other global standards still apply (confirmation policy, tests, English only).
