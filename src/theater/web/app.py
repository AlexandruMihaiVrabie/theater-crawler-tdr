"""Flask application factory. Run with: flask --app theater.web.app run"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from typing import Any

from flask import Flask, g, render_template
from pymysql.connections import Connection

from theater.config import Settings, get_settings
from theater.db import connect
from theater.web import queries

_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_MONTHS_LONG = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]  # fmt: skip


def format_day(value: date | datetime | None) -> str:
    """`Wed 9 Dec 2026` (English, independent of the system locale)."""
    if value is None:
        return ""
    return f"{_DAYS[value.weekday()]} {value.day} {_MONTHS[value.month - 1]} {value.year}"


def format_datetime(value: datetime | None) -> str:
    """`Wed 9 Dec 2026, 19:00`."""
    return f"{format_day(value)}, {value:%H:%M}" if value else ""


def format_month(value: str) -> str:
    """`2026-12` -> `December 2026`."""
    year, month = value.split("-")
    return f"{_MONTHS_LONG[int(month) - 1]} {year}"


def create_app(
    settings: Settings | None = None,
    database: str | None = None,
    now: Callable[[], datetime] = datetime.now,
) -> Flask:
    """Build the app; `database` defaults to DB_NAME, `now` is injectable for tests."""
    app = Flask(__name__)
    settings = settings or get_settings()
    app.config["SETTINGS"] = settings
    app.config["DATABASE"] = database or settings.db_name
    app.config["NOW"] = now

    app.add_template_filter(format_day, "day")
    app.add_template_filter(format_datetime, "datetime")
    app.add_template_filter(format_month, "month")
    app.add_template_filter(queries.group_by_day, "groupby_day")

    @app.teardown_appcontext
    def close_db(_exc: BaseException | None) -> None:
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()

    @app.context_processor
    def footer_data() -> dict[str, Any]:
        return {"last_crawl": queries.last_crawl(get_db())}

    @app.errorhandler(404)
    def not_found(_exc: Exception) -> tuple[str, int]:
        return render_template("404.html"), 404

    from theater.web.routes import bp

    app.register_blueprint(bp)
    return app


def get_db() -> Connection:
    """One MySQL connection per request (closed on teardown)."""
    from flask import current_app

    if "db" not in g:
        g.db = connect(current_app.config["SETTINGS"], current_app.config["DATABASE"])
    return g.db


def current_time() -> datetime:
    """The app's clock (fixed in tests)."""
    from flask import current_app

    return current_app.config["NOW"]()
