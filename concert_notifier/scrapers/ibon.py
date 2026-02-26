"""ibon 售票 scraper — Playwright (Angular SPA)"""
import logging
from .base import BaseScraper

logger = logging.getLogger(__name__)

IBON_URL = "https://ticket.ibon.com.tw/Home/MoreResult?inATAPWebType=entertainment&inATAPID=96"
BASE_URL = "https://ticket.ibon.com.tw"

# Navigation / utility paths to exclude from results
_SKIP_PATHS = [
    "/Home/Index", "/Home/Login", "/Home/Register", "/Home/MoreResult",
    "/Home/Cart", "/Home/Member", "/Home/Search",
    "javascript:", "mailto:", "#",
]


class IBonScraper(BaseScraper):
    def scrape(self) -> list[dict]:
        from playwright.sync_api import sync_playwright

        url = self.site_cfg.get("url", IBON_URL)
        blocks = []

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(user_agent=self.user_agent)
            page = context.new_page()
            try:
                page.goto(url, timeout=self.timeout * 1000, wait_until="load")
                try:
                    page.wait_for_selector(
                        "a[href*='MoreDetail'], a[href*='/product/'], [class*='event'], [class*='card']",
                        timeout=12000,
                    )
                except Exception:
                    logger.warning("[ibon] Selector timeout, using fixed wait")
                    page.wait_for_timeout(6000)

                max_chars = self.cfg.get("claude", {}).get("max_html_chars", 8000)

                # Use page.evaluate() to extract event links from live DOM
                # ibon event detail URLs typically contain 'MoreDetail' or 'product'
                items = page.evaluate("""
                    () => {
                        const skipPaths = """ + str(_SKIP_PATHS).replace("'", '"') + """;
                        return Array.from(document.querySelectorAll('a[href]'))
                            .filter(a => {
                                const h = a.href;
                                if (!h || h.startsWith('javascript') || h.startsWith('mailto')) return false;
                                // Must be on same domain
                                if (!h.includes('ticket.ibon.com.tw')) return false;
                                // Must not be a known nav path
                                if (skipPaths.some(p => h.includes(p))) return false;
                                // Must look like a detail page (not the listing itself)
                                const path = new URL(h).pathname;
                                return path.length > 10 && !path.endsWith('/');
                            })
                            .map(a => {
                                const p = a.closest('li, article, div[class*="item"], div[class*="card"], div[class*="event"]') || a.parentElement;
                                return {
                                    href: a.href,
                                    text: (a.innerText || a.textContent || '').trim().slice(0, 120),
                                    html: p ? p.innerHTML.slice(0, 3000) : a.outerHTML
                                };
                            });
                    }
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

        logger.info("[ibon] Parsed %d blocks", len(blocks))
        return blocks
