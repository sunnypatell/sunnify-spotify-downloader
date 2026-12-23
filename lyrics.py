"""Lyrics lookup for downloaded tracks, backed by LRCLIB (https://lrclib.net).

LRCLIB is open and needs no API key. Only the unsynchronised text is used:
that is the text every tag format can carry (ID3 USLT, MP4 ©lyr, Vorbis
LYRICS). Artist and title leave the machine, which is why the lookup is an
opt-in setting and never runs by default.

The matching rules keep a wrong song's lyrics out of a file: the title must
equal the wanted one after loose normalisation, and the artist must equal it
or start with the same words. Without a usable match nothing is written.
"""

from __future__ import annotations

import logging
import random
import re
import threading
import time
import unicodedata

import requests

log = logging.getLogger("sunnify")

LRCLIB_SEARCH_URL = "https://lrclib.net/api/search"
PROJECT_URL = "https://github.com/sunnypatell/sunnify-spotify-downloader"
REQUEST_TIMEOUT_S = 15


def client_name(app_version: str = "") -> str:
    """How a lookup names itself: lrclib asks for the app, its version and a link."""
    name = f"Sunnify v{app_version}" if app_version else "Sunnify"
    return f"{name} ({PROJECT_URL})"


# Trailing additions that do not change the song, either bracketed ("(Live)",
# "[Remastered 2011]") or Spotify's " - Remastered 2011" tail. Others such as
# "(Part 2)", "(Cover)" or "(Radio Gaga)" name a different piece and are kept.
# An addition is harmless when it opens with one of these words ("Live in Berlin",
# "feat. Someone") or when every word of it is routine release vocabulary.
_LEADING_WORDS = frozenset({"live", "feat", "featuring", "ft"})
_ROUTINE_WORDS = frozenset(
    {"version", "edit", "mix", "mono", "stereo", "acoustic", "demo", "radio", "single", "album"}
    | {"original"}
)
_ROUTINE_PREFIX = "remaster"  # remaster, remastered, remastering
_TRAILING_ADDITION = re.compile(
    r"\s*[(\[][^)\]]*[)\]]\s*$"  # "(Live)" / "[Remastered 2011]"
    r"|\s+[-\u2013\u2014]\s+[^-\u2013\u2014]*$"  # " - Remastered 2011"
)

# Synced-lyrics markup that some records carry in their plain text: "[01:23.45]" line
# times, "<01:23.45>" word times, and "[ar: ...]" style header lines. A section
# marker such as "[Chorus]" is lyrics and stays.
_TIME_TAG = re.compile(r"\[\d{1,3}:\d{2}(?:[.:]\d{1,3})?\]|<\d{1,3}:\d{2}(?:[.:]\d{1,3})?>")
_HEADER_LINE = re.compile(
    r"\[(?:ar|ti|al|au|by|offset|length|re|ve|tool|#):[^\]]*\]", re.IGNORECASE
)

SCORE_EXACT_ARTIST = 2
SCORE_PREFIX_ARTIST = 1

# One shared session: connection reuse across the per-track tag threads.
_session = requests.Session()

# lrclib asks for one request at a time with a short gap, and for Retry-After to be
# waited out on a 429 or 503. ref: https://lrclib.net/docs (implementation requirements)
MIN_GAP_S = 0.25
MAX_WAIT_S = 10
# lookups run one at a time, so a service that is down would hold up every song's tags in turn
DOWN_PAUSE_S = 60
_gate = threading.Lock()
_not_before = 0.0
_timeouts = 0  # in a row


def _fold_char(ch: str) -> str:
    """Strip an accent from a Latin letter ("é" -> "e"); leave every other script alone.

    Dropping every combining mark would merge distinct words in other scripts
    ("が"/"か" in Japanese, "दिल"/"दाल" in Hindi), and lyrics for the wrong
    song are worse than none.
    """
    decomposed = unicodedata.normalize("NFKD", ch)
    if decomposed[0].isascii():
        return "".join(c for c in decomposed if not unicodedata.combining(c))
    return ch


def _is_harmless(group: str) -> bool:
    words = [w for w in re.split(r"[^a-z0-9]+", "".join(map(_fold_char, group.casefold()))) if w]
    if not words:
        return False
    if words[0] in _LEADING_WORDS:
        return True
    return all(w in _ROUTINE_WORDS or w.isdigit() or w.startswith(_ROUTINE_PREFIX) for w in words)


def strip_harmless_additions(value: str) -> str:
    """The title without trailing "(Live)" / "- Remastered 2011" style additions."""
    text = value or ""
    while (match := _TRAILING_ADDITION.search(text)) and _is_harmless(match.group()):
        text = text[: match.start()]
    return text.strip()


