"""Create the main and test databases and apply sql/schema.sql to both.

Usage: python -m theater.setup_db
"""

from __future__ import annotations

from pathlib import Path

from theater import PROJECT_ROOT
from theater.config import Settings, get_settings
from theater.db import connect

SCHEMA_PATH = PROJECT_ROOT / "sql" / "schema.sql"


def split_sql(script: str) -> list[str]:
    """Split a simple SQL script into statements (drops `--` comment lines)."""
    lines = [line for line in script.splitlines() if not line.lstrip().startswith("--")]
    statements = (part.strip() for part in "\n".join(lines).split(";"))
    return [s for s in statements if s]


def setup_database(settings: Settings, name: str, schema_path: Path = SCHEMA_PATH) -> list[str]:
    """Create database `name` if needed, apply the schema, and return its table names."""
    statements = split_sql(schema_path.read_text(encoding="utf-8"))
    conn = connect(settings, database=None)
    try:
        with conn.cursor() as cur:
            # `name` is validated in config (letters, digits, underscores only).
            cur.execute(
                f"CREATE DATABASE IF NOT EXISTS `{name}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
            cur.execute(f"USE `{name}`")
            for statement in statements:
                cur.execute(statement)
            cur.execute("SHOW TABLES")
            tables = sorted(next(iter(row.values())) for row in cur.fetchall())
        conn.commit()
    finally:
        conn.close()
    return tables


def main() -> None:
    """Set up both databases and print the resulting tables."""
    settings = get_settings()
    for name in (settings.db_name, settings.db_test_name):
        tables = setup_database(settings, name)
        print(f"{name}: tables = {', '.join(tables)}")


if __name__ == "__main__":
    main()
