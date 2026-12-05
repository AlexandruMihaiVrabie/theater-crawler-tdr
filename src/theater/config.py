"""Application settings loaded from environment variables (and `.env`)."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

from dotenv import load_dotenv

from theater import PROJECT_ROOT

_DB_NAME_RE = re.compile(r"^[A-Za-z0-9_]{1,64}$")


class ConfigError(ValueError):
    """Raised when a required setting is missing or invalid."""


@dataclass(frozen=True)
class Settings:
    """Typed view of all settings the application needs."""

    db_host: str
    db_port: int
    db_user: str
    db_password: str
    db_name: str
    db_test_name: str
    base_url: str
    crawler_contact_email: str
    crawler_delay_seconds: float
    crawler_months_ahead: int = 3


def _require(env: Mapping[str, str], key: str) -> str:
    value = env.get(key, "").strip()
    if not value:
        raise ConfigError(f"Missing required setting: {key}")
    return value


def _db_name(env: Mapping[str, str], key: str) -> str:
    # Database names are interpolated into DDL, so restrict them to safe identifiers.
    value = _require(env, key)
    if not _DB_NAME_RE.fullmatch(value):
        raise ConfigError(f"{key} must contain only letters, digits and underscores")
    return value


def settings_from_mapping(env: Mapping[str, str]) -> Settings:
    """Build Settings from a mapping of environment-style keys."""
    try:
        port = int(env.get("DB_PORT", "3306"))
        delay = float(env.get("CRAWLER_DELAY_SECONDS", "2"))
        months_ahead = int(env.get("CRAWLER_MONTHS_AHEAD", "3"))
    except ValueError as exc:
        raise ConfigError(f"Invalid numeric setting: {exc}") from exc
    if delay < 0:
        raise ConfigError("CRAWLER_DELAY_SECONDS must be >= 0")
    if not 0 <= months_ahead <= 12:
        raise ConfigError("CRAWLER_MONTHS_AHEAD must be between 0 and 12")

    return Settings(
        db_host=env.get("DB_HOST", "127.0.0.1").strip() or "127.0.0.1",
        db_port=port,
        db_user=_require(env, "DB_USER"),
        db_password=env.get("DB_PASSWORD", ""),
        db_name=_db_name(env, "DB_NAME"),
        db_test_name=_db_name(env, "DB_TEST_NAME"),
        base_url=_require(env, "BASE_URL").rstrip("/"),
        crawler_contact_email=env.get("CRAWLER_CONTACT_EMAIL", "").strip(),
        crawler_delay_seconds=delay,
        crawler_months_ahead=months_ahead,
    )


def get_settings() -> Settings:
    """Load `.env` from the project root (if present) and return Settings."""
    load_dotenv(PROJECT_ROOT / ".env")
    return settings_from_mapping(os.environ)
