"""拓元售票 (tixcraft.com) scraper — Playwright (JS-rendered)"""
import logging
from .base import BaseScraper

logger = logging.getLogger(__name__)

TIXCRAFT_URL = "https://tixcraft.com/activity"
BASE_URL = "https://tixcraft.com"


class TixcraftScraper(BaseScraper):
    def scrape(self) -> list[dict]:
        from playwright.sync_api import sync_playwright

        url = self.site_cfg.get("url", TIXCRAFT_URL)
        blocks = []

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(user_agent=self.user_agent)
            page = context.new_page()
            try:
                page.goto(url, timeout=self.timeout * 1000, wait_until="load")
                try:
                    page.wait_for_selector(
                        "a[href*='/activity/detail'], .activity-item, .event-card, li.col",
                        timeout=12000,
                    )
                except Exception:
                    logger.warning("[tixcraft] Selector timeout, using fixed wait")
                    page.wait_for_timeout(5000)

                max_chars = self.cfg.get("claude", {}).get("max_html_chars", 8000)

                # Use page.evaluate() to extract activity links directly from live DOM
                items = page.evaluate("""
                    () => Array.from(document.querySelectorAll('a[href]'))
                        .filter(a => a.href.includes('/activity/detail'))
                        .map(a => {
                            const p = a.closest('li, article, div.card, [class*="activity"], [class*="event"]') || a.parentElement;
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

        logger.info("[tixcraft] Parsed %d blocks", len(blocks))
        return blocks
