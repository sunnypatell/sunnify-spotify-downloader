"""Utility script that probes all Spotify endpoints and yt-dlp.

Tests:
1. Embed page API (primary) - /embed/playlist/{id}
2. spclient API (fallback for large playlists)
3. oEmbed API (quick validation)
4. Track-page album scrape (og:description via facebookexternalhit UA, v2.0.9)
5. YouTube's search via yt-dlp (ytsearch1, the results page alone): the bot check
   is on videos, so this one answers on any network
6. YouTube real download selector (ytsearch5 + MusicScraper._select_youtube_match,
   i.e. the actual title/artist/duration matching the app uses since v2.0.9)
7. A real download through MusicScraper's own code path, of a video YouTube also
   serves to datacenter addresses, which CI runners have (v2.4.1)
8. The retry client set still names clients yt-dlp ships (v2.4.1), and still
   gets an audio stream when it is asked without the default client
9. Spotify's unavailable-page shape still tells itself apart from content,
   so the region/private error message keeps firing correctly (v2.4.1)

Checks 7-9 exist because each of them broke silently once: they fail loudly
here instead of turning into a user's bug report.

YouTube refuses some addresses every video, so checks 7 and 8 can fail on one
runner with nothing broken. The weekly workflow asks from several.
"""

from __future__ import annotations

import contextlib
import json
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# this script prints ✓/✗; a legacy windows code page can't encode them
if sys.platform == "win32":
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(Exception):
            stream.reconfigure(encoding="utf-8", errors="replace")

from yt_dlp import YoutubeDL

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Import the real download selector so the YouTube check exercises the same
# path the app does (ytsearch5 + title/artist/duration filter), not a stale
# ytsearch1 top-hit. Bare instance avoids spinning up the QThread/Qt stack.
from Spotify_Downloader import MusicScraper, _retry_player_clients  # noqa: E402
from spotifydown_api import (  # noqa: E402
    ContentUnavailableError,
    PlaylistClient,
    SpotifyDownAPIError,
    SpotifyEmbedAPI,
    TrackInfo,
)


@dataclass
class EndpointResult:
    name: str
    url: str
    method: str
    ok: bool
    status_code: int | None
    notes: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "url": self.url,
            "method": self.method,
            "ok": self.ok,
            "status_code": self.status_code,
            "notes": self.notes,
        }


# what the client puts in for a field spotify's page no longer carries
_PLACEHOLDERS = {"", "Unknown Track", "Unknown Artist"}
_SONG = TrackInfo(
    id="4PTG3Z6ehGkBFwjybzWkR8",
    title="Never Gonna Give You Up",
    artists="Rick Astley",
    album=None,
    release_date=None,
    cover_url=None,
    duration_ms=213_573,
    preview_url=None,
    raw={},
)
# served to CI runners too, where most others (the song's own included) get the bot check
_OPEN_VIDEO = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def listing_problem(tracks: list[TrackInfo]) -> str | None:
    """Why a track listing can't be trusted, or None: the client fills gaps instead of raising."""
    if not tracks:
        return "the playlist page listed no tracks (Spotify may have changed its embed page)"
    for track in tracks:
        if (track.title or "").strip() in _PLACEHOLDERS:
            return "a track came back without its title (Spotify may have renamed the field)"
        if (track.artists or "").strip() in _PLACEHOLDERS:
            return f"'{track.title}' came back without its artists (Spotify may have renamed the field)"
    return None


def summarize_playlist(
    metadata_title: str,
    metadata_owner: str | None,
    track_titles: list[str],
) -> str:
    owner_text = f" by {metadata_owner}" if metadata_owner else ""
    sample_text = ", ".join(track_titles or ["<no tracks returned>"])
    return f"Playlist '{metadata_title}'{owner_text}. Sample tracks: {sample_text}"


