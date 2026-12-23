"""Flask backend for Sunnify web client.

Lightweight API that fetches Spotify metadata without downloading.
Optimized for free-tier hosting (512MB RAM, 0.1 CPU).

For actual MP3 downloads, use the desktop app.
"""

from __future__ import annotations

import gc
import os
import sys
import time
from pathlib import Path

from flask import Flask, jsonify, request
from flask_cors import CORS
from werkzeug.exceptions import RequestEntityTooLarge

# Add parent directory to path for spotifydown_api import
ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from spotifydown_api import (  # noqa: E402
    ContentUnavailableError,
    PlaylistClient,
    RateLimitError,
    ShortListingError,
    SpotifyDownAPIError,
    SpotifyEmbedAPI,
    detect_spotify_url_type,
)

app = Flask(__name__)
CORS(app)
# a scrape request is one url; refuse anything bigger before it is read into memory
# ref: https://flask.palletsprojects.com/en/stable/config/#MAX_CONTENT_LENGTH
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024

# the page gives up after 90 s, and waking the free instance can take 50 of them
LOOKUP_SECONDS = 25

NOT_A_LINK = "This is not a link to a Spotify playlist, album or track."


@app.after_request
def _no_sniffing(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    return response


# Reusable client (saves memory on repeated requests)
_playlist_client: PlaylistClient | None = None


def get_playlist_client() -> PlaylistClient:
    """Get or create a playlist client (singleton pattern for memory efficiency)."""
    global _playlist_client
    if _playlist_client is None:
        _playlist_client = PlaylistClient()
    return _playlist_client


@app.route("/api/scrape-playlist", methods=["POST"])
def scrape_playlist():
    """Fetch Spotify playlist/track metadata (no downloads).

    This endpoint is optimized for free-tier hosting:
    - No file downloads (saves CPU/memory/disk)
    - No yt-dlp/FFmpeg processing
    - Just returns metadata for the frontend to display

    Request body:
        {"playlistUrl": "https://open.spotify.com/playlist/..."}

    Response:
        {"event": "complete", "data": {"playlistName": "...", "tracks": [...], "notice": ""}}
    """
    stop_at = time.monotonic() + LOOKUP_SECONDS
    try:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"event": "error", "data": {"message": "Invalid request body"}}), 400

        spotify_url = data.get("playlistUrl")
        if not isinstance(spotify_url, str) or not spotify_url.strip():
            return jsonify({"event": "error", "data": {"message": "No URL provided"}}), 400
        spotify_url = spotify_url.strip()

        # Detect URL type
        url_type, item_id = detect_spotify_url_type(spotify_url)

        if url_type == "unknown" or not item_id:
            return (
                jsonify({"event": "error", "data": {"message": NOT_A_LINK}}),
                400,
            )

        client = get_playlist_client()
        tracks: list[dict] = []
        notice = ""

        if url_type == "track":
            # Single track
            api = SpotifyEmbedAPI()
            track = api.get_track(item_id)
            tracks.append(
                {
                    "id": track.spotify_id,
                    "title": track.title,
                    "artists": track.artists,
                    "album": track.album or "",
                    "cover": track.cover_url or "",
                    "releaseDate": track.release_date or "",
                    "downloadLink": "",  # No server-side downloads
                }
            )
            playlist_name = f"{track.title} - {track.artists}"

        else:
            # Playlist or album (album reuses the same embed-parsing path).
            metadata = client.get_playlist_metadata(item_id, content_type=url_type)
            playlist_name = f"{metadata.name} - {metadata.owner or 'Unknown'}"
            playlist_cover = metadata.cover_url or ""
            unnamed = 0

            # Fetch tracks with memory-efficient iteration
            try:
                for track in client.iter_playlist_tracks(item_id, content_type=url_type):
                    # the first 100 come with the page, each later one costs its own requests
                    if len(tracks) >= 100 and time.monotonic() > stop_at:
                        notice = (
                            f"Only the first {len(tracks)} tracks are shown, because reading the "
                            f"rest would take too long. The desktop app reads the whole {url_type}."
                        )
                        break

                    if getattr(track, "stand_in", False):
                        unnamed += 1

                    # Use track cover if available, otherwise fall back to playlist cover
                    cover = track.cover_url or playlist_cover
                    tracks.append(
                        {
                            "id": track.spotify_id,
                            "title": track.title,
                            "artists": track.artists,
                            "album": track.album or "",
                            "cover": cover,
                            "releaseDate": track.release_date or "",
                            "downloadLink": "",  # No server-side downloads
                        }
                    )

                    # Memory management for large playlists
                    if len(tracks) % 50 == 0:
                        gc.collect()
            except ShortListingError:
                notice = (
                    f"Spotify listed only the first {len(tracks)} tracks. "
                    f"If the {url_type} is longer, try again in a few minutes."
                )

            if unnamed:
                notice = f"{notice} Spotify gave no name for {unnamed} of these tracks.".lstrip()

        # Final cleanup
        gc.collect()

        return jsonify(
            {
                "event": "complete",
                "data": {
                    "playlistName": playlist_name,
                    "tracks": tracks,
                    "notice": notice,
                },
            }
        )

    except RequestEntityTooLarge:
        return jsonify({"event": "error", "data": {"message": "Request body too large"}}), 413
    except ValueError:
        # bad/unsupported spotify url is client input error, not a server fault
        return jsonify({"event": "error", "data": {"message": NOT_A_LINK}}), 400
    except SpotifyDownAPIError as exc:
        # log the detail server-side; don't leak exception internals to the client
        app.logger.exception("spotify api error during scrape")
        # not 502 or 504: the proxy in front of render puts its own page in their place
        status = 503
        if isinstance(exc, ContentUnavailableError):
            status = 404
            message = (
                "Spotify has no public page for this link. It may be private, deleted "
                "or not available in the server's region."
            )
        elif isinstance(exc, RateLimitError):
            message = "Spotify is limiting requests right now. Try again in a few minutes."
        else:
            message = (
                "Spotify did not send the data for this link. Try again in a few "
                "minutes, or use the desktop app."
            )
        return jsonify({"event": "error", "data": {"message": message}}), status
    except Exception:
        app.logger.exception("unexpected error during scrape")
        return jsonify({"event": "error", "data": {"message": "Internal server error"}}), 500


@app.route("/api/health")
def health_check():
    """Health check endpoint for monitoring."""
    return jsonify({"status": "ok", "mode": "metadata-only"})


@app.route("/")
def index():
    """Root endpoint with API info."""
    return jsonify(
        {
            "name": "Sunnify API",
            "version": "2.11.1",
            "mode": "metadata-only",
            "description": "Fetches Spotify metadata. For MP3 downloads, use the desktop app.",
            "endpoints": {
                "POST /api/scrape-playlist": "Fetch playlist/track metadata",
                "GET /api/health": "Health check",
            },
        }
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    # the dev server stays on this machine unless HOST says otherwise; production runs gunicorn
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=port, debug=False)
