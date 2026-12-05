"""Page routes: /, /shows, /shows/<id>, /schedule."""

from __future__ import annotations

from flask import Blueprint, abort, render_template, request

from theater.web import queries
from theater.web.app import current_time, get_db

bp = Blueprint("pages", __name__)

MAX_QUERY_CHARS = 100
HOME_UPCOMING = 8


@bp.get("/")
def index() -> str:
    """Home: counts and the next performances."""
    conn, now = get_db(), current_time()
    return render_template(
        "index.html",
        stats=queries.stats(conn, now),
        upcoming=queries.upcoming_performances(conn, now, HOME_UPCOMING),
    )


@bp.get("/shows")
def shows() -> str:
    """Repertoire grid with title search."""
    query = request.args.get("q", "").strip()[:MAX_QUERY_CHARS]
    rows = queries.list_shows(get_db(), query or None)
    return render_template(
        "shows.html",
        query=query,
        current=[s for s in rows if s["is_current"]],
        archive=[s for s in rows if not s["is_current"]],
        total=len(rows),
    )


@bp.get("/shows/<int:show_id>")
def show_detail(show_id: int) -> str:
    """One show and its upcoming performances."""
    conn = get_db()
    show = queries.get_show(conn, show_id)
    if show is None:
        abort(404)
    return render_template(
        "show.html",
        show=show,
        performances=queries.show_performances(conn, show_id, current_time()),
    )


@bp.get("/schedule")
def schedule() -> str:
    """Performances grouped by day, filtered by month and venue."""
    conn = get_db()
    month = request.args.get("month", "").strip()
    venue = request.args.get("venue", "").strip()
    if month and not queries.MONTH_RE.match(month):
        abort(400)
    performances = queries.schedule(conn, current_time(), month or None, venue or None)
    return render_template(
        "schedule.html",
        days=queries.group_by_day(performances),
        count=len(performances),
        months=queries.schedule_months(conn),
        venues=queries.venues(conn),
        month=month,
        venue=venue,
    )
