"""Spotify playlist data fetcher with multiple fallback endpoints.

Primary: Embed page (/embed/playlist/{id}) - returns up to 100 tracks
Fallback: spclient API - returns full track URIs for large playlists and albums
Individual: Track embed pages - for metadata on tracks beyond 100

All methods work without authentication by extracting anonymous tokens
from Spotify's embed pages.
"""

from __future__ import annotations

import functools
import json
import logging
import re
import threading
import time
import unicodedata
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any, TypeVar

import requests

T = TypeVar("T")

# child of the desktop app's "sunnify" logger, so spotify-side retries/429s land
# in the same log file; in the web backend (no handler attached) it's a no-op.
log = logging.getLogger("sunnify.api")

_DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

_UNREACHABLE = (
    "Could not reach Spotify. Check your internet connection, or a VPN or "
    "firewall that blocks it, and try again"
)


class SpotifyDownAPIError(RuntimeError):
    """Raised when Spotify data cannot be fetched."""


class NetworkError(SpotifyDownAPIError):
    """Network/connectivity issues - typically retryable."""


class ExtractionError(SpotifyDownAPIError):
    """Failed to extract data from response - usually not retryable."""


class RateLimitError(SpotifyDownAPIError):
    """Rate limited by Spotify - should back off before retrying."""


class ContentUnavailableError(SpotifyDownAPIError):
    """Spotify served its error page instead of content.

    Private, removed, or region-locked items, and every link when Spotify
    does not operate in the caller's country. Nothing retryable about it,
    so it carries the reason rather than a parser dump.
    """


class ShortListingError(SpotifyDownAPIError):
    """Spotify listed the first tracks of a playlist or album and refused the rest.

    Raised after those tracks have been yielded, so a caller can keep them and say so.
    """


def _raise_if_refused(status: int, url: str) -> None:
    if status == 429:
        log.warning("spotify rate-limited (429): %s", url)
        raise RateLimitError("Rate limited by Spotify - please wait before retrying")
    if status in (401, 403):
        # a private or removed link answers 200 with spotify's error page, never this
        raise ExtractionError(
            f"Spotify refused the request (HTTP {status}). Wait a few "
            "minutes and try again, or use another network"
        )


def retry_on_network_error(
    max_attempts: int = 3,
    backoff_factor: float = 1.0,
    exceptions: tuple = (NetworkError, requests.Timeout, requests.ConnectionError),
) -> Callable[[Callable[..., T]], Callable[..., T]]:
    """Decorator to retry a function on network errors with exponential backoff.

    Args:
        max_attempts: Maximum number of attempts before giving up
        backoff_factor: Multiplier for wait time between attempts (wait = backoff_factor * 2^attempt)
        exceptions: Tuple of exception types to catch and retry
    """

    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @functools.wraps(func)
        def wrapper(*args, **kwargs) -> T:
            last_exception = None
            for attempt in range(max_attempts):
                try:
                    return func(*args, **kwargs)
                except exceptions as e:
                    last_exception = e
                    if attempt < max_attempts - 1:
                        wait_time = backoff_factor * (2**attempt)
                        log.warning(
                            "%s: %s (attempt %d/%d), backing off %.1fs",
                            func.__name__,
                            type(e).__name__,
                            attempt + 1,
                            max_attempts,
                            wait_time,
                        )
                        time.sleep(wait_time)
            raise last_exception  # type: ignore

        return wrapper

    return decorator


@dataclass
class PlaylistInfo:
    name: str
    owner: str | None
    description: str | None
    cover_url: str | None
    track_count: int | None = None
    # every size Spotify lists for the cover, {width: url}; cover_url is the widest
    cover_sizes: dict[int, str] = field(default_factory=dict)


@dataclass
class TrackInfo:
    id: str
    title: str
    artists: str
    album: str | None
    release_date: str | None
    cover_url: str | None
    duration_ms: int | None
    preview_url: str | None
    raw: dict[str, object]
    # 1-based position in the playlist as Spotify presents it. None for tracks
    # not yielded from a playlist context (e.g. single-track downloads), or as
    # a fallback when the spclient ordering couldn't be resolved. Callers that
    # care about playlist-position numbering should use this when present and
    # fall back to their own enumerate index otherwise (closes #51).
    position: int | None = None
    # every size Spotify lists for the cover, {width: url}; cover_url is the widest
    cover_sizes: dict[int, str] = field(default_factory=dict)
    # the song's page failed, so only the id is real: title and artists are filler
    stand_in: bool = False

    @property
    def spotify_id(self) -> str:
        """Alias for id field for compatibility."""
        return self.id


def image_sizes(images: object) -> dict[int, str]:
    """{width: url} for one of Spotify's image lists.

    The lists arrive in no fixed order (tracks: 300, 64, 640; playlists: 64, 300,
    640), so position says nothing about size. Entries without a usable width
    count as width 0, and of two entries at one width the later one is kept.
    """
    sizes: dict[int, str] = {}
    for image in images if isinstance(images, list) else ():
        if not isinstance(image, dict) or not isinstance(image.get("url"), str) or not image["url"]:
            continue
        width = image.get("maxWidth") or image.get("width") or 0
        if isinstance(width, bool) or not isinstance(width, (int, float)):
            width = 0
        sizes.pop(int(width), None)  # re-insert, so the later entry also sorts later
        sizes[int(width)] = image["url"]
    return sizes


def pick_image(sizes: dict[int, str], max_width: int | None = None) -> str | None:
    """The widest image no wider than max_width (any width when None).

    When every listed image is wider, the narrowest is returned: some art beats none.
    """
    if not sizes:
        return None
    fitting = [w for w in sizes if max_width is None or w <= max_width]
    return sizes[max(fitting)] if fitting else sizes[min(sizes)]


