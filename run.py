"""Entry point: python run.py"""
import sys
import os

# Ensure project root is on path
sys.path.insert(0, os.path.dirname(__file__))

from concert_notifier.app import create_app
from concert_notifier.config_loader import load_config

if __name__ == "__main__":
    config = load_config()
    app = create_app(config)

    host = config["app"]["host"]
    port = config["app"]["port"]
    debug = config["app"].get("debug", False)

    print(f"Starting Concert Notifier on http://{host}:{port}")
    app.run(host=host, port=port, debug=debug, use_reloader=False)
