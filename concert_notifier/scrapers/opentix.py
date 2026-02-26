"""OPENTIX scraper — Playwright (React SPA)"""
import logging
from .base import BaseScraper

logger = logging.getLogger(__name__)

OPENTIX_URL = "https://www.opentix.life/search/%20/ABOUT_TO_BEGIN?category=%E9%9F%B3%E6%A8%82-%E6%B5%81%E8%A1%8C%E9%9F%B3%E6%A8%82&type=programs"
BASE_URL = "https://www.opentix.life"


class OpenTIXScraper(BaseScraper):
    def scrape(self) -> list[dict]:
        from playwright.sync_api import sync_playwright

        url = self.site_cfg.get("url", OPENTIX_URL)
        blocks = []

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(user_agent=self.user_agent)
            page = context.new_page()
            try:
                # React SPA: wait for load then let React hydrate
                page.goto(url, timeout=self.timeout * 1000, wait_until="load")
                try:
                    page.wait_for_selector(
                        "a[href*='/program/'], [class*='EventCard'], [class*='event-card'], article",
                        timeout=15000,
                    )
                except Exception:
                    logger.warning("[opentix] Selector timeout, using fixed wait")
                    page.wait_for_timeout(6000)

                max_chars = self.cfg.get("claude", {}).get("max_html_chars", 8000)

                # Use page.evaluate() to extract program links from live React DOM
                items = page.evaluate("""
                    () => Array.from(document.querySelectorAll('a[href]'))
                        .filter(a => a.href.includes('/program/') || a.href.includes('/show/') || a.href.includes('/event/'))
                        .map(a => {
                            const p = a.closest('article, li, [class*="Card"], [class*="card"], [class*="item"]') || a.parentElement;
                            return {
                                href: a.href,
                                text: (a.innerText || a.textContent || '').trim().slice(0, 120),
                                html: p ? p.innerHTML.slice(0, 3000) : a.outerHTML
                            };
                        })
                """)

                seen_urls: set[str] = set()
                for item in items:
                    href = item.get("href", "")
                    title = item.get("text", "")
                    html = item.get("html", "")
                    if not href or href in seen_urls:
                        continue
                    if len(title) < 3:
                        continue
                    seen_urls.add(href)
                    blocks.append({"url": href, "title": title, "html": html[:max_chars]})

            finally:
                browser.close()

        logger.info("[opentix] Parsed %d blocks", len(blocks))
        return blocks