def _widest_image_url(images: object) -> str | None:
    """The url of the widest image in one of Spotify's image lists."""
    return pick_image(image_sizes(images))


class SpotifyEmbedAPI:
    """Fetch playlist data from Spotify's embed page.

    The embed page (https://open.spotify.com/embed/playlist/{id}) contains
    full track data in a __NEXT_DATA__ JSON blob, including:
    - Track titles, artists, durations
    - Track URIs/IDs
    - 96kbps audio preview URLs
    - Anonymous access tokens (can be used with spclient API)

    This works without any authentication.
    Limitation: Returns max 100 tracks per playlist or album.
    """

    _EMBED_PLAYLIST_URL = "https://open.spotify.com/embed/playlist/{playlist_id}"
    _EMBED_ALBUM_URL = "https://open.spotify.com/embed/album/{playlist_id}"
    _EMBED_TRACK_URL = "https://open.spotify.com/embed/track/{track_id}"
    _TRACK_PAGE_URL = "https://open.spotify.com/track/{track_id}"
    _OEMBED_URL = "https://open.spotify.com/oembed"
    _SPCLIENT_URL = "https://spclient.wg.spotify.com/playlist/v2/playlist/{playlist_id}"
    _TRACK_RECORD_URL = (
        "https://spclient.wg.spotify.com/metadata/4/track/{hex_id}?market=from_token"
    )
    _ALBUM_RECORD_URL = (
        "https://spclient.wg.spotify.com/metadata/4/album/{hex_id}?market=from_token"
    )
    _ID_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
    # the embed page lists this many tracks of a longer playlist or album, always the first ones
    _EMBED_PAGE_CAP = 100
    _READ_AHEAD = 16
    _NEXT_DATA_PATTERN = re.compile(r'<script id="__NEXT_DATA__"[^>]*>([^<]+)</script>')

    def __init__(self, *, session: requests.Session | None = None) -> None:
        self._session = session or requests.Session()
        self._cached_token: str | None = None
        self._token_expiry: float = 0
        # Per-instance album cache (track_id -> album name or None). FIFO-
        # bounded at 256 entries. Used by `_fetch_track_album_from_page` so
        # re-downloading the same track in one session does not re-hit
        # Spotify's HTML page. Plain dict instead of @functools.lru_cache
        # because the lru_cache decorator on a method keeps self alive for
        # the lifetime of the process (B019).
        self._album_cache: dict[str, str | None] = {}
        self._album_lock = threading.Lock()  # songs are read by many threads at once

    @staticmethod
    def _deep_find(data: dict, key: str, max_depth: int = 6) -> dict | None:
        """Recursively search for a dict containing the given key."""
        if not isinstance(data, dict) or max_depth <= 0:
            return None
        if key in data:
            return data
        for v in data.values():
            if isinstance(v, dict):
                result = SpotifyEmbedAPI._deep_find(v, key, max_depth - 1)
                if result is not None:
                    return result
        return None

    @staticmethod
    def _resolve_path(data: dict, path: tuple[str, ...]) -> Any:
        """Traverse nested dicts along a key path, returning None on failure."""
        result: Any = data
        for key in path:
            if not isinstance(result, dict):
                return None
            result = result.get(key)
        return result

    def _headers(self) -> dict[str, str]:
        return {
            "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "accept-language": "en-US,en;q=0.9",
            "user-agent": _DEFAULT_USER_AGENT,
        }

    @retry_on_network_error(
        max_attempts=4,
        backoff_factor=1.5,
        exceptions=(NetworkError, RateLimitError, requests.Timeout, requests.ConnectionError),
    )
    def _fetch_embed_data(self, url: str) -> dict:
        """Fetch and parse __NEXT_DATA__ from any embed page.

        Raises:
            NetworkError: For connection issues (retryable)
            RateLimitError: When rate limited by Spotify (retryable with backoff)
            ExtractionError: When page structure is unexpected (not retryable)
        """
        try:
            response = self._session.get(url, headers=self._headers(), timeout=30)
        except (requests.Timeout, requests.ConnectionError) as exc:
            log.warning("spotify unreachable: %s", exc)
            raise NetworkError(_UNREACHABLE) from exc
        except requests.RequestException as exc:
            raise SpotifyDownAPIError(f"Failed to fetch embed page: {exc}") from exc

        _raise_if_refused(response.status_code, url)
        if response.status_code != 200:
            log.warning("spotify embed HTTP %d: %s", response.status_code, url)
            raise NetworkError(f"Embed page returned HTTP {response.status_code}")

        match = self._NEXT_DATA_PATTERN.search(response.text)
        if not match:
            raise ExtractionError("Could not find __NEXT_DATA__ in embed page")

        try:
            data = json.loads(match.group(1))
        except json.JSONDecodeError as exc:
            raise ExtractionError(f"Invalid JSON in __NEXT_DATA__: {exc}") from exc

        # Cache the access token if present (try multiple paths)
        _TOKEN_PATHS = (
            ("props", "pageProps", "state", "settings", "session"),
            ("props", "pageProps", "settings", "session"),
            ("props", "pageProps", "session"),
        )
        for path in _TOKEN_PATHS:
            session_data = self._resolve_path(data, path)
            if isinstance(session_data, dict) and "accessToken" in session_data:
                self._cached_token = session_data.get("accessToken")
                expiry_ms = session_data.get("accessTokenExpirationTimestampMs", 0)
                self._token_expiry = expiry_ms / 1000 if expiry_ms else 0
                break

        return data

    _ENTITY_PATHS = (
        ("props", "pageProps", "state", "data", "entity"),
        ("props", "pageProps", "data", "entity"),
        ("props", "pageProps", "entity"),
    )

    def _extract_entity(self, data: dict) -> dict:
        """Extract the entity data from __NEXT_DATA__.

        Tries multiple known paths first, then falls back to recursive
        search for dicts containing 'trackList' or a known entity 'type'.
        This handles Spotify A/B testing different page structures.
        """
        for path in self._ENTITY_PATHS:
            result = self._resolve_path(data, path)
            if isinstance(result, dict):
                return result

        # Fallback: recursive search for entity-like dict
        container = self._deep_find(data, "trackList")
        if isinstance(container, dict) and "trackList" in container:
            return container
        container = self._deep_find(data, "type")
        if isinstance(container, dict) and container.get("type") in ("playlist", "track"):
            return container

        page_props = self._resolve_path(data, ("props", "pageProps")) or {}
        # Spotify's own error page: content pages carry "state", the error
        # page carries "status"/"title"/"description" instead. Distinguishing
        # them turns an unactionable parser dump into the actual reason.
        if isinstance(page_props, dict) and "status" in page_props and "state" not in page_props:
            raise ContentUnavailableError(
                "Spotify returned an unavailable page for this link. That happens when the "
                "item is private, removed, or region-locked - and for every link if Spotify "
                "does not operate in your country."
            )
        available_keys = list(page_props.keys())[:10] if isinstance(page_props, dict) else []
        raise ExtractionError(
            f"Could not find entity in embed page. pageProps keys: {available_keys}"
        )

    def _get_access_token(self, playlist_id: str) -> str | None:
        """Get a valid access token, refreshing if needed."""
        if self._cached_token and time.time() < self._token_expiry - 60:
            return self._cached_token

        # Fetch embed page to get fresh token
        url = self._EMBED_PLAYLIST_URL.format(playlist_id=playlist_id)
        self._fetch_embed_data(url)
        return self._cached_token

    def _embed_url_for(self, content_id: str, content_type: str) -> str:
        """Pick the embed page URL for a playlist or album.

        Albums and playlists ship the same `__NEXT_DATA__` entity shape
        (`name` + `trackList`), so they share all downstream parsing; only
        the embed path differs.
        """
        if content_type == "album":
            return self._EMBED_ALBUM_URL.format(playlist_id=content_id)
        return self._EMBED_PLAYLIST_URL.format(playlist_id=content_id)

    def get_playlist_metadata(
        self, playlist_id: str, content_type: str = "playlist"
    ) -> PlaylistInfo:
        """Get playlist or album metadata from the embed page.

        `content_type` is "playlist" (default) or "album". An album is counted
        from its embed page, and from its record when the page is full.
        """
        url = self._embed_url_for(playlist_id, content_type)
        data = self._fetch_embed_data(url)
        entity = self._extract_entity(data)

        name = entity.get("name") or entity.get("title") or "Unknown Playlist"
        subtitle = entity.get("subtitle")

        # playlists list one unsized image under coverArt and the same picture in three
        # sizes under visualIdentity; albums only have the latter
        candidates = []
        for holder, key in (("coverArt", "sources"), ("visualIdentity", "image")):
            listed = entity.get(holder)
            listed = listed.get(key) if isinstance(listed, dict) else None
            if isinstance(listed, list):
                candidates.extend(listed)
        cover_sizes = image_sizes(candidates)
        cover_url = pick_image(cover_sizes)

        # Get track count - try spclient for accurate count
        track_list = entity.get("trackList", [])
        track_count = len(track_list)

        # the page of an album this short lists every song
        whole = content_type == "album" and track_count < self._EMBED_PAGE_CAP
        if self._cached_token and not whole:
            try:
                resp = self._session.get(
                    self._listing_url(playlist_id, content_type),
                    headers={
                        "Authorization": f"Bearer {self._cached_token}",
                        "Accept": "application/json",
                    },
                    timeout=10,
                )
                if resp.status_code == 200:
                    full = resp.json()
                    if content_type == "album":
                        track_count = sum(len(disc["track"]) for disc in full["disc"])
                    else:
                        track_count = full.get("length", track_count)
            except Exception:
                pass  # Fall back to embed count

        return PlaylistInfo(
            name=str(name),
            owner=str(subtitle) if subtitle else None,
            description=entity.get("description"),
            cover_url=cover_url,
            track_count=track_count,
            cover_sizes=cover_sizes,
        )

    def _listing_url(self, content_id: str, content_type: str) -> str:
        if content_type == "album":
            return self._ALBUM_RECORD_URL.format(hex_id=self._id_to_hex(content_id))
        return self._SPCLIENT_URL.format(playlist_id=content_id)

    @retry_on_network_error(
        max_attempts=3, backoff_factor=1.5, exceptions=(NetworkError, RateLimitError)
    )
    def _fetch_full_listing(self, content_id: str, content_type: str = "playlist") -> list[dict]:
        """Every item of a playlist or album, in order, from spclient."""
        if not self._cached_token:
            raise ExtractionError("the embed page carried no access token")
        url = self._listing_url(content_id, content_type)
        headers = {"Authorization": f"Bearer {self._cached_token}", "Accept": "application/json"}
        try:
            resp = self._session.get(url, headers=headers, timeout=30)
        except requests.RequestException as exc:
            raise NetworkError(f"network error: {exc}") from exc
        if resp.status_code == 429:
            raise RateLimitError("HTTP 429")
        if 400 <= resp.status_code < 500:
            raise ExtractionError(f"HTTP {resp.status_code}")
        if resp.status_code != 200:
            raise NetworkError(f"HTTP {resp.status_code}")
        try:
            data = resp.json()
            if content_type == "album":
                return [
                    {"uri": f"spotify:track:{self._hex_to_id(track['gid'])}"}
                    for disc in data["disc"]
                    for track in disc["track"]
                ]
            return [item for item in data["contents"]["items"] if isinstance(item, dict)]
        except (ValueError, KeyError, TypeError) as exc:
            raise ExtractionError(f"unexpected answer: {exc!r}") from exc

    def iter_playlist_tracks(
        self,
        playlist_id: str,
        content_type: str = "playlist",
        skip_ids: frozenset[str] | set[str] | None = None,
        on_total: Callable[[int], None] | None = None,
    ) -> Iterator[TrackInfo]:
        """Iterate over playlist or album tracks, in the order Spotify shows them.

        `content_type` is "playlist" (default) or "album".

        `skip_ids` is a set of Spotify track IDs already downloaded in a prior
        run. Matching tracks are skipped before any per-track metadata fetch,
        so resuming a large playlist does not re-pay the rate-limited
        `/embed/track/` cost for tracks that are already on disk (closes #40).

        `on_total` gets the number of tracks this will yield once Spotify has
        named them all, which is before the metadata of tracks past 100 is read.

        With <=100 tracks: Uses embed page (fast).
        With >100 tracks: Uses spclient for URIs + individual track embeds for
        metadata on remaining tracks. When spclient refuses, the embed page's
        tracks are still yielded and ShortListingError follows.

        Albums expose an album name, so we tag every album track with it
        (something playlists can't provide), and only ask spclient when the
        embed page is full.
        """
        skip_ids = skip_ids or frozenset()
        url = self._embed_url_for(playlist_id, content_type)
        data = self._fetch_embed_data(url)
        entity = self._extract_entity(data)

        track_list = entity.get("trackList", [])
        embed_track_ids: set[str] = set()
        listed = 0

        # Albums carry a real album name; stamp it onto each track so the
        # downloader can write the album tag.
        album_name = entity.get("name") if content_type == "album" else None

        # The embed page lists tracks in playlist display order, so the slot is
        # the playlist position.
        for slot_index, track in enumerate(track_list, start=1):
            if not isinstance(track, dict):
                continue

            uri = track.get("uri", "")
            track_id = uri.split(":")[-1] if uri.startswith("spotify:track:") else ""
            if not track_id:
                continue

            embed_track_ids.add(track_id)
            if track_id in skip_ids:
                continue
            info = self._parse_track(track, track_id)
            info.position = slot_index
            if album_name and not info.album:
                info.album = str(album_name)
            listed += 1
            yield info

        if content_type == "album" and len(track_list) < self._EMBED_PAGE_CAP:
            if on_total:
                on_total(listed)
            return  # a page below its cap is the whole album

        try:
            items = self._fetch_full_listing(playlist_id, content_type)
        except SpotifyDownAPIError as exc:
            log.warning("no full listing for %s %s: %s", content_type, playlist_id, exc)
            if len(track_list) < self._EMBED_PAGE_CAP:
                return  # a page below its cap is the whole playlist
            raise ShortListingError(
                f"Spotify listed only the first {len(track_list)} tracks. If the {content_type} is "
                "longer, run the same link again in a few minutes"
            ) from exc

        pending: list[tuple[int, str, str]] = []
        for slot_index, item in enumerate(items, start=1):
            uri = str(item.get("uri") or "")
            if not uri.startswith("spotify:track:"):
                continue
            track_id = uri.split(":")[-1]
            if track_id in embed_track_ids or track_id in skip_ids:
                continue
            pending.append((slot_index, track_id, uri))

        if on_total:
            on_total(listed + len(pending))
        if not pending:
            return

        # Fetch per-track metadata concurrently: serialized, a 715-track
        # playlist took ~3 minutes before its first download. Results are
        # yielded in playlist order from the caller's thread.
        import concurrent.futures as _cf

        fetch_metadata = self._fetch_track_metadata
        if album_name:
            # a known album saves each track the request that only looks it up
            fetch_metadata = functools.partial(fetch_metadata, album=str(album_name))

        # Manual executor lifecycle so GeneratorExit (caller break on cancel)
        # can shut the pool down with cancel_futures=True instead of blocking
        # on ~700 pending HTTP fetches inside the implicit __exit__.
        pool = _cf.ThreadPoolExecutor(max_workers=4, thread_name_prefix="sunnify-meta")
        try:
            fetches: list[_cf.Future] = []
            for index, (slot_index, track_id, uri) in enumerate(pending):
                # a little ahead of the caller, who may take minutes for what it has
                for _, later_id, _ in pending[len(fetches) : index + self._READ_AHEAD]:
                    fetches.append(pool.submit(fetch_metadata, later_id))
                try:
                    info = fetches[index].result()
                except Exception:
                    info = None
                if info is None:
                    info = TrackInfo(
                        id=track_id,
                        title=f"Track {track_id}",
                        artists="Unknown Artist",
                        album=str(album_name) if album_name else None,
                        release_date=None,
                        cover_url=None,
                        duration_ms=None,
                        preview_url=None,
                        raw={"uri": uri},
                        stand_in=True,
                    )
                info.position = slot_index
                yield info
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    def _parse_track(self, track: dict, track_id: str) -> TrackInfo:
        """Parse a track dict from embed trackList."""
        title = track.get("title") or track.get("name") or "Unknown Track"
        artists = track.get("subtitle") or track.get("artists") or ""

        if isinstance(artists, list):
            artists = ", ".join(a.get("name", "") for a in artists if isinstance(a, dict))
        # a listing has a no-break space between artists where a track's own page has a plain one
        artists = " ".join(str(artists).split())

        preview_url = None
        audio_preview = track.get("audioPreview", {})
        if isinstance(audio_preview, dict):
            preview_url = audio_preview.get("url")

        duration_ms = track.get("duration")

        return TrackInfo(
            id=track_id,
            title=str(title),
            artists=artists,
            album=track.get("album", {}).get("name")
            if isinstance(track.get("album"), dict)
            else None,
            release_date=track.get("releaseDate"),
            cover_url=None,
            duration_ms=int(duration_ms) if duration_ms else None,
            preview_url=preview_url,
            raw=dict(track),
        )

    # og:description on Spotify's social-share page is the canonical source
    # of album name for a single track. The /embed/track/{id} JSON does not
    # carry an album field (verified empirically across diverse tracks) and
    # the oEmbed endpoint only returns title + thumbnail. Format is
    # `Artist · Album · Song · Year` separated by U+00B7. Used for SEO and
    # rich-link previews on Twitter/Discord/iMessage, so it has strong
    # incentive against breakage and has been stable for years.
    #
    # Regex uses a lookahead so it matches both attribute orders
    # (`property=... content=...` and `content=... property=...`); HTML
    # attribute order is not guaranteed by the spec and Spotify could
    # silently reorder.
    _OG_DESCRIPTION_RE = re.compile(
        r'<meta\s+(?=[^>]*\bproperty="og:description")[^>]*\bcontent="([^"]*)"',
        re.IGNORECASE,
    )

    @staticmethod
    def _parse_og_description_album(html: str) -> str | None:
        """Extract the album name from a Spotify track page's og:description.

        Returns None for missing tag, malformed format, or empty-after-strip.
        Decodes HTML entities so titles like "Tom &amp; Jerry" come through
        as "Tom & Jerry" before they hit the ID3 writer.
        """
        import html as _html_module

        match = SpotifyEmbedAPI._OG_DESCRIPTION_RE.search(html)
        if not match:
            return None
        parts = _html_module.unescape(match.group(1)).split(" · ")
        if len(parts) < 2:
            return None
        album = parts[1].strip()
        return album or None

    # Spotify serves DIFFERENT HTML for /track/{id} based on user-agent:
    #   - browser-shaped UA (full Chrome) -> 6KB React shell, NO og:description
    #   - social-crawler UA -> 28KB SEO page WITH og:description
    # Verified empirically by hitting the endpoint with each UA. So we
    # have to send a social-crawler UA - this is the canonical one
    # (drives Facebook/Discord/iMessage link previews), is the smallest
    # response Spotify will serve, and matches Spotify's incentive to
    # keep stable: breaking it would break every link unfurl on the
    # internet that points at a Spotify track.
    _SOCIAL_CRAWLER_UA = "facebookexternalhit/1.1"

    def _fetch_track_album_from_page(self, track_id: str) -> str | None:
        """Fetch album name from the regular Spotify track page via og:description.

        Cached per instance so a re-download of the same track in one
        session doesn't re-pay the HTTP cost. Wraps the HTTP call in the
        same retry/backoff `_fetch_embed_data` uses so transient network
        errors don't silently drop the album tag for that track.
        """
        with self._album_lock:
            if track_id in self._album_cache:
                return self._album_cache[track_id]

        @retry_on_network_error(
            max_attempts=3,
            backoff_factor=1.0,
            exceptions=(NetworkError, requests.Timeout, requests.ConnectionError),
        )
        def _go() -> str | None:
            url = self._TRACK_PAGE_URL.format(track_id=track_id)
            # Override only the user-agent; keep accept + accept-language
            # consistent with the embed fetches.
            headers = dict(self._headers())
            headers["user-agent"] = self._SOCIAL_CRAWLER_UA
            try:
                resp = self._session.get(url, headers=headers, timeout=15)
            except (requests.Timeout, requests.ConnectionError) as exc:
                raise NetworkError(f"Network error fetching track page: {exc}") from exc
            except requests.RequestException:
                return None
            if resp.status_code != 200:
                return None
            return self._parse_og_description_album(resp.text)

        try:
            album = _go()
        except NetworkError:
            # Out of retry budget; treat as no album for this track but
            # don't cache the failure (next session can try again).
            return None
        # Simple bound; evict oldest if we hit capacity. lru would be nicer
        # but dict insertion order + popitem(last=False) gives FIFO which
        # is plenty for a per-session deduplication cache.
        with self._album_lock:
            if len(self._album_cache) >= 256:
                self._album_cache.pop(next(iter(self._album_cache)), None)
            self._album_cache[track_id] = album
        return album

    @classmethod
    def _id_to_hex(cls, spotify_id: str) -> str:
        """The form a Spotify id has in the metadata records and their urls."""
        number = 0
        for char in spotify_id:
            number = number * 62 + cls._ID_ALPHABET.index(char)
        return f"{number:032x}"

    @classmethod
    def _hex_to_id(cls, gid: str) -> str:
        number, spotify_id = int(gid, 16), ""
        while number:
            number, digit = divmod(number, 62)
            spotify_id = cls._ID_ALPHABET[digit] + spotify_id
        return spotify_id.rjust(22, "0")

    def _fetch_track_album_from_record(self, track_id: str) -> str | None:
        """Album name from Spotify's own record of a song, for a page that fails to load.

        Some songs' pages answer HTTP 500 in parts of the US. The record takes the
        track id in hex and the token the embed pages carry.
        """
        if not self._cached_token:
            return None
        try:
            resp = self._session.get(
                self._TRACK_RECORD_URL.format(hex_id=self._id_to_hex(track_id)),
                headers={
                    "Authorization": f"Bearer {self._cached_token}",
                    "Accept": "application/json",
                },
                timeout=10,
            )
            return str(resp.json()["album"]["name"]).strip() or None
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            log.debug("no album in the record of %s: %r", track_id, exc)
            return None

    def _fetch_track_metadata(self, track_id: str, album: str | None = None) -> TrackInfo:
        """Fetch metadata for a single track from its embed page.

        `album` is the album name when the caller already has it.
        """
        url = self._EMBED_TRACK_URL.format(track_id=track_id)
        data = self._fetch_embed_data(url)
        entity = self._extract_entity(data)

        title = entity.get("name") or entity.get("title") or "Unknown Track"

        # Artists can be in different formats
        artists_data = entity.get("artists", [])
        if isinstance(artists_data, list):
            artists = ", ".join(a.get("name", "") for a in artists_data if isinstance(a, dict))
        else:
            artists = entity.get("subtitle", "")

        preview_url = None
        audio_preview = entity.get("audioPreview", {})
        if isinstance(audio_preview, dict):
            preview_url = audio_preview.get("url")

        visual_identity = entity.get("visualIdentity")
        cover_sizes = image_sizes(
            visual_identity.get("image") if isinstance(visual_identity, dict) else None
        )
        cover_url = pick_image(cover_sizes)

        # Extract release date properly
        release_date = None
        rd = entity.get("releaseDate")
        if isinstance(rd, dict):
            release_date = rd.get("isoString", "")[:10]  # YYYY-MM-DD
        elif isinstance(rd, str):
            release_date = rd

        # The embed JSON for a single track has never included album
        # (verified empirically across all currently-tested tracks); fall
        # straight to the og:description scrape with no need for the
        # `if entity.get("album")` branch that was sitting here dead.
        album = (
            album
            or self._fetch_track_album_from_page(track_id)
            or self._fetch_track_album_from_record(track_id)
        )

        return TrackInfo(
            id=track_id,
            title=str(title),
            artists=str(artists),
            album=album,
            release_date=release_date,
            cover_url=cover_url,
            duration_ms=entity.get("duration"),
            preview_url=preview_url,
            raw=dict(entity),
            cover_sizes=cover_sizes,
        )

    def validate_playlist(self, playlist_id: str) -> bool:
        """Quick validation using oEmbed API (no full data fetch)."""
        try:
            params = {"url": f"https://open.spotify.com/playlist/{playlist_id}"}
            resp = self._session.get(self._OEMBED_URL, params=params, timeout=10)
            return resp.status_code == 200
        except Exception:
            return False

    def get_track(self, track_id: str) -> TrackInfo:
        """Get metadata for a single track.

        Args:
            track_id: Spotify track ID

        Returns:
            TrackInfo with track metadata

        Raises:
            SpotifyDownAPIError: If track cannot be fetched
        """
        return self._fetch_track_metadata(track_id)


