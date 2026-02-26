"""Dashboard route: GET /"""
from flask import Blueprint, render_template, current_app
from .. import database as db
from .. import calendar_client
from .. import artist_filter as af
from ..scheduler import get_next_run_time

bp = Blueprint("dashboard", __name__)


@bp.route("/")
def index():
    recent_events = db.get_recent_events(limit=10)
    scrape_logs = db.get_scrape_logs(limit=10)
    next_run = get_next_run_time()
    is_authorized = False
    try:
        is_authorized = calendar_client.is_authorized()
    except Exception:
        pass

    artist_info = af.get_cache_info()

    return render_template(
        "dashboard.html",
        recent_events=recent_events,
        scrape_logs=scrape_logs,
        next_run=next_run,
        is_authorized=is_authorized,
        artist_info=artist_info,
    )
