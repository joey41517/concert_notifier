"""
Fetch artist names from YouTube Music.
Results are cached in data/artist_cache.json and refreshed every cache_ttl_hours.

ytmusic mode:
  - Uses ytmusicapi to call YouTube Music internal API
  - Reads track.artists[].name directly — clean, no title parsing
  - No authentication needed for public playlists

Matching logic:
  - Event matches if ANY artist token appears as substring in event title or artist field
  - Case-insensitive; also strips spaces for CJK names
"""
import json
import logging
import re
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

CACHE_PATH = Path(__file__).parent.parent / "data" / "artist_cache.json"

# Patterns that look like "Artist - Song Title" or "Artist《Song》"
_TITLE_SEP_RE = re.compile(r'^(.+?)\s*[-–—《「【\(]\s*.+')


def _normalize(name: str) -> str:
    """Lowercase, strip spaces/punctuation for comparison."""
    name = name.lower()
    name = unicodedata.normalize("NFKC", name)
    name = re.sub(r'[\s\-_·•&]+', '', name)
    return name

# ── YouTube Music (ytmusicapi) ─────────────────────────────────────────────────

def _fetch_from_ytmusic(playlist_ids: list[str]) -> list[str]:
    """Use ytmusicapi to fetch artist names from YouTube Music playlists."""
    from ytmusicapi import YTMusic

    ytmusic = YTMusic()  # no auth needed for public playlists
    raw: list[str] = []

    for pid in playlist_ids:
        try:
            playlist = ytmusic.get_playlist(pid, limit=None)
            tracks = playlist.get('tracks') or []
            logger.info("[artist_filter] ytmusic playlist %s: %d tracks", pid, len(tracks))
            for track in tracks:
                for artist in track.get('artists') or []:
                    name = (artist.get('name') or '').strip()
                    if name:
                        raw.append(name)
        except Exception as e:
            logger.error("[artist_filter] Failed to fetch ytmusic playlist %s: %s", pid, e)

    # Deduplicate preserving order
    seen: set[str] = set()
    unique: list[str] = []
    for name in raw:
        key = _normalize(name)
        if key and key not in seen:
            seen.add(key)
            unique.append(name)

    logger.info("[artist_filter] ytmusic unique artists: %d", len(unique))
    return unique


# ── Cache ──────────────────────────────────────────────────────────────────────

def _load_cache() -> Optional[dict]:
    if not CACHE_PATH.exists():
        return None
    try:
        with open(CACHE_PATH, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None


def _save_cache(artists: list[str], source: str = ""):
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(CACHE_PATH, 'w', encoding='utf-8') as f:
        json.dump({
            'artists': artists,
            'updated_at': datetime.now().isoformat(),
            'source': source,
        }, f, ensure_ascii=False, indent=2)


def _cache_is_fresh(cache: dict, ttl_hours: int) -> bool:
    updated_at = cache.get('updated_at')
    if not updated_at:
        return False
    try:
        t = datetime.fromisoformat(updated_at)
        return datetime.now() - t < timedelta(hours=ttl_hours)
    except Exception:
        return False


# ── Public API ─────────────────────────────────────────────────────────────────

def get_artist_list(playlist_ids: list[str], ttl_hours: int = 24,
                    force_refresh: bool = False,
                    source: str = "ytmusic",
                    spotify_client_id: str = "",
                    spotify_client_secret: str = "",
                    spotify_playlist_ids: Optional[list[str]] = None) -> list[str]:
    """
    Return list of artist name strings, fetching from the configured source if cache is stale.

    source: "ytmusic" | "spotify" | "youtube"
      - ytmusic:  uses ytmusicapi — reads track.artists[].name directly (recommended)
      - spotify:  uses Spotify Web API (needs client_id/secret)
      - youtube:  uses yt-dlp title parsing (least reliable, kept as fallback)

    Returns [] if playlists are unreachable and no cache exists.
    """
    cache = _load_cache()
    if not force_refresh and cache and _cache_is_fresh(cache, ttl_hours):
        return cache.get('artists', [])

    if source == "spotify":
        ids = spotify_playlist_ids or []
        if not ids:
            logger.error("[artist_filter] source=spotify but no spotify_playlist_ids configured")
            return cache.get('artists', []) if cache else []
        if not spotify_client_id or not spotify_client_secret:
            logger.error("[artist_filter] Spotify credentials not configured")
            return cache.get('artists', []) if cache else []
        artists = _fetch_from_spotify(ids, spotify_client_id, spotify_client_secret)
    elif source == "ytmusic":
        artists = _fetch_from_ytmusic(playlist_ids)
    else:
        # "youtube" — yt-dlp fallback
        artists = _fetch_from_youtube(playlist_ids)

    if artists:
        _save_cache(artists, source=source)
        return artists

    # Fallback to stale cache
    if cache:
        logger.warning("[artist_filter] Fetch failed, using stale cache")
        return cache.get('artists', [])

    return []


def _is_latin_dominant(name: str) -> bool:
    """True if the name is predominantly ASCII letters (needs word-boundary matching)."""
    alpha = [c for c in name if c.isalpha()]
    if not alpha:
        return False
    return sum(1 for c in alpha if c.isascii()) / len(alpha) >= 0.5


def match_event(title: str, artist: Optional[str], artist_list: list[str]) -> tuple[bool, str]:
    """
    Return (matched: bool, matched_artist: str).

    Latin names use word-boundary matching to prevent e.g. "Arca" hitting "Arcana".
    CJK names use substring matching on space-stripped text (no natural word boundaries).
    """
    full_text = f"{title} {artist or ''}"
    # Space-stripped for CJK substring match
    search_stripped = _normalize(full_text)
    # Space-preserved + lowercased for Latin word-boundary match
    search_lower = unicodedata.normalize("NFKC", full_text).lower()

    for name in artist_list:
        norm = _normalize(name)
        if not norm:
            continue

        if _is_latin_dominant(name):
            # Word boundary: "arca" must NOT be followed/preceded by [a-z0-9]
            pattern = r'(?<![a-z0-9])' + re.escape(norm) + r'(?![a-z0-9])'
            if re.search(pattern, search_lower):
                return True, name
        else:
            # CJK / mixed: plain substring on normalized text
            if norm in search_stripped:
                return True, name

    return False, ""


def get_cache_info() -> dict:
    cache = _load_cache()
    if not cache:
        return {'exists': False, 'count': 0, 'updated_at': None, 'source': None}
    return {
        'exists': True,
        'count': len(cache.get('artists', [])),
        'updated_at': cache.get('updated_at'),
        'source': cache.get('source', 'youtube'),
        'artists': cache.get('artists', []),
    }