def check_embed_api(
    api: SpotifyEmbedAPI, playlist_id: str
) -> tuple[EndpointResult, TrackInfo | None]:
    """Check the Spotify embed page API."""
    try:
        metadata = api.get_playlist_metadata(playlist_id)
        sample: list[TrackInfo] = []
        for track in api.iter_playlist_tracks(playlist_id):
            sample.append(track)
            if len(sample) >= 3:
                break
        problem = listing_problem(sample)
        return (
            EndpointResult(
                name="spotify_embed_api",
                url=f"https://open.spotify.com/embed/playlist/{playlist_id}",
                method="GET",
                ok=problem is None,
                status_code=200,
                notes=problem
                or summarize_playlist(metadata.name, metadata.owner, [t.title for t in sample]),
            ),
            sample[0] if sample else None,
        )
    except SpotifyDownAPIError as exc:
        return (
            EndpointResult(
                name="spotify_embed_api",
                url=f"https://open.spotify.com/embed/playlist/{playlist_id}",
                method="GET",
                ok=False,
                status_code=None,
                notes=str(exc),
            ),
            None,
        )


def check_playlist_client(
    client: PlaylistClient,
    playlist_id: str,
) -> tuple[EndpointResult, TrackInfo | None]:
    """Check the high-level PlaylistClient."""
    try:
        metadata = client.get_playlist_metadata(playlist_id)
        sample: list[TrackInfo] = []
        for track in client.iter_playlist_tracks(playlist_id):
            sample.append(track)
            if len(sample) >= 3:
                break
        problem = listing_problem(sample)
        return (
            EndpointResult(
                name="playlist_client",
                url=f"PlaylistClient for {playlist_id}",
                method="GET",
                ok=problem is None,
                status_code=200,
                notes=problem
                or summarize_playlist(metadata.name, metadata.owner, [t.title for t in sample]),
            ),
            sample[0] if sample else None,
        )
    except SpotifyDownAPIError as exc:
        return (
            EndpointResult(
                name="playlist_client",
                url=f"PlaylistClient for {playlist_id}",
                method="GET",
                ok=False,
                status_code=None,
                notes=str(exc),
            ),
            None,
        )


def check_youtube_search(query: str) -> EndpointResult:
    """Check that YouTube's search answers through yt-dlp.

    Only the results page is asked for. Opening the top hit as well made this fail
    wherever YouTube bot-gates videos, and the checks below open videos anyway.
    """
    search = f"ytsearch1:{query}"
    try:
        with YoutubeDL({"quiet": True, "extract_flat": True}) as ydl:
            found = list(ydl.extract_info(search, download=False).get("entries") or [])
        ok = bool(found)
        notes = (
            f"'{query}' finds {found[0].get('title')} ({found[0].get('url')})"
            if ok
            else "YouTube's search came back empty"
        )
    except Exception as exc:  # pragma: no cover - diagnostic script
        ok, notes = False, str(exc)
    return EndpointResult("youtube_search", search, "yt-dlp", ok, None, notes)


def check_youtube_match(track: TrackInfo) -> EndpointResult:
    """Check the REAL download selector: ytsearch5 + _select_youtube_match.

    This is what the app actually runs since v2.0.9 (title + artist + duration
    filtering), so it's the meaningful "can we still resolve audio" signal -
    unlike a bare ytsearch1 top-hit, which can pass while the real selector
    rejects everything (or vice versa).
    """
    search = f"ytsearch5:{track.title} {track.artists} audio"
    # the real object, built the way the app builds it, so the probe can't drift from it
    matcher = MusicScraper()
    duration_s = (track.duration_ms / 1000) if track.duration_ms else None
    try:
        url = matcher._select_youtube_match(
            search,
            duration_s,
            expected_title=track.title,
            expected_artists=track.artists,
        )
        if url:
            return EndpointResult(
                name="youtube_match_selector",
                url=search,
                method="yt-dlp",
                ok=True,
                status_code=None,
                notes=f"Track '{track.title}' matched by real selector -> {url}",
            )
        return EndpointResult(
            name="youtube_match_selector",
            url=search,
            method="yt-dlp",
            ok=False,
            status_code=None,
            notes=(
                f"Track '{track.title}' returned no match from _select_youtube_match "
                "(title/artist/duration filter rejected all candidates)"
            ),
        )
    except Exception as exc:  # pragma: no cover - diagnostic script
        return EndpointResult(
            name="youtube_match_selector",
            url=search,
            method="yt-dlp",
            ok=False,
            status_code=None,
            notes=str(exc),
        )


