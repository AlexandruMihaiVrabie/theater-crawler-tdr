"""Shared pytest fixtures."""

from __future__ import annotations

import pymysql
import pytest

from theater.config import ConfigError, Settings, get_settings


@pytest.fixture(scope="session")
def db_settings() -> Settings:
    """Settings for the test database; skip DB tests if MySQL is not reachable."""
    try:
        settings = get_settings()
    except ConfigError as exc:
        pytest.skip(f"No usable .env for DB tests: {exc}")
    try:
        conn = pymysql.connect(
            host=settings.db_host,
            port=settings.db_port,
            user=settings.db_user,
            password=settings.db_password,
            connect_timeout=3,
        )
        conn.close()
    except pymysql.MySQLError as exc:
        pytest.skip(f"MySQL not reachable: {exc}")
    return settings
