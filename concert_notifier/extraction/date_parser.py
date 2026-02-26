"""Chinese date parsing with ROC (民國) year conversion"""
import re
import logging
from datetime import datetime
from typing import Optional

import dateparser

logger = logging.getLogger(__name__)

# ROC year offset: ROC year + 1911 = AD year
ROC_OFFSET = 1911

# Patterns for ROC dates: 114年3月15日, 民國114年...
_ROC_PATTERN = re.compile(
    r"(?:民國\s*)?(\d{2,3})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日"
    r"(?:\s*[（(]?([一二三四五六日])[\s週周]?[）)]?)?"
    r"(?:\s*(\d{1,2})[：:．.](\d{2}))?"
)

# Patterns like 3/15, 2025/3/15
_SLASH_PATTERN = re.compile(r"(\d{4})[/\-](\d{1,2})[/\-](\d{1,2})")


def parse_roc_year(text: str) -> str:
    """Convert ROC year (民國) to AD year in the text."""
    def replace_roc(m: re.Match) -> str:
        roc_year = int(m.group(1))
        if roc_year < 130:  # Sanity: ROC year shouldn't exceed ~130 for near future
            ad_year = roc_year + ROC_OFFSET
        else:
            ad_year = roc_year  # Already AD year
        month = m.group(2)
        day = m.group(3)
        hour = m.group(5) or ""
        minute = m.group(6) or ""
        time_str = f" {hour}:{minute}" if hour else ""
        return f"{ad_year}年{month}月{day}日{time_str}"

    return _ROC_PATTERN.sub(replace_roc, text)


def parse_ticket_date(raw: str) -> Optional[datetime]:
    """
    Parse a raw date string (possibly ROC year, Chinese) to a datetime.
    Returns None if parsing fails.
    """
    if not raw or not raw.strip():
        return None

    text = raw.strip()

    # Step 1: Convert ROC year to AD
    converted = parse_roc_year(text)
    if converted != text:
        logger.debug("ROC conversion: %r → %r", text, converted)
        text = converted

    # Step 2: Try dateparser with Chinese settings
    dt = _try_dateparser(text)
    if dt:
        return dt

    # Step 3: Try slash pattern (e.g., 2025/3/15)
    m = _SLASH_PATTERN.search(text)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass

    # Step 4: Try Chinese numeric pattern with AD year directly
    # e.g. "2025年3月15日"
    ad_pattern = re.search(r"(20\d{2})年(\d{1,2})月(\d{1,2})日", text)
    if ad_pattern:
        try:
            return datetime(
                int(ad_pattern.group(1)),
                int(ad_pattern.group(2)),
                int(ad_pattern.group(3)),
            )
        except ValueError:
            pass

    logger.warning("[date_parser] Failed to parse: %r (converted: %r)", raw, converted)
    return None


def _try_dateparser(text: str) -> Optional[datetime]:
    try:
        dt = dateparser.parse(
            text,
            languages=["zh"],
            settings={
                "PREFER_DAY_OF_MONTH": "first",
                "PREFER_DATES_FROM": "future",
                "RETURN_AS_TIMEZONE_AWARE": False,
                "DATE_ORDER": "YMD",
            },
        )
        if dt and dt.year >= 2024:
            return dt
    except Exception as e:
        logger.debug("[date_parser] dateparser error: %s", e)
    return None