# Legacy class kept for compatibility - redirects to embed API
class SpotifyDownAPI:
    """Legacy wrapper - spotifydown mirrors are dead.

    This class is kept for API compatibility but now raises errors
    since all spotifydown endpoints are non-functional.
    """

    def __init__(self, **kwargs) -> None:
        pass

    def get_playlist_metadata(self, playlist_id: str) -> PlaylistInfo:
        raise SpotifyDownAPIError(
            "spotifydown mirrors are no longer functional. Use SpotifyEmbedAPI instead."
        )

    def iter_playlist_tracks(self, playlist_id: str) -> Iterator[TrackInfo]:
        raise SpotifyDownAPIError(
            "spotifydown mirrors are no longer functional. Use SpotifyEmbedAPI instead."
        )

    def get_track_download_link(self, track_id: str) -> str | None:
        raise SpotifyDownAPIError(
            "spotifydown mirrors are no longer functional. "
            "Use yt-dlp YouTube search for audio downloads."
        )

    def get_track_youtube_id(self, track_id: str) -> str | None:
        raise SpotifyDownAPIError(
            "spotifydown mirrors are no longer functional. "
            "Use yt-dlp YouTube search for audio downloads."
        )


# Legacy class kept for compatibility - token endpoint is blocked
class SpotifyPublicAPI:
    """Legacy wrapper - Spotify's anonymous token endpoint is blocked.

    This class is kept for API compatibility but now raises errors
    since the /get_access_token endpoint returns 403.
    """

    def __init__(self, **kwargs) -> None:
        pass

    def get_playlist_metadata(self, playlist_id: str) -> PlaylistInfo:
        raise SpotifyDownAPIError(
            "Spotify's anonymous token endpoint is blocked. Use SpotifyEmbedAPI instead."
        )

    def iter_playlist_tracks(self, playlist_id: str) -> Iterator[TrackInfo]:
        raise SpotifyDownAPIError(
            "Spotify's anonymous token endpoint is blocked. Use SpotifyEmbedAPI instead."
        )


