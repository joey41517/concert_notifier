"""Core pipeline orchestrator"""
import logging
import time
from datetime import datetime, timezone
from typing import Optional

from . import database as db
from .config_loader import load_config
from .scrapers import get_scraper
from .extraction.rule_extractor import RuleExtractor
from .extraction.date_parser import parse_ticket_date
from . import calendar_client
from . import artist_filter as af

logger = logging.getLogger(__name__)


_UNSET = object()  # sentinel: artist_list not yet loaded for this run


def run_single_site(site_id: str, artist_list=_UNSET) -> dict:
    """
    Run the full pipeline for one site.
    artist_list:
      _UNSET  → load from config (default for single-site runs)
      None    → artist filter disabled; all events pass through
      []      → filter enabled but empty; all events are blocked
      [...]   → filter enabled; match against list
    """
    config = load_config()
    site_cfg = config["sites"].get(site_id)
    if not site_cfg:
        return {"error": f"Unknown site: {site_id}"}

    db.ensure_site(site_id, enabled=site_cfg.get("enabled", True))

    # Load artist list if not provided (single-site run)
    if artist_list is _UNSET:
        artist_list = _load_artist_list(config)

    start_ms = int(time.monotonic() * 1000)
    events_found = 0
    events_new = 0
    events_skipped_artist = 0
    events_calendar = 0
    run_error = None

    extractor = RuleExtractor(config)
    cal_cfg = config.get("calendar", {})
    calendar_id = cal_cfg.get("calendar_id", "primary")
    timezone_str = cal_cfg.get("timezone", "Asia/Taipei")
    reminders = cal_cfg.get("reminders", None)

    try:
        scraper = get_scraper(site_id, site_cfg, config)
        raw_blocks = scraper.scrape()
        events_found = len(raw_blocks)
        logger.info("[%s] Scraped %d blocks", site_id, events_found)

        for block in raw_blocks:
            try:
                skipped_artist = _process_block(
                    block, site_id, extractor,
                    calendar_id, timezone_str, reminders,
                    artist_list=artist_list,
                )
                if skipped_artist:
                    events_skipped_artist += 1
                else:
                    events_new += 1
                    if block.get("_calendar_created"):
                        events_calendar += 1
            except _SkipEvent:
                pass
            except Exception as e:
                logger.warning("[%s] Block processing error: %s", site_id, e, exc_info=True)

        db.update_site_run(site_id, "ok", success=True)
        status = "ok"

    except Exception as e:
        run_error = str(e)
        logger.error("[%s] Site scrape failed: %s", site_id, e, exc_info=True)
        db.update_site_run(site_id, "error", success=False)
        status = "error"

    duration_ms = int(time.monotonic() * 1000) - start_ms
    db.log_scrape(
        site_id=site_id,
        status=status,
        events_found=events_found,
        events_new=events_new,
        events_calendar=events_calendar,
        error_message=run_error,
        duration_ms=duration_ms,
    )

    return {
        "site_id": site_id,
        "status": status,
        "events_found": events_found,
        "events_new": events_new,
        "events_skipped_artist": events_skipped_artist,
        "events_calendar": events_calendar,
        "error": run_error,
        "duration_ms": duration_ms,
    }


class _SkipEvent(Exception):
    pass


