"""Events listing route: GET /events"""
from flask import Blueprint, render_template, request
from .. import database as db

bp = Blueprint("events", __name__)


@bp.route("/events")
def events():
    page = int(request.args.get("page", 1))
    per_page = int(request.args.get("per_page", 50))
    site_id = request.args.get("site_id") or None
    status = request.args.get("status") or None

    rows, total = db.get_events(page=page, per_page=per_page, site_id=site_id, status=status)
    total_pages = max(1, (total + per_page - 1) // per_page)

    return render_template(
        "events.html",
        events=rows,
        page=page,
        per_page=per_page,
        total=total,
        total_pages=total_pages,
        site_id_filter=site_id,
        status_filter=status,
    )
