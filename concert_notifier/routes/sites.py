"""Sites management route: GET /sites"""
from flask import Blueprint, render_template, current_app, redirect, url_for, request
from .. import database as db

bp = Blueprint("sites", __name__)


@bp.route("/sites")
def sites():
    config = current_app.config["CONCERT_CONFIG"]
    config_sites = config.get("sites", {})
    db_sites = {s["site_id"]: s for s in db.get_all_sites()}

    sites_data = []
    for site_id, cfg in config_sites.items():
        db_row = db_sites.get(site_id, {})
        sites_data.append({
            "site_id": site_id,
            "name": cfg.get("name", site_id),
            "url": cfg.get("url", ""),
            "scraper": cfg.get("scraper", site_id),
            "requires_js": cfg.get("requires_js", False),
            "enabled": db_row.get("enabled", 1 if cfg.get("enabled", True) else 0),
            "last_run_at": db_row.get("last_run_at"),
            "last_run_status": db_row.get("last_run_status"),
            "consecutive_errors": db_row.get("consecutive_errors", 0),
        })

    return render_template("sites.html", sites=sites_data)
