"""REST API endpoints"""
import threading
import requests as _requests
from flask import Blueprint, jsonify, request, current_app, redirect, url_for
from .. import database as db
from .. import calendar_client
from .. import artist_filter as af
from ..scheduler import get_next_run_time
from ..notifier import run_single_site, run_all_sites
from ..scrapers import get_scraper

bp = Blueprint("api", __name__)

_run_lock = threading.Lock()
_last_run_result: list | None = None


@bp.route("/api/status")
def status():
    is_authorized = False
    try:
        is_authorized = calendar_client.is_authorized()
    except Exception:
        pass

    return jsonify({
        "authorized": is_authorized,
        "next_run": get_next_run_time(),
        "db_path": str(db.get_db_path()),
    })


@bp.route("/api/run-now", methods=["POST"])
def run_now():
    site_id = request.json.get("site_id") if request.is_json else None

    def _run():
        global _last_run_result
        if site_id:
            _last_run_result = [run_single_site(site_id)]
        else:
            _last_run_result = run_all_sites()

    if _run_lock.locked():
        return jsonify({"status": "already_running"}), 409

    t = threading.Thread(target=_run, daemon=True, name="manual-run")
    t.start()
    return jsonify({"status": "started", "site_id": site_id})


@bp.route("/api/run-status")
def run_status():
    return jsonify({
        "running": _run_lock.locked(),
        "last_result": _last_run_result,
    })


@bp.route("/api/sites/<site_id>/toggle", methods=["POST"])
def toggle_site(site_id: str):
    data = request.json or {}
    enabled = bool(data.get("enabled", True))
    db.ensure_site(site_id)
    db.set_site_enabled(site_id, enabled)
    return jsonify({"site_id": site_id, "enabled": enabled})


@bp.route("/api/events/<int:event_id>/retry", methods=["POST"])
def retry_event(event_id: int):
    """Retry calendar creation for a failed event."""
    with db.get_conn() as conn:
        row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
    if not row:
        return jsonify({"error": "not found"}), 404

    row = dict(row)
    config = current_app.config["CONCERT_CONFIG"]
    cal_cfg = config.get("calendar", {})

    try:
        from ..extraction.date_parser import parse_ticket_date
        tsd = parse_ticket_date(row["ticket_sale_date"] or "")
        if not tsd:
            return jsonify({"error": "Cannot parse ticket_sale_date"}), 400

        cal_event_id = calendar_client.create_concert_event(
            title=row["title"] or "Unknown",
            ticket_sale_date=tsd,
            artist=row.get("artist"),
            venue=row.get("venue"),
            event_date=row.get("event_date"),
            event_url=row.get("event_url"),
            reminders=cal_cfg.get("reminders"),
            calendar_id=cal_cfg.get("calendar_id", "primary"),
            timezone_str=cal_cfg.get("timezone", "Asia/Taipei"),
        )
        db.upsert_event(
            dedup_key=row["dedup_key"],
            site_id=row["site_id"],
            status="calendar_created",
            calendar_event_id=cal_event_id,
            calendar_created_at=db.now_iso(),
            error_message=None,
        )
        return jsonify({"status": "calendar_created", "calendar_event_id": cal_event_id})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@bp.route("/api/artists")
def artists():
    return jsonify(af.get_cache_info())


@bp.route("/api/refresh-artists", methods=["POST"])
def refresh_artists():
    config = current_app.config["CONCERT_CONFIG"]
    af_cfg = config.get("artist_filter", {})
    source = af_cfg.get("source", "youtube")
    ttl = af_cfg.get("cache_ttl_hours", 24)
    spotify_cfg = af_cfg.get("spotify", {})
    try:
        artists = af.get_artist_list(
            playlist_ids=af_cfg.get("playlist_ids", []),
            ttl_hours=ttl,
            force_refresh=True,
            source=source,
            spotify_client_id=spotify_cfg.get("client_id", ""),
            spotify_client_secret=spotify_cfg.get("client_secret", ""),
            spotify_playlist_ids=spotify_cfg.get("playlist_ids", []),
        )
        return jsonify({"status": "ok", "count": len(artists), "source": source})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@bp.route("/api/debug-scrape/<site_id>")
def debug_scrape(site_id: str):
    """Run scraper and return parsed blocks + raw HTML preview for debugging."""
    config = current_app.config["CONCERT_CONFIG"]
    site_cfg = config["sites"].get(site_id)
    if not site_cfg:
        return jsonify({"error": f"Unknown site: {site_id}"}), 404
    try:
        scraper = get_scraper(site_id, site_cfg, config)
        url = site_cfg.get("url", "")
        raw_html_preview = None

        if not site_cfg.get("requires_js"):
            try:
                r = _requests.get(url, headers=scraper._headers(), timeout=15)
                raw_html_preview = r.text[:4000]
            except Exception as e:
                raw_html_preview = f"[fetch error: {e}]"
        else:
            # Playwright: fetch rendered HTML for inspection (body only, skip <head> scripts)
            try:
                from playwright.sync_api import sync_playwright
                with sync_playwright() as p:
                    browser = p.chromium.launch(headless=True)
                    context = browser.new_context(user_agent=scraper.user_agent)
                    page = context.new_page()
                    page.goto(url, timeout=30000, wait_until="load")
                    page.wait_for_timeout(6000)
                    # Return body innerHTML + all hrefs found
                    body_html = page.evaluate("document.body ? document.body.innerHTML : document.documentElement.innerHTML")
                    all_links = page.evaluate("""
                        Array.from(document.querySelectorAll('a[href]'))
                            .map(a => ({href: a.href, text: a.innerText.trim().slice(0,60)}))
                            .filter(x => x.text.length > 1)
                            .slice(0, 40)
                    """)
                    raw_html_preview = {
                        "body_preview": (body_html or "")[:5000],
                        "links": all_links,
                    }
                    browser.close()
            except Exception as e:
                raw_html_preview = f"[playwright error: {e}]"

        blocks = scraper.scrape()
        return jsonify({
            "site_id": site_id,
            "blocks_found": len(blocks),
            "blocks": [{"url": b.get("url"), "title": b.get("title"), "html_len": len(b.get("html",""))} for b in blocks[:5]],
            "raw_html_preview": raw_html_preview,
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@bp.route("/auth/google")
def auth_google():
    """Trigger Google OAuth2 flow."""
    try:
        calendar_client.authorize_interactive()
        return redirect(url_for("dashboard.index") + "?auth=ok")
    except FileNotFoundError as e:
        return str(e), 400
    except Exception as e:
        return f"OAuth2 error: {e}", 500