def check_track_album_scrape(api: SpotifyEmbedAPI, track_ids: list[str]) -> EndpointResult:
    """Check the v2.0.9 album scrape: og:description on the track page via the
    facebookexternalhit UA. This is a live external dependency now (single-track
    downloads get their album tag from here), so it earns its own probe.

    Any one of the songs will do: Spotify can fail to serve a single song's page
    (HTTP 500 across parts of the US in december 2026) while all others are fine.
    The song's record is what the app asks then, so it has to answer as well.
    """
    try:
        album = next(filter(None, map(api._fetch_track_album_from_page, track_ids)), None)
        notes = (
            f"Album resolved from og:description: {album}"
            if album
            else f"No album in og:description for any of {len(track_ids)} songs "
            "(Spotify may have changed the track page HTML)"
        )
        if not api._fetch_track_album_from_record(track_ids[0]):
            album, notes = None, "No album in the song's record, which stands in for a failed page"
    except Exception as exc:  # pragma: no cover - diagnostic script
        album, notes = None, str(exc)
    return EndpointResult(
        name="track_album_scrape",
        url="https://open.spotify.com/track/{id}",
        method="GET",
        ok=bool(album),
        status_code=200 if album else None,
        notes=notes,
    )


def check_large_playlist_fallback(client: PlaylistClient, playlist_id: str) -> EndpointResult:
    """Check that large playlists work with spclient fallback."""
    try:
        metadata = client.get_playlist_metadata(playlist_id)
        track_count = 0
        for _ in client.iter_playlist_tracks(playlist_id):
            track_count += 1
        # the count the page reports falls to the cap along with the listing, so it proves nothing
        complete = track_count > SpotifyEmbedAPI._EMBED_PAGE_CAP
        notes = (
            f"Retrieved all {track_count} tracks (expected {metadata.track_count})"
            if complete
            else f"Retrieved {track_count} tracks, no more than the embed page lists: spclient "
            "added nothing, so longer playlists are being cut short"
        )
        return EndpointResult(
            name="large_playlist_fallback",
            url=f"spclient + individual embeds for {playlist_id}",
            method="GET",
            ok=complete,
            status_code=200,
            notes=notes,
        )
    except Exception as exc:
        return EndpointResult(
            name="large_playlist_fallback",
            url=f"spclient fallback for {playlist_id}",
            method="GET",
            ok=False,
            status_code=None,
            notes=str(exc),
        )


def check_oembed_validation(client: PlaylistClient, playlist_id: str) -> EndpointResult:
    """Check the oEmbed validation endpoint."""
    try:
        is_valid = client.validate_playlist(playlist_id)
        return EndpointResult(
            name="oembed_validation",
            url=f"https://open.spotify.com/oembed?url=...{playlist_id}",
            method="GET",
            ok=is_valid,
            status_code=200 if is_valid else None,
            notes="Playlist validation successful" if is_valid else "Validation failed",
        )
    except Exception as exc:
        return EndpointResult(
            name="oembed_validation",
            url=f"oEmbed for {playlist_id}",
            method="GET",
            ok=False,
            status_code=None,
            notes=str(exc),
        )


def check_real_download(scraper: MusicScraper) -> EndpointResult:
    """Download a track through the app's own code, end to end.

    Deliberately calls MusicScraper.download_track_audio rather than
    reimplementing the strategy: the checker cannot drift from the app if
    it runs the app. That covers the default client attempt, the retry client
    set, and the FFmpeg postprocessing in one result. Only the pick is fixed:
    it has its own check above, and here it could land on a refused upload.

    Individual attempts failing is normal and is the whole reason a retry
    exists - YouTube 403s the default path on some videos from some IPs.
    Only "no audio at all" is a real alarm, so only that fails this check.
    """

    def result(ok: bool, notes: str) -> EndpointResult:
        return EndpointResult("youtube_real_download", _OPEN_VIDEO, "MusicScraper", ok, None, notes)

    # nothing to offer once the video is excluded, or the app would ask for it forever
    scraper._select_youtube_match = lambda *_a, exclude=(), **_k: None if exclude else _OPEN_VIDEO
    with tempfile.TemporaryDirectory() as tmp:
        destination = str(Path(tmp) / "probe.mp3")
        try:
            landed = scraper.download_track_audio(f"ytsearch5:{_SONG.title}", destination)
        except Exception as exc:
            return result(
                False, f"App download path failed: {type(exc).__name__}: {str(exc)[:140]}"
            )
        if not landed or not Path(landed).exists():
            return result(False, "App download path reported success but produced no audio file")
        size = Path(landed).stat().st_size
    if size <= 100_000:  # a truncated or silent stub is not a download
        return result(False, f"Suspiciously small file: {size} bytes")
    return result(True, f"{Path(landed).name}, {size} bytes")


