"""Rule-based event data extractor — no external API required.

Strategy:
  1. Strip HTML → plain text
  2. Find dates that appear near "開賣/售票" keywords → ticket_sale_date
  3. Find dates that appear near "演出/表演" keywords → event_date
  4. Fallback: first date found = ticket_sale_date, last date = event_date
  5. Venue: match against known venue list
"""
import re
import logging
from typing import Optional

logger = logging.getLogger(__name__)

# ── Date patterns ──────────────────────────────────────────────────────────────
_ROC_DATE  = r'\d{2,3}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日(?:\s*\d{1,2}\s*[：:]\s*\d{2})?'
_AD_DATE   = r'20\d{2}\s*[年/\-]\s*\d{1,2}\s*[月/\-]\s*\d{1,2}\s*[日]?(?:\s*\d{1,2}\s*[：:]\s*\d{2})?'
_DATE_RE   = re.compile(rf'({_ROC_DATE}|{_AD_DATE})')

# ── Keyword groups ─────────────────────────────────────────────────────────────
_SALE_KEYWORDS = [
    '開賣', '售票開始', '購票開始', '開始販售', '開放購票',
    '售票日', '開賣日', '購票日', '販售日', '起售',
    'on sale', 'sale date', 'sales start',
]
_EVENT_KEYWORDS = [
    '演出日期', '表演日期', '活動日期', '演唱會日期', '場次日期',
    '演出時間', '表演時間', '活動時間', '節目日期', '演出場次',
]

# ── Known venues ───────────────────────────────────────────────────────────────
_KNOWN_VENUES = [
    '國家音樂廳', '國家戲劇院', '國家兩廳院',
    '台北小巨蛋', '臺北小巨蛋',
    '高雄巨蛋', '桃園巨蛋',
    '台中洲際棒球場', '洲際棒球場',
    '南港展覽館', '台北世貿',
    '花博公園', '大安森林公園',
    '台北流行音樂中心', '臺北流行音樂中心', 'TICC',
    'Legacy', 'The Wall', 'Clapper',
    '河岸留言', '女巫店',
    '高雄流行音樂中心', '衛武營',
]

_KHAM_VENUE_HINTS = {
    '音樂廳': '國家音樂廳',
    '戲劇院': '國家戲劇院',
    '演奏廳': '國家演奏廳',
    '實驗劇場': '國家實驗劇場',
}


class RuleExtractor:
    def __init__(self, config: dict):
        pass  # No API key needed

    def extract(self, html: str, site_id: str = "", event_url: str = "",
                title: str = "") -> dict:
        # Plain text
        text = re.sub(r'<[^>]+>', ' ', html)
        text = re.sub(r'&[a-zA-Z]+;', ' ', text)   # HTML entities
        text = re.sub(r'\s+', ' ', text).strip()

        ticket_sale_date_raw = self._find_date_near(text, _SALE_KEYWORDS)
        event_date_raw       = self._find_date_near(text, _EVENT_KEYWORDS)

        # Avoid duplicating the same date in both fields
        if ticket_sale_date_raw and ticket_sale_date_raw == event_date_raw:
            event_date_raw = None

        # Fallback: use all dates found in order
        if not ticket_sale_date_raw:
            unique_dates = list(dict.fromkeys(m.group(0) for m in _DATE_RE.finditer(text)))
            if unique_dates:
                ticket_sale_date_raw = unique_dates[0]
            if not event_date_raw and len(unique_dates) > 1:
                event_date_raw = unique_dates[-1]

        venue = self._extract_venue(text, site_id)
        clean_title = (title.strip() if title else None) or self._extract_title(text)

        confidence = "high" if ticket_sale_date_raw else "low"

        return {
            "title": clean_title,
            "artist": None,
            "venue": venue,
            "ticket_sale_date_raw": ticket_sale_date_raw,
            "event_date_raw": event_date_raw,
            "confidence": confidence,
            "extraction_notes": "rule-based",
        }

    # ── Helpers ────────────────────────────────────────────────────────────────

    def _find_date_near(self, text: str, keywords: list,
                        window: int = 150) -> Optional[str]:
        """Return first date found within `window` chars after any keyword."""
        text_lower = text.lower()
        for kw in keywords:
            idx = text_lower.find(kw.lower())
            if idx == -1:
                continue
            segment = text[idx: idx + window]
            m = _DATE_RE.search(segment)
            if m:
                return m.group(0).strip()
        return None

    def _extract_venue(self, text: str, site_id: str) -> Optional[str]:
        for venue in _KNOWN_VENUES:
            if venue in text:
                return venue
        if site_id == 'kham':
            for hint, full_name in _KHAM_VENUE_HINTS.items():
                if hint in text:
                    return full_name
        return None

    def _extract_title(self, text: str) -> Optional[str]:
        """Best-effort: first non-trivial pipe/newline segment."""
        parts = [p.strip() for p in re.split(r'[|\n／]', text) if len(p.strip()) > 4]
        return parts[0][:80] if parts else None
