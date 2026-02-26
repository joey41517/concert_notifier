"""Base scraper ABC and RawEventBlock definition"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class RawEventBlock:
    """Raw data scraped from one event listing."""
    url: Optional[str] = None
    title: Optional[str] = None
    html: str = ""
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "url": self.url,
            "title": self.title,
            "html": self.html,
            **self.extra,
        }


class BaseScraper(ABC):
    def __init__(self, site_id: str, site_cfg: dict, global_cfg: dict):
        self.site_id = site_id
        self.site_cfg = site_cfg
        self.cfg = global_cfg
        self.timeout = global_cfg.get("scraping", {}).get("request_timeout_seconds", 30)
        self.user_agent = global_cfg.get("scraping", {}).get("user_agent", "Mozilla/5.0")

    @abstractmethod
    def scrape(self) -> list[dict]:
        """Return list of raw block dicts (url, title, html, ...)."""
        ...

    def _headers(self) -> dict:
        return {
            "User-Agent": self.user_agent,
            "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
        }
