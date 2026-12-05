"""MySQL connection helpers (PyMySQL, plain SQL)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import pymysql
from pymysql.connections import Connection
from pymysql.cursors import DictCursor

from theater.config import Settings


def connect(settings: Settings, database: str | None = None) -> Connection:
    """Open a utf8mb4 connection; `database=None` connects to the server only."""
    return pymysql.connect(
        host=settings.db_host,
        port=settings.db_port,
        user=settings.db_user,
        password=settings.db_password,
        database=database,
        charset="utf8mb4",
        cursorclass=DictCursor,
        autocommit=False,
    )


@contextmanager
def connection(settings: Settings, database: str | None = None) -> Iterator[Connection]:
    """Yield a connection that commits on success and rolls back on error."""
    conn = connect(settings, database if database is not None else settings.db_name)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
