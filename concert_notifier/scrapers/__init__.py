"""Scraper registry / factory"""
from .base import BaseScraper


def get_scraper(site_id: str, site_cfg: dict, global_cfg: dict) -> BaseScraper:
    scraper_name = site_cfg.get("scraper", site_id)

    if scraper_name == "kktix":
        from .kktix import KKTIXScraper
        return KKTIXScraper(site_id, site_cfg, global_cfg)
    elif scraper_name == "ibon":
        from .ibon import IBonScraper
        return IBonScraper(site_id, site_cfg, global_cfg)
    elif scraper_name == "opentix":
        from .opentix import OpenTIXScraper
        return OpenTIXScraper(site_id, site_cfg, global_cfg)
    elif scraper_name == "kham":
        from .kham import KHAMScraper
        return KHAMScraper(site_id, site_cfg, global_cfg)
    elif scraper_name == "niandai":
        from .niandai import NiandaiScraper
        return NiandaiScraper(site_id, site_cfg, global_cfg)
    elif scraper_name == "tixcraft":
        from .tixcraft import TixcraftScraper
        return TixcraftScraper(site_id, site_cfg, global_cfg)
    else:
        raise ValueError(f"Unknown scraper: {scraper_name}")
