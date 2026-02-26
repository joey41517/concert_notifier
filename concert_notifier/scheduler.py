"""APScheduler background scheduler"""
import logging
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

logger = logging.getLogger(__name__)

_scheduler: BackgroundScheduler | None = None


def get_scheduler() -> BackgroundScheduler:
    global _scheduler
    if _scheduler is None:
        _scheduler = BackgroundScheduler(timezone="Asia/Taipei")
    return _scheduler


def init_scheduler(config: dict, notifier_fn):
    """Initialize and start the background scheduler."""
    interval_minutes = config["scheduler"].get("check_interval_minutes", 60)
    run_on_startup = config["scheduler"].get("run_on_startup", True)

    scheduler = get_scheduler()

    # Remove existing job if present
    if scheduler.get_job("scrape_all"):
        scheduler.remove_job("scrape_all")

    scheduler.add_job(
        func=notifier_fn,
        trigger=IntervalTrigger(minutes=interval_minutes),
        id="scrape_all",
        name="Scrape all concert sites",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    if not scheduler.running:
        scheduler.start()
        logger.info("Scheduler started (interval=%d min)", interval_minutes)

    if run_on_startup:
        import threading
        t = threading.Thread(target=notifier_fn, daemon=True, name="startup-scrape")
        t.start()
        logger.info("Startup scrape triggered in background")


def shutdown_scheduler():
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def get_next_run_time() -> str | None:
    scheduler = get_scheduler()
    job = scheduler.get_job("scrape_all")
    if job and job.next_run_time:
        return job.next_run_time.isoformat()
    return None
