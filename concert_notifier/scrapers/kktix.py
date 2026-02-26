"""KKTIX scraper — tries requests first, falls back to Playwright on 403"""
import logging
import requests
from bs4 import BeautifulSoup

from .base import BaseScraper

logger = logging.getLogger(__name__)

KKTIX_BASE = "https://kktix.com"
KKTIX_EVENTS_URL = "https://kktix.com/events"


class KKTIXScraper(BaseScraper):
    def scrape(self) -> list[dict]:
        url = self.site_cfg.get("url", KKTIX_EVENTS_URL)
        try:
            html = self._fetch_requests(url)
            if html:
                blocks = self._parse(html, url)
                if blocks:
                    return blocks
                logger.warning("[kktix] requests succeeded but 0 blocks parsed, trying Playwright")
        except Exception as e:
            logger.warning("[kktix] requests failed (%s), trying Playwright", e)

        return self._fetch_playwright(url)

    def _fetch_requests(self, url: str) -> str:
        resp = requests.get(url, headers=self._headers(), timeout=self.timeout)
        if resp.status_code == 403:
            raise RuntimeError("HTTP 403 from KKTIX")
        resp.raise_for_status()
        return resp.text

    def _fetch_playwright(self, url: str) -> list[dict]:
        from playwright.sync_api import sync_playwright
        blocks = []
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(user_agent=self.user_agent)
            try:
                page.goto(url, timeout=self.timeout * 1000, wait_until="load")
                # Wait for event cards to appear
                try:
                    page.wait_for_selector("a[href*='/events/']", timeout=10000)
                except Exception:
                    page.wait_for_timeout(5000)
                html = page.content()
                blocks = self._parse(html, url)
            finally:
                browser.close()
        return blocks

    def _parse(self, html: str, base_url: str) -> list[dict]:
        import re
        soup = BeautifulSoup(html, "lxml")
        blocks = []
        seen_urls = set()
        max_chars = self.cfg.get("claude", {}).get("max_html_chars", 8000)

        # Strategy 1: named card components
        cards = soup.select("li.event-list-item, div.event-list-cell, article.event-card, [class*='EventCard'], [class*='event-item']")

        # Strategy 2: all links to /events/<slug> (KKTIX event detail URLs)
        if not cards:
            event_links = soup.select("a[href*='/events/']")
            # Deduplicate by href and filter out the listing page itself
            for a in event_links:
                href = a.get("href", "")
                if not href.startswith("http"):
                    href = KKTIX_BASE + href
                # Must be an event detail (has slug after /events/)
                if not re.search(r"/events/[^/?#]+", href):
                    continue
                if href in seen_urls or href == base_url:
                    continue
                seen_urls.add(href)
                title = a.get_text(strip=True) or ""
                # Walk up to grab parent card context (up to 3 levels)
                parent = a.parent
                for _ in range(3):
                    if parent and len(str(parent)) < max_chars:
                        break
                    parent = parent.parent if parent else a
                card_html = str(parent or a)[:max_chars]
                if len(card_html) > 80:
                    blocks.append({"url": href, "title": title, "html": card_html})
                if len(blocks) >= 30:
                    break
            logger.info("[kktix] Parsed %d event blocks (link strategy)", len(blocks))
            return blocks

        for card in cards[:30]:
            link = card.find("a", href=True) if card.name != "a" else card
            if not link:
                continue
            href = link.get("href", "")
            if not href.startswith("http"):
                href = KKTIX_BASE + href
            if href in seen_urls:
                continue
            seen_urls.add(href)

            title_el = card.find(class_=lambda c: c and "name" in c.lower()) if card.name != "a" else card
            title = (title_el.get_text(strip=True) if title_el else link.get_text(strip=True) or "")

            card_html = str(card)
            if len(card_html) > 100:
                blocks.append({"url": href, "title": title, "html": card_html[:max_chars]})

        logger.info("[kktix] Parsed %d event blocks", len(blocks))
        return blocks
