import pytest

from theater.config import ConfigError, settings_from_mapping

VALID = {
    "DB_HOST": "127.0.0.1",
    "DB_PORT": "3306",
    "DB_USER": "theater",
    "DB_PASSWORD": "secret",
    "DB_NAME": "theater_crawler",
    "DB_TEST_NAME": "theater_crawler_test",
    "BASE_URL": "https://teatruldramaturgilor.ro/",
    "CRAWLER_CONTACT_EMAIL": "someone@example.com",
    "CRAWLER_DELAY_SECONDS": "2.5",
}


def test_valid_settings_are_parsed() -> None:
    s = settings_from_mapping(VALID)
    assert s.db_port == 3306
    assert s.crawler_delay_seconds == 2.5
    assert s.base_url == "https://teatruldramaturgilor.ro"  # trailing slash stripped


def test_defaults_for_optional_values() -> None:
    env = {k: v for k, v in VALID.items() if k not in {"DB_PORT", "CRAWLER_DELAY_SECONDS"}}
    s = settings_from_mapping(env)
    assert s.db_port == 3306
    assert s.crawler_delay_seconds == 2.0


@pytest.mark.parametrize("missing", ["DB_USER", "DB_NAME", "DB_TEST_NAME", "BASE_URL"])
def test_missing_required_setting_raises(missing: str) -> None:
    env = {k: v for k, v in VALID.items() if k != missing}
    with pytest.raises(ConfigError, match=missing):
        settings_from_mapping(env)


@pytest.mark.parametrize("bad_name", ["theater-crawler", "x; DROP DATABASE y", "a`b"])
def test_unsafe_db_name_rejected(bad_name: str) -> None:
    with pytest.raises(ConfigError):
        settings_from_mapping({**VALID, "DB_NAME": bad_name})


def test_months_ahead_default_and_bounds() -> None:
    assert settings_from_mapping(VALID).crawler_months_ahead == 3
    assert settings_from_mapping({**VALID, "CRAWLER_MONTHS_AHEAD": "0"}).crawler_months_ahead == 0
    with pytest.raises(ConfigError):
        settings_from_mapping({**VALID, "CRAWLER_MONTHS_AHEAD": "13"})


def test_invalid_numbers_rejected() -> None:
    with pytest.raises(ConfigError):
        settings_from_mapping({**VALID, "DB_PORT": "abc"})
    with pytest.raises(ConfigError):
        settings_from_mapping({**VALID, "CRAWLER_DELAY_SECONDS": "-1"})