def check_retry_clients(scraper: MusicScraper) -> EndpointResult:
    """The retry clients must still be shipped by yt-dlp, and still serve audio.

    A retired name is dropped at runtime without a sound. A name can also outlive
    its use: the set passed on names alone while all it could fetch was the
    soundtrack of a 360p video, so this asks it for an audio-only stream.
    """
    from Spotify_Downloader import _RETRY_CLIENTS

    def result(ok: bool, notes: str) -> EndpointResult:
        names = ",".join(_RETRY_CLIENTS)
        return EndpointResult("youtube_retry_clients", names, "yt-dlp", ok, None, notes)

    live = _retry_player_clients()
    retired = [name for name in _RETRY_CLIENTS if name not in live]
    if retired:
        return result(
            False, f"RETIRED by yt-dlp, recovery path shrinking: {retired} (live: {list(live)})"
        )
    shipped = f"all {len(live)} retry clients still shipped by yt-dlp"
    with tempfile.TemporaryDirectory() as tmp:
        opts = {
            "format": "bestaudio",
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "test": True,  # the first 10 KB prove the stream is served
            "outtmpl": str(Path(tmp) / "probe.%(ext)s"),
            "extractor_args": {"youtube": {"player_client": list(live)}},
        }
        try:
            with scraper._youtube(opts) as ydl:
                info = ydl.extract_info(_OPEN_VIDEO)
        except Exception as exc:
            return result(False, f"{shipped}, but none serves an audio stream: {str(exc)[:160]}")
    return result(True, f"{shipped}, and they serve audio (format {info.get('format_id')})")


def check_cookie_solver() -> EndpointResult:
    """The bundled challenge solver must match the one yt-dlp vendors.

    yt-dlp rejects a solver whose major.minor differs, which silently breaks
    youtube cookies (the only path that runs it) while everything else passes.
    """
    try:
        import yt_dlp_ejs
        from yt_dlp.extractor.youtube.jsc._builtin.vendor import VERSION
    except Exception as exc:
        return EndpointResult(
            "youtube_cookie_solver", "yt-dlp-ejs", "introspection", False, None, str(exc)
        )
    ok = yt_dlp_ejs.version.split(".")[:2] == VERSION.split(".")[:2]
    return EndpointResult(
        "youtube_cookie_solver",
        "yt-dlp-ejs",
        "introspection",
        ok,
        None,
        f"yt-dlp-ejs {yt_dlp_ejs.version} matches the {VERSION} yt-dlp expects"
        if ok
        else f"yt-dlp-ejs {yt_dlp_ejs.version} but yt-dlp expects {VERSION}: relock both together",
    )


def check_lyrics_service() -> EndpointResult:
    """The opt-in lyrics lookup, through the app's own client, on a song LRCLIB has held for years.

    Lyrics fail soft by design: a changed endpoint or a refused client leaves files
    without lyrics and says nothing, so this is the only place it would show.
    """
    import lyrics
    from Spotify_Downloader import __version__

    text = lyrics.fetch_lyrics("Never Gonna Give You Up", "Rick Astley", app_version=__version__)
    words = (text or "").casefold()
    ok = "never gonna give you up" in words and "[00:" not in words
    return EndpointResult(
        "lrclib_lyrics",
        lyrics.LRCLIB_SEARCH_URL,
        "GET",
        ok,
        None,
        f"found {len(text)} characters of plain lyrics for the probe song"
        if ok
        else f"no usable lyrics for the probe song (got {len(text or '')} characters): "
        "check https://lrclib.net/docs for changed endpoints or client rules",
    )