class PlaylistClient:
    """High-level client for fetching Spotify playlist data.

    Uses multiple fallback methods:
    1. Embed page API (primary) - fast, up to 100 tracks
    2. spclient API - for full track list on large playlists
    3. Individual track embeds - for metadata on tracks beyond 100
    """

    def __init__(
        self,
        *,
        session: requests.Session | None = None,
        base_urls: Sequence[str] | None = None,  # Ignored - kept for compatibility
    ) -> None:
        self._session = session or requests.Session()
        self._embed_api = SpotifyEmbedAPI(session=self._session)

    def get_playlist_metadata(
        self, playlist_id: str, content_type: str = "playlist"
    ) -> PlaylistInfo:
        """Get playlist or album metadata (`content_type`: playlist | album)."""
        return self._embed_api.get_playlist_metadata(playlist_id, content_type=content_type)

    def iter_playlist_tracks(
        self,
        playlist_id: str,
        content_type: str = "playlist",
        skip_ids: frozenset[str] | set[str] | None = None,
        on_total: Callable[[int], None] | None = None,
    ) -> Iterator[TrackInfo]:
        """Iterate over all playlist or album tracks (`content_type`: playlist | album).

        For large playlists (>100 tracks), automatically uses fallback
        methods to retrieve complete track list. `skip_ids` omits tracks
        already downloaded in a prior run (resume support), `on_total` gets the
        number of tracks to come.
        """
        yield from self._embed_api.iter_playlist_tracks(
            playlist_id, content_type=content_type, skip_ids=skip_ids, on_total=on_total
        )

    def validate_playlist(self, playlist_id: str) -> bool:
        """Quick validation that a playlist exists."""
        return self._embed_api.validate_playlist(playlist_id)

    def get_track_download_link(self, track_id: str) -> str | None:
        """No longer available - spotifydown is dead.

        Use yt-dlp YouTube search instead.
        """
        return None

    def get_track_youtube_id(self, track_id: str) -> str | None:
        """No longer available - spotifydown is dead.

        Use yt-dlp YouTube search instead.
        """
        return None

    def get_track(self, track_id: str) -> TrackInfo:
        """Get metadata for a single track.

        Args:
            track_id: Spotify track ID

        Returns:
            TrackInfo with track metadata
        """
        return self._embed_api.get_track(track_id)


