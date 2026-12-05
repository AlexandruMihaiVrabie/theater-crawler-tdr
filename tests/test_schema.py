import pytest

from theater.config import Settings
from theater.db import connection
from theater.setup_db import SCHEMA_PATH, setup_database, split_sql


def test_split_sql_ignores_comments_and_blank_statements() -> None:
    script = "-- comment; with semicolon\nCREATE TABLE a (x INT);\n\n;CREATE TABLE b (y INT);\n"
    assert split_sql(script) == ["CREATE TABLE a (x INT)", "CREATE TABLE b (y INT)"]


def test_schema_file_has_two_tables() -> None:
    statements = split_sql(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert len(statements) == 2
    assert statements[0].startswith("CREATE TABLE IF NOT EXISTS shows")
    assert statements[1].startswith("CREATE TABLE IF NOT EXISTS performances")


@pytest.mark.db
def test_schema_applies_and_has_unique_keys(db_settings: Settings) -> None:
    tables = setup_database(db_settings, db_settings.db_test_name)
    assert tables == ["performances", "shows"]

    with connection(db_settings, db_settings.db_test_name) as conn, conn.cursor() as cur:
        cur.execute("SHOW CREATE TABLE shows")
        shows_ddl = cur.fetchone()["Create Table"]
        cur.execute("SHOW CREATE TABLE performances")
        perf_ddl = cur.fetchone()["Create Table"]

    assert "UNIQUE KEY `uq_shows_source_url_hash` (`source_url_hash`)" in shows_ddl
    assert "`is_current` tinyint(1) NOT NULL DEFAULT '0'" in shows_ddl
    assert (
        "UNIQUE KEY `uq_performances_show_start_venue` (`show_id`,`start_at`,`venue`)" in perf_ddl
    )
    assert "`start_at` datetime NOT NULL" in perf_ddl
    assert "`venue` varchar(255) COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT ''" in perf_ddl
    assert "ON DELETE CASCADE ON UPDATE CASCADE" in perf_ddl
