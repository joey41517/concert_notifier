"""Flask application factory"""
import logging
from flask import Flask

from . import database as db
from .scheduler import init_scheduler, shutdown_scheduler
from .notifier import run_all_sites


def create_app(config: dict) -> Flask:
    app = Flask(
        __name__,
        template_folder="../templates",
        static_folder="../static",
    )
    app.secret_key = "concert-notifier-secret-key-change-me"

    # Logging
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    # DB init
    db.init_db()

    # Register routes
    from .routes.dashboard import bp as dashboard_bp
    from .routes.sites import bp as sites_bp
    from .routes.events import bp as events_bp
    from .routes.api import bp as api_bp

    app.register_blueprint(dashboard_bp)
    app.register_blueprint(sites_bp)
    app.register_blueprint(events_bp)
    app.register_blueprint(api_bp)

    # Store config on app
    app.config["CONCERT_CONFIG"] = config

    # Start scheduler
    init_scheduler(config, run_all_sites)

    # Teardown
    import atexit
    atexit.register(shutdown_scheduler)

    return app