def _process_block(block: dict, site_id: str, extractor: "RuleExtractor",
                   calendar_id: str, timezone_str: str, reminders: Optional[list],
                   artist_list: Optional[list]) -> bool:
    """
    Process one scraped block through the full pipeline.
    Returns True if skipped due to artist filter, False otherwise.
    Raises _SkipEvent for other skip reasons.

    artist_list semantics:
      None  → filter disabled, let through
      []    → filter enabled but no artists loaded, block everything
      [...] → filter enabled, match against list
    """
    event_url = block.get("url")
    raw_html = block.get("html", "")

    dedup_key = db.make_dedup_key(site_id, event_url, block.get("title"))

    # Already processed successfully → skip quietly
    existing = db.get_event_by_dedup(dedup_key)
    if existing and existing["status"] == "calendar_created":
        raise _SkipEvent("already calendar_created")

    # Rule-based extraction
    extracted = extractor.extract(raw_html, site_id=site_id, event_url=event_url,
                                  title=block.get("title", ""))

    title = extracted.get("title") or block.get("title", "Unknown")
    artist = extracted.get("artist")
    venue = extracted.get("venue")
    ticket_sale_date_raw = extracted.get("ticket_sale_date_raw")
    event_date_raw = extracted.get("event_date_raw")

    # ── Artist filter ──────────────────────────────────────────────────────────
    # None = filter disabled (pass through); [] = filter on but empty (block all)
    if artist_list is not None:
        if not artist_list:
            logger.debug("[%s] Skipped (artist list empty/not loaded): %s", site_id, title)
            db.upsert_event(
                dedup_key=dedup_key, site_id=site_id, event_url=event_url,
                title=title, artist=artist, venue=venue,
                status="skipped", skip_reason="artist list empty",
                raw_html_snippet=raw_html[:500],
            )
            return True   # skipped: no artists loaded
        matched, matched_name = af.match_event(title, artist, artist_list)
        if not matched:
            db.upsert_event(
                dedup_key=dedup_key, site_id=site_id, event_url=event_url,
                title=title, artist=artist, venue=venue,
                status="skipped", skip_reason="artist not in watchlist",
                raw_html_snippet=raw_html[:500],
            )
            logger.debug("[%s] Skipped (not in watchlist): %s", site_id, title)
            return True   # skipped by artist filter
        logger.info("[%s] Artist match '%s' for: %s", site_id, matched_name, title)

    # ── Date check ─────────────────────────────────────────────────────────────
    if not ticket_sale_date_raw:
        db.upsert_event(
            dedup_key=dedup_key, site_id=site_id, event_url=event_url,
            title=title, artist=artist, venue=venue,
            status="skipped", skip_reason="no ticket_sale_date",
            raw_html_snippet=raw_html[:500],
        )
        raise _SkipEvent("no ticket_sale_date")

    ticket_sale_dt = parse_ticket_date(ticket_sale_date_raw)
    event_date_str = None
    if event_date_raw:
        try:
            ed = parse_ticket_date(event_date_raw)
            event_date_str = ed.strftime("%Y-%m-%d") if ed else event_date_raw
        except Exception:
            event_date_str = event_date_raw

    if not ticket_sale_dt:
        db.upsert_event(
            dedup_key=dedup_key, site_id=site_id, event_url=event_url,
            title=title, artist=artist, venue=venue,
            status="skipped", skip_reason=f"unparseable date: {ticket_sale_date_raw}",
            raw_html_snippet=raw_html[:500],
        )
        raise _SkipEvent(f"unparseable date: {ticket_sale_date_raw}")

    now = datetime.now(timezone.utc)
    if ticket_sale_dt.replace(tzinfo=timezone.utc) < now:
        db.upsert_event(
            dedup_key=dedup_key, site_id=site_id, event_url=event_url,
            title=title, artist=artist, venue=venue,
            ticket_sale_date=ticket_sale_dt.strftime("%Y-%m-%d"),
            event_date=event_date_str,
            status="skipped", skip_reason="ticket_sale_date in past",
            raw_html_snippet=raw_html[:500],
        )
        raise _SkipEvent("ticket_sale_date in past")

    # ── Google Calendar ────────────────────────────────────────────────────────
    cal_event_id = None
    cal_status = "detected"
    cal_error = None
    cal_created_at = None

    try:
        cal_event_id = calendar_client.create_concert_event(
            title=title,
            ticket_sale_date=ticket_sale_dt,
            artist=artist,
            venue=venue,
            event_date=event_date_str,
            event_url=event_url,
            reminders=reminders,
            calendar_id=calendar_id,
            timezone_str=timezone_str,
        )
        cal_status = "calendar_created"
        cal_created_at = db.now_iso()
        logger.info("[%s] Calendar event created: %s (%s)", site_id, title, cal_event_id)
        block["_calendar_created"] = True
    except Exception as e:
        cal_status = "calendar_failed"
        cal_error = str(e)
        logger.warning("[%s] Calendar creation failed for %s: %s", site_id, title, e)

    db.upsert_event(
        dedup_key=dedup_key, site_id=site_id, event_url=event_url,
        title=title, artist=artist, venue=venue,
        ticket_sale_date=ticket_sale_dt.strftime("%Y-%m-%d"),
        event_date=event_date_str,
        status=cal_status,
        raw_html_snippet=raw_html[:500],
        error_message=cal_error,
        calendar_event_id=cal_event_id,
        calendar_created_at=cal_created_at,
    )
    return False


def _load_artist_list(config: dict) -> Optional[list]:
    """
    Returns:
      None  → artist_filter disabled; caller should let all events through
      []    → filter enabled but failed to load; caller should block all events
      [...] → filter enabled with artists; caller should match normally
    """
    af_cfg = config.get("artist_filter", {})
    if not af_cfg.get("enabled", True):
        return None  # filter disabled
    source = af_cfg.get("source", "youtube")
    ttl = af_cfg.get("cache_ttl_hours", 24)
    spotify_cfg = af_cfg.get("spotify", {})
    artists = af.get_artist_list(
        playlist_ids=af_cfg.get("playlist_ids", []),
        ttl_hours=ttl,
        source=source,
        spotify_client_id=spotify_cfg.get("client_id", ""),
        spotify_client_secret=spotify_cfg.get("client_secret", ""),
        spotify_playlist_ids=spotify_cfg.get("playlist_ids", []),
    )
    if not artists:
        logger.warning("[artist_filter] Artist list is empty (source=%s) — all events will be blocked", source)
    else:
        logger.info("[artist_filter] Loaded %d artists from watchlist (source=%s)", len(artists), source)
    return artists


def run_all_sites() -> list[dict]:
    """Run pipeline for all enabled sites. Loads artist list once."""
    config = load_config()
    artist_list = _load_artist_list(config)

    results = []
    for site_id, site_cfg in config["sites"].items():
        if not site_cfg.get("enabled", True):
            logger.info("Skipping disabled site: %s", site_id)
            continue
        result = run_single_site(site_id, artist_list=artist_list)
        results.append(result)
    return results
