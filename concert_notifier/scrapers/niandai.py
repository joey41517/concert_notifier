"""年代售票 (ticket.com.tw) scraper — Playwright (JS-rendered utiki platform)"""
import logging
from .base import BaseScraper

logger = logging.getLogger(__name__)

BASE_URL = "https://ticket.com.tw"
DEFAULT_URL = "https://ticket.com.tw/application/UTK01/UTK0101_06.aspx?TYPE=1&CATEGORY=205"


class NiandaiScraper(BaseScraper):
    def scrape(self) -> list[dict]:
        from playwright.sync_api import sync_playwright

        url = self.site_cfg.get("url", DEFAULT_URL)
        blocks = []

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(user_agent=self.user_agent)
            page = context.new_page()
            try:
                page.goto(url, timeout=self.timeout * 1000, wait_until="load")
                # Wait for JS to render the event list from ASP.NET ViewState
                try:
                    page.wait_for_selector(
                        "ul li a, .listItem, .list-item, [class*='listWrap'] li, table tr",
                        timeout=12000,
                    )
                except Exception:
                    logger.warning("[niandai] Selector timeout, using fixed wait")
                    page.wait_for_timeout(6000)

                max_chars = self.cfg.get("claude", {}).get("max_html_chars", 8000)

                # Use page.evaluate() to extract links from the live DOM —
                # page.content() + BeautifulSoup misses ViewState-rendered elements
                items = page.evaluate("""
                    () => Array.from(document.querySelectorAll('a[href]'))
                        .filter(a => a.href.includes('UTK0201_') || a.href.includes('PRODUCT_ID='))
                        .map(a => {
                            const p = a.closest('li, tr, div, article') || a.parentElement;
                            return {
                                href: a.href,
                                text: (a.innerText || a.textContent || '').trim().slice(0, 120),
                                html: p ? p.innerHTML.slice(0, 3000) : a.outerHTML
                            };
                        })
                """)

                _SKIP_KEYWORDS = [
                    "supported by", "贊助", "版權所有", "copyright",
                    "網路購票", "購票方式", "客服\u670d", "隱私權", "登入", "會員",
                ]

                def is_noise(text: str) -> bool:
                    t = text.lower()
                    return any(k in t for k in _SKIP_KEYWORDS)

                seen_urls: set[str] = set()
                for item in items:
                    href = item.get("href", "")
                    title = item.get("text", "")
                    html = item.get("html", "")
                    if not href or href in seen_urls:
                        continue
                    if len(title) < 4 or is_noise(title):
                        continue
                    seen_urls.add(href)
                    blocks.append({"url": href, "title": title, "html": html[:max_chars]})

            finally:
                browser.close()

        logger.info("[niandai] Parsed %d blocks", len(blocks))
        return blocks