# Utility functions shared across desktop app and web backend


# Accepts three input shapes Spotify ships in the wild:
#   1. Canonical:       https://open.spotify.com/{type}/{id}
#   2. Locale-prefixed: https://open.spotify.com/intl-en/{type}/{id}
#   3. URI:             spotify:{type}:{id}
# Any trailing ?si=... query params are tolerated.
_SPOTIFY_ID_RE = re.compile(
    r"(?:https?://open\.spotify\.com/(?:intl-[a-z]{2,}/)?|spotify:)"
    r"(?P<type>playlist|track|album)[/:](?P<id>[a-zA-Z0-9]+)"
)


def _match_spotify(url: str, expected_type: str | None = None) -> tuple[str, str]:
    if not url:
        raise ValueError("Empty Spotify URL.")
    match = _SPOTIFY_ID_RE.search(url)
    if not match:
        raise ValueError("Invalid Spotify URL.")
    url_type = match.group("type")
    if expected_type and url_type != expected_type:
        raise ValueError(f"Invalid Spotify {expected_type} URL.")
    return url_type, match.group("id")


def extract_playlist_id(url: str) -> str:
    """Extract playlist ID from any supported Spotify URL or URI form."""
    try:
        _, pid = _match_spotify(url, expected_type="playlist")
    except ValueError as exc:
        raise ValueError("Invalid Spotify playlist URL.") from exc
    return pid


