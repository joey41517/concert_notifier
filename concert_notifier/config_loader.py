"""Load and validate config.yaml"""
import os
import yaml
from pathlib import Path


_CONFIG_PATH = Path(__file__).parent.parent / "config.yaml"
_config_cache: dict | None = None


def load_config(path: str | Path | None = None) -> dict:
    global _config_cache
    if _config_cache is not None:
        return _config_cache

    config_path = Path(path) if path else _CONFIG_PATH
    with open(config_path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)

    _config_cache = config
    return config


def reload_config(path: str | Path | None = None) -> dict:
    global _config_cache
    _config_cache = None
    return load_config(path)
