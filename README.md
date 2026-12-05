# Theater Crawler — Teatrul Dramaturgilor Români

Polite web crawler and Flask frontend for the repertoire and schedule of
[Teatrul Dramaturgilor Români](https://teatruldramaturgilor.ro) (Python, MySQL).

> Work in progress. The full README (architecture, results, screenshots) is written in the final stage.

## Quick start
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # fill in your local MySQL credentials
mysql -u <user> -p theater_crawler      < sql/schema.sql
mysql -u <user> -p theater_crawler_test < sql/schema.sql
pytest
```
The two databases must exist first (`CREATE DATABASE ... CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci`).
Alternatively, `python -m theater.setup_db` creates both databases and applies the schema in one step.