def extract_track_id(url: str) -> str:
    """Extract track ID from any supported Spotify URL or URI form."""
    try:
        _, tid = _match_spotify(url, expected_type="track")
    except ValueError as exc:
        raise ValueError("Invalid Spotify track URL.") from exc
    return tid


def extract_album_id(url: str) -> str:
    """Extract album ID from any supported Spotify URL or URI form."""
    try:
        _, aid = _match_spotify(url, expected_type="album")
    except ValueError as exc:
        raise ValueError("Invalid Spotify album URL.") from exc
    return aid


def detect_spotify_url_type(url: str) -> tuple[str, str]:
    """Detect whether the input is a playlist, album, or track and return (type, id).

    Accepts canonical `https://open.spotify.com/{type}/{id}` URLs, locale
    `/intl-xx/` prefixed URLs, and `spotify:{type}:{id}` URIs. Trailing query
    params are tolerated.
    """
    try:
        return _match_spotify(url)
    except ValueError as exc:
        raise ValueError("Invalid Spotify URL. Must be a track, playlist, or album URL.") from exc


# one inside another address, or with more behind it, is not a short link
_SHORT_LINK_RE = re.compile(
    r"(?<![\w/?&=#@])https?://(spotify\.(?:app\.)?link/[\w-]+)(?![/.]?[\w%@-])", re.ASCII
)