def normalize(value: str) -> str:
    """Compare-friendly form: no case, Latin accents, punctuation or harmless additions."""
    folded = "".join(map(_fold_char, strip_harmless_additions(value).casefold()))
    # letters, numbers and marks of any script; marks carry meaning in Indic and Thai
    kept = "".join(ch if unicodedata.category(ch)[0] in "LNM" else " " for ch in folded)
    return " ".join(kept.split())


def same_title(left: str, right: str) -> bool:
    a, b = normalize(left), normalize(right)
    return bool(a) and a == b


def artist_score(wanted: str, found: str) -> int:
    """2 for an exact match, 1 when one name starts with the other word by word, else 0."""
    w, f = normalize(wanted), normalize(found)
    if not w or not f:
        return 0
    if w == f:
        return SCORE_EXACT_ARTIST
    w_words, f_words = w.split(), f.split()
    shared = min(len(w_words), len(f_words))
    return SCORE_PREFIX_ARTIST if w_words[:shared] == f_words[:shared] else 0


def _clean(text: str) -> str:
    """Plain lyrics as they should sit in a tag: no timing markup, no trailing
    spaces, and at most one blank line between verses."""
    lines = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if _HEADER_LINE.fullmatch(line.strip()):
            continue
        line = _TIME_TAG.sub("", line).strip()
        if line or (lines and lines[-1]):
            lines.append(line)
    return "\n".join(lines).strip()


def best_match(entries: object, title: str, artist: str) -> str | None:
    """Lyrics text of the best LRCLIB entry for this song, or None.

    Entries come straight from the service, so anything that is not the
    expected shape is skipped rather than trusted. On equal artist scores
    the service's own ordering wins.
    """
    if not isinstance(entries, list):
        return None
    best_text, best_score = None, 0
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("instrumental") is True:
            continue
        plain = entry.get("plainLyrics")
        text = _clean(plain) if isinstance(plain, str) else ""
        found_title = entry.get("trackName") or entry.get("name") or ""
        found_artist = entry.get("artistName") or ""
        if not text or not isinstance(found_title, str) or not same_title(found_title, title):
            continue
        score = artist_score(artist, found_artist if isinstance(found_artist, str) else "")
        if score > best_score:
            best_text, best_score = text, score
    return best_text


def _retry_after(response: requests.Response) -> float:
    try:
        return max(1.0, float(response.headers.get("Retry-After", "")))
    except (TypeError, ValueError):
        return 5.0


def _get(params: dict, app_version: str, retry: bool = False) -> requests.Response | None:
    """One paced request. None while the service wants a longer pause than a tag write
    should sit through, in which case nothing is sent."""
    global _not_before, _timeouts
    with _gate:
        wait = _not_before - time.monotonic()
        if wait > MAX_WAIT_S:
            return None
        if wait > 0:
            time.sleep(wait)
        try:
            response = _session.get(
                LRCLIB_SEARCH_URL,
                params=params,
                headers={"User-Agent": client_name(app_version)},
                timeout=REQUEST_TIMEOUT_S,
            )
        except requests.Timeout:
            _timeouts += 1
            if _timeouts > 1:  # one alone can be a hiccup
                _not_before = time.monotonic() + DOWN_PAUSE_S
            raise
        _timeouts = 0
        pause = MIN_GAP_S
        if response.status_code in (429, 503):
            pause = _retry_after(response) * random.uniform(1.0, 1.3)
            if retry:
                pause = max(pause, DOWN_PAUSE_S)
        _not_before = time.monotonic() + pause
    return response


def fetch_lyrics(title: str, artist: str, app_version: str = "") -> str | None:
    """Plain-text lyrics for a song, or None when none are found or the lookup fails.

    Never raises on network or service trouble: lyrics are an extra, and a
    failed lookup must not cost the user the tags or the download.
    """
    title, artist = (title or "").strip(), (artist or "").strip()
    # Without an artist, common titles like "Intro" would pull in other songs' lyrics.
    if not title or not artist:
        return None
    # Spotify joins several artists with commas; LRCLIB indexes the lead artist.
    lead_artist = artist.split(",")[0].strip()
    # Search without the "- Remastered 2011" tail: LRCLIB usually lists the plain title,
    # and best_match compares both sides loosely anyway.
    query_title = strip_harmless_additions(title) or title
    params = {"track_name": query_title, "artist_name": lead_artist}
    try:
        response = _get(params, app_version)
        if response is not None and response.status_code in (429, 503):
            response = _get(params, app_version, retry=True)  # waits out the Retry-After first
        if response is None:
            log.debug("lyrics service asked for a pause, skipped '%s'", title)
            return None
        if response.status_code != 200:
            log.debug("lyrics service answered %s for '%s'", response.status_code, title)
            return None
        return best_match(response.json(), title, lead_artist)
    except (requests.RequestException, ValueError) as exc:
        log.debug("lyrics lookup failed for '%s': %s", title, exc)
        return None