def check_unavailable_detection(api: SpotifyEmbedAPI, good_track_id: str) -> EndpointResult:
    """Spotify's error page must stay distinguishable from real content.

    Drives the region/private/removed message. If Spotify reshapes either
    page this stops discriminating, and users get a parser dump again.
    """
    url = "https://open.spotify.com/embed/track/0000000000000000000000"
    try:
        api.get_track("0000000000000000000000")
        return EndpointResult(
            "spotify_unavailable_detection",
            url,
            "GET",
            False,
            None,
            "Unavailable content did not raise ContentUnavailableError",
        )
    except ContentUnavailableError:
        pass
    except Exception as exc:
        return EndpointResult(
            "spotify_unavailable_detection",
            url,
            "GET",
            False,
            None,
            f"Unavailable content raised {type(exc).__name__} instead of ContentUnavailableError",
        )
    try:
        api.get_track(good_track_id)
    except Exception as exc:
        return EndpointResult(
            "spotify_unavailable_detection",
            url,
            "GET",
            False,
            None,
            f"FALSE POSITIVE: healthy track now raises {type(exc).__name__}: {exc}",
        )
    return EndpointResult(
        "spotify_unavailable_detection",
        url,
        "GET",
        True,
        None,
        "Error page raises ContentUnavailableError; healthy content unaffected",
    )


def main() -> int:
    playlist_id = "37i9dQZF1DXcBWIGoYBM5M"  # Spotify's "Today's Top Hits"
    large_playlist_id = "37i9dQZF1DX5Ejj0EkURtP"  # "All Out 2010s" - 150 tracks
    # the song above, then "Mr. Brightside" and "Blinding Lights"
    album_track_ids = [_SONG.id, "3n3Ppam7vgaVa1iaRUc9Lp", "0VjIjW4GlUZAMYd2vXMi3b"]

    embed_api = SpotifyEmbedAPI()
    playlist_client = PlaylistClient()

    results: list[EndpointResult] = []

    # Check embed API (primary method)
    embed_result, _ = check_embed_api(embed_api, playlist_id)
    results.append(embed_result)

    # Check PlaylistClient (high-level wrapper)
    client_result, _ = check_playlist_client(playlist_client, playlist_id)
    results.append(client_result)

    # Check oEmbed validation
    results.append(check_oembed_validation(playlist_client, playlist_id))

    # Check large playlist fallback (spclient + individual embeds)
    results.append(check_large_playlist_fallback(playlist_client, large_playlist_id))

    # Check the track-page album scrape (v2.0.9 og:description path)
    results.append(check_track_album_scrape(embed_api, album_track_ids))

    # Check YouTube's search (does it respond at all)
    results.append(check_youtube_search(f"{_SONG.title} {_SONG.artists}"))

    # Check the REAL download selector (ytsearch5 + _select_youtube_match)
    results.append(check_youtube_match(_SONG))

    # Check a whole download through the app's own code
    scraper = MusicScraper()
    results.append(check_real_download(scraper))

    # Staleness guards: these caught nothing when they didn't exist, which
    # is the point - each covers a path that degraded silently in the past.
    results.append(check_retry_clients(scraper))
    results.append(check_cookie_solver())
    results.append(check_unavailable_detection(embed_api, _SONG.id))
    results.append(check_lyrics_service())

    # Print summary
    print("\n" + "=" * 60)
    print("API STATUS SUMMARY")
    print("=" * 60)
    for result in results:
        status = "✓ OK" if result.ok else "✗ FAILED"
        print(f"\n{result.name}: {status}")
        print(f"  URL: {result.url}")
        print(f"  Notes: {result.notes[:100]}...")
    print("\n" + "=" * 60)

    # Output JSON
    print("\nJSON Output:")
    json.dump([result.as_dict() for result in results], sys.stdout, indent=2)
    sys.stdout.write("\n")

    # Return non-zero if any critical checks failed
    critical_checks = [
        "spotify_embed_api",
        "large_playlist_fallback",
        "track_album_scrape",
        "youtube_search",
        "youtube_match_selector",
        "youtube_real_download",
        "youtube_retry_clients",
        "youtube_cookie_solver",
        "spotify_unavailable_detection",
        "lrclib_lyrics",
    ]
    failed_critical = [r for r in results if r.name in critical_checks and not r.ok]
    return 1 if failed_critical else 0


if __name__ == "__main__":  # pragma: no cover - manual diagnostic
    raise SystemExit(main())