def has_short_link(text: str) -> bool:
    """Whether resolve_short_links would have to ask Spotify about this text."""
    return bool(_SHORT_LINK_RE.search(text))


def resolve_short_links(text: str, *, session: requests.Session | None = None) -> str:
    """The text with every short link in it replaced by the full link it stands for.

    Spotify's phone app shares them for some people, at spotify.link or spotify.app.link.
    One that leads to no playlist, album or track stays as it is, to be refused like any
    other link. Raises SpotifyDownAPIError with the reason when Spotify can't be asked.
    """
    if not has_short_link(text):
        return text
    session = session or requests.Session()
    links = dict.fromkeys(_SHORT_LINK_RE.findall(text))
    full = {link: _full_link(link, session) for link in links}
    return _SHORT_LINK_RE.sub(lambda found: full[found[1]] or found[0], text)


def _full_link(link: str, session: requests.Session) -> str | None:
    url = f"https://{link}"
    try:
        # without a browser's headers, which would get the phone app's address instead
        response = session.get(url, allow_redirects=False, timeout=10)
    except requests.RequestException as exc:
        log.warning("spotify unreachable: %s", exc)
        raise NetworkError(_UNREACHABLE) from exc
    location = response.headers.get("Location", "")
    log.info("short link %s: HTTP %d %s", url, response.status_code, location.partition("?")[0])
    _raise_if_refused(response.status_code, url)
    if response.status_code >= 500:
        raise NetworkError(_UNREACHABLE)
    found = _SPOTIFY_ID_RE.match(location)
    return f"https://open.spotify.com/{found['type']}/{found['id']}" if found else None


# Characters reserved on Windows (the strictest of our three target platforms;
# macOS forbids only "/" and NUL, Linux only "/" and NUL). Removing the Windows
# set is therefore always safe everywhere.
# Ref: https://learn.microsoft.com/windows/win32/fileio/naming-a-file
_RESERVED_FILENAME_CHARS = '<>:"/\\|?*'

# Names Windows reserves for legacy DOS devices. A file named e.g. "NUL" or
# "NUL.mp3" is rejected ("NUL.txt" is equivalent to "NUL"). Compared case-
# insensitively against the part before the first dot.
_RESERVED_DEVICE_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
    # Windows also recognizes the ISO-8859-1 superscript digits as COM#/LPT#
    # digits, so COM(1-3)/LPT(1-3) are reserved too (added to the MS naming
    # docs 2024-08-28): learn.microsoft.com/windows/win32/fileio/naming-a-file
    | {f"COM{s}" for s in ("¹", "²", "³")}
    | {f"LPT{s}" for s in ("¹", "²", "³")}
)


def sanitize_filename(name: str, allow_spaces: bool = True) -> str:
    """Sanitize a string into a cross-platform-safe filename component.

    Removes only what is genuinely unsafe (Windows-reserved punctuation and
    control characters) and keeps everything else, including accented and
    non-Latin letters. The previous ASCII-only allowlist silently deleted any
    non-ASCII character, which mangled titles like "MONTAGEM BAILAO" (the "AO"
    is accented) and erased CJK titles to "Unknown" entirely.

    Rules applied, per the platform docs:
    - drop the Windows-reserved characters ``<>:"/\\|?*`` (superset of the
      macOS/Linux forbidden set, which is just "/" and NUL)
    - drop Unicode control characters (C0 incl. NUL, DEL, and C1)
    - trim leading/trailing spaces and dots (Windows rejects trailing dots and
      spaces; a leading dot would hide the file on Unix)
    - escape the Windows reserved DOS device names (CON, NUL, COM1, ...)

    refs:
    - Windows reserved chars/device names:
      https://learn.microsoft.com/windows/win32/fileio/naming-a-file
    - POSIX pathname rules (only "/" and NUL are forbidden on macOS/Linux):
      https://pubs.opengroup.org/onlinepubs/9699919799/basedefs/V1_chap03.html
    - Unicode NFC normalization (UAX #15): https://unicode.org/reports/tr15/

    Args:
        name: The string to sanitize
        allow_spaces: Whether to allow spaces in the result

    Returns:
        A sanitized string safe to use as a filename on Windows, macOS, and Linux.
    """
    # NFC keeps accented characters as single codepoints so the same title
    # yields the same filename across platforms (macOS historically uses NFD).
    normalized = unicodedata.normalize("NFC", name)
    sanitized = "".join(
        ch
        for ch in normalized
        if ch not in _RESERVED_FILENAME_CHARS and unicodedata.category(ch) != "Cc"
    )
    if not allow_spaces:
        sanitized = sanitized.replace(" ", "")
    # Collapse runs of whitespace, then trim leading/trailing spaces and dots.
    sanitized = " ".join(sanitized.split()) if allow_spaces else sanitized.strip()
    sanitized = sanitized.strip(" .")
    if not sanitized:
        return "Unknown"
    # Escape Windows reserved device names (compared on the pre-extension base).
    if sanitized.split(".")[0].upper() in _RESERVED_DEVICE_NAMES:
        sanitized = f"_{sanitized}"
    return sanitized


def cap_filename(name: str, max_bytes: int = 250) -> str:
    """Cap a complete filename (incl. extension) to a length valid everywhere.

    The per-component limit is 255 bytes on ext4 (the strictest in bytes), 255
    UTF-8 bytes on APFS, and 255 UTF-16 units on NTFS/HFS+; capping at 250 UTF-8
    bytes satisfies all three with margin. Real song/artist titles never reach
    this - only pathological or troll-length titles, which would otherwise fail
    to write with ENAMETOOLONG and silently drop the track. Truncates on a
    codepoint boundary, preserves the extension, and re-trims trailing space/dot
    so the cut can't reintroduce a Windows-invalid trailing character.

    refs: POSIX NAME_MAX https://pubs.opengroup.org/onlinepubs/9699919799/basedefs/limits.h.html
    ; Linux per-fs filename limit https://man7.org/linux/man-pages/man7/inode.7.html
    """
    if len(name.encode("utf-8")) <= max_bytes:
        return name
    stem, dot, ext = name.rpartition(".")
    # only treat a short, space-free trailing token as a real extension
    if not dot or not ext or len(ext) > 10 or " " in ext:
        stem, ext = name, ""
    suffix = f".{ext}" if ext else ""
    budget = max(1, max_bytes - len(suffix.encode("utf-8")))
    stem = stem.encode("utf-8")[:budget].decode("utf-8", "ignore").rstrip(" .")
    return f"{stem}{suffix}" if stem else f"file{suffix}"


__all__ = [
    "ExtractionError",
    "NetworkError",
    "PlaylistClient",
    "PlaylistInfo",
    "RateLimitError",
    "SpotifyDownAPI",
    "SpotifyDownAPIError",
    "SpotifyEmbedAPI",
    "SpotifyPublicAPI",
    "TrackInfo",
    "cap_filename",
    "detect_spotify_url_type",
    "extract_album_id",
    "extract_playlist_id",
    "extract_track_id",
    "has_short_link",
    "resolve_short_links",
    "sanitize_filename",
]
