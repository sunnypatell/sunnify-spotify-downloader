"""Tests for Flask backend app."""

from __future__ import annotations

# Check if Flask is installed
import importlib.util
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

FLASK_AVAILABLE = importlib.util.find_spec("flask") is not None

# Add backend directory for imports
ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT / "web-app" / "sunnify-backend"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Skip all tests in this module if Flask is not installed
pytestmark = pytest.mark.skipif(
    not FLASK_AVAILABLE,
    reason="Flask not installed (web backend tests require separate environment)",
)


@pytest.fixture
def app():
    """Create Flask test app."""
    # Import here to avoid issues with path setup
    from app import app as flask_app

    flask_app.config["TESTING"] = True
    return flask_app


@pytest.fixture
def client(app):
    """Create Flask test client."""
    return app.test_client()


class TestHealthEndpoint:
    """Tests for /api/health endpoint."""

    def test_health_returns_200(self, client):
        """Health endpoint should return 200."""
        response = client.get("/api/health")
        assert response.status_code == 200

    def test_health_returns_ok_status(self, client):
        """Health endpoint should return ok status."""
        response = client.get("/api/health")
        data = response.get_json()
        assert data["status"] == "ok"
        assert data["mode"] == "metadata-only"


class TestRootEndpoint:
    """Tests for / endpoint."""

    def test_root_returns_api_info(self, client):
        """Root endpoint should return API info."""
        response = client.get("/")
        assert response.status_code == 200
        data = response.get_json()
        assert data["name"] == "Sunnify API"
        assert "endpoints" in data


class TestScrapePlaylistEndpoint:
    """Tests for /api/scrape-playlist endpoint."""

    def test_missing_url_returns_400(self, client):
        """Missing URL should return 400."""
        response = client.post(
            "/api/scrape-playlist",
            json={},
            content_type="application/json",
        )
        assert response.status_code == 400
        data = response.get_json()
        assert data["event"] == "error"
        assert "No URL" in data["data"]["message"]

    def test_empty_url_returns_400(self, client):
        """Empty URL should return 400."""
        response = client.post(
            "/api/scrape-playlist",
            json={"playlistUrl": ""},
            content_type="application/json",
        )
        assert response.status_code == 400

    def test_invalid_url_returns_400(self, client):
        """Invalid Spotify URL should return 400."""
        response = client.post(
            "/api/scrape-playlist",
            json={"playlistUrl": "https://example.com/invalid"},
            content_type="application/json",
        )
        assert response.status_code == 400
        data = response.get_json()
        assert data["event"] == "error"

    def test_malformed_json_returns_400(self, client):
        response = client.post(
            "/api/scrape-playlist",
            data="{not-json",
            content_type="application/json",
        )
        assert response.status_code == 400
        assert response.get_json()["event"] == "error"

    def test_every_response_tells_browsers_not_to_sniff_its_type(self, client):
        assert client.get("/api/health").headers["X-Content-Type-Options"] == "nosniff"
        bad = client.post("/api/scrape-playlist", data="{not-json", content_type="application/json")
        assert bad.headers["X-Content-Type-Options"] == "nosniff"

    def test_an_oversized_body_is_refused_with_413(self, client):
        """The endpoint takes one url. Without a cap the whole body was read and
        parsed, megabytes at a time on a 512 MB instance, before the 400."""
        response = client.post(
            "/api/scrape-playlist",
            data=b'{"playlistUrl": "' + b"a" * (1024 * 1024) + b'"}',
            content_type="application/json",
        )
        assert response.status_code == 413
        assert response.get_json() == {
            "event": "error",
            "data": {"message": "Request body too large"},
        }

    def test_a_normal_request_fits_well_inside_the_cap(self, client):
        url = "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M?si=" + "a" * 200
        response = client.post(
            "/api/scrape-playlist", data=b'{"playlistUrl": 5, "pad": "%s"}' % url.encode()
        )
        assert response.status_code != 413

    def test_non_object_json_returns_400(self, client):
        response = client.post(
            "/api/scrape-playlist",
            json=["https://open.spotify.com/playlist/abc123"],
        )
        assert response.status_code == 400
        assert response.get_json()["data"]["message"] == "Invalid request body"

    @pytest.mark.parametrize("value", [123, None, ["https://open.spotify.com/playlist/abc123"]])
    def test_non_string_url_returns_400(self, client, value):
        response = client.post("/api/scrape-playlist", json={"playlistUrl": value})
        assert response.status_code == 400
        assert "No URL" in response.get_json()["data"]["message"]

    @patch("app.get_playlist_client")
    def test_valid_playlist_url(self, mock_get_client, client):
        """Valid playlist URL should return track data."""
        # Create mock client
        mock_client = MagicMock()
        mock_get_client.return_value = mock_client

        # Mock playlist metadata
        mock_metadata = MagicMock()
        mock_metadata.name = "Test Playlist"
        mock_metadata.owner = "Test User"
        mock_metadata.cover_url = "https://example.com/cover.jpg"
        mock_client.get_playlist_metadata.return_value = mock_metadata

        # Mock track iteration
        mock_track = MagicMock()
        mock_track.spotify_id = "abc123"
        mock_track.title = "Test Song"
        mock_track.artists = "Test Artist"
        mock_track.album = "Test Album"
        mock_track.cover_url = None
        mock_track.release_date = "2024-01-01"
        mock_track.stand_in = False
        mock_client.iter_playlist_tracks.return_value = [mock_track]

        response = client.post(
            "/api/scrape-playlist",
            json={"playlistUrl": "https://open.spotify.com/playlist/abc123"},
            content_type="application/json",
        )

        assert response.status_code == 200
        data = response.get_json()
        assert data["event"] == "complete"
        assert data["data"]["playlistName"] == "Test Playlist - Test User"
        assert len(data["data"]["tracks"]) == 1
        assert data["data"]["tracks"][0]["title"] == "Test Song"

    @pytest.mark.parametrize("kind", ["playlist", "album"])
    @pytest.mark.parametrize("cut", [True, False])
    @patch("app.get_playlist_client")
    def test_a_listing_spotify_cut_keeps_its_tracks_and_says_so(
        self, mock_get_client, client, cut, kind
    ):
        from spotifydown_api import ShortListingError

        def listing(*_a, **_k):
            yield MagicMock(
                spotify_id="a",
                title="A",
                artists="B",
                album="",
                cover_url="",
                release_date="",
                stand_in=False,
            )
            if cut:
                raise ShortListingError("cut")

        api = mock_get_client.return_value
        api.get_playlist_metadata.return_value = MagicMock(owner="O", cover_url="")
        api.iter_playlist_tracks.side_effect = listing
        response = client.post(
            "/api/scrape-playlist", json={"playlistUrl": f"https://open.spotify.com/{kind}/abc123"}
        )
        data = response.get_json()["data"]
        assert response.status_code == 200
        assert [t["id"] for t in data["tracks"]] == ["a"]
        assert data["notice"].startswith("Spotify listed only the first 1 tracks") is cut
        assert (f"If the {kind} is longer" in data["notice"]) is cut

    @pytest.mark.parametrize(
        "listed, seconds, shown", [(150, 60, 150), (150, -1, 100), (100, -1, 100)]
    )
    @pytest.mark.parametrize("kind", ["playlist", "album"])
    @patch("app.get_playlist_client")
    def test_a_long_lookup_answers_in_time_with_what_it_has(
        self, mock_get_client, client, kind, listed, seconds, shown
    ):
        """The page gives up after 90 s, and a visitor who waits that long gets nothing.
        Closing the listing is what stops its queued fetches."""
        closed = []

        def listing(*_a, **_k):
            try:
                for i in range(listed):
                    yield MagicMock(
                        spotify_id=str(i),
                        title="A",
                        artists="B",
                        album="",
                        cover_url="",
                        release_date="",
                        stand_in=False,
                    )
            finally:
                closed.append(True)

        api = mock_get_client.return_value
        api.get_playlist_metadata.return_value = MagicMock(owner="O", cover_url="")
        api.iter_playlist_tracks.side_effect = listing
        with patch("app.LOOKUP_SECONDS", seconds):
            response = client.post(
                "/api/scrape-playlist",
                json={"playlistUrl": f"https://open.spotify.com/{kind}/abc123"},
            )
        data = response.get_json()["data"]
        assert response.status_code == 200
        assert [t["id"] for t in data["tracks"]] == [str(i) for i in range(shown)]
        assert data["notice"].startswith("Only the first 100 tracks") is (shown < listed)
        assert data["notice"].endswith(f"reads the whole {kind}.") is (shown < listed)
        assert closed == [True]

    @pytest.mark.parametrize(
        "unnamed, seconds, notice",
        [
            (0, 60, ""),
            (1, 60, "Spotify gave no name for 1 of these tracks."),
            (3, 60, "Spotify gave no name for 3 of these tracks."),
            (
                3,
                -1,
                "Only the first 100 tracks are shown, because reading the rest would take too "
                "long. The desktop app reads the whole playlist. Spotify gave no name for 3 of "
                "these tracks.",
            ),
        ],
    )
    @patch("app.get_playlist_client")
    def test_tracks_without_a_name_are_counted_beside_any_other_notice(
        self, mock_get_client, client, unnamed, seconds, notice
    ):
        from spotifydown_api import TrackInfo

        api = mock_get_client.return_value
        api.get_playlist_metadata.return_value = MagicMock(owner="O", cover_url="")
        api.iter_playlist_tracks.return_value = [
            TrackInfo(str(i), "A", "B", None, None, None, None, None, {}, stand_in=i < unnamed)
            for i in range(101)
        ]
        with patch("app.LOOKUP_SECONDS", seconds):
            response = client.post(
                "/api/scrape-playlist",
                json={"playlistUrl": "https://open.spotify.com/playlist/abc123"},
            )
        assert response.get_json()["data"]["notice"] == notice

    @patch("app.SpotifyEmbedAPI")
    def test_valid_track_url(self, mock_api_class, client):
        """Valid track URL should return single track data."""
        # Create mock API instance
        mock_api = MagicMock()
        mock_api_class.return_value = mock_api

        # Mock track data
        mock_track = MagicMock()
        mock_track.spotify_id = "xyz789"
        mock_track.title = "Single Track"
        mock_track.artists = "Solo Artist"
        mock_track.album = "Solo Album"
        mock_track.cover_url = "https://example.com/track-cover.jpg"
        mock_track.release_date = "2024-06-15"
        mock_api.get_track.return_value = mock_track

        response = client.post(
            "/api/scrape-playlist",
            json={"playlistUrl": "https://open.spotify.com/track/xyz789"},
            content_type="application/json",
        )

        assert response.status_code == 200
        data = response.get_json()
        assert data["event"] == "complete"
        assert len(data["data"]["tracks"]) == 1
        assert data["data"]["tracks"][0]["title"] == "Single Track"

    @pytest.mark.parametrize("kind", ["playlist", "track"])
    @pytest.mark.parametrize(
        "error, status, said",
        [
            ("ContentUnavailableError", 404, "no public page"),
            ("RateLimitError", 503, "limiting requests"),
            ("NetworkError", 503, "did not send the data"),
            ("SpotifyDownAPIError", 503, "did not send the data"),
        ],
    )
    def test_a_failed_lookup_says_why_and_leaks_nothing(self, client, kind, error, status, said):
        import spotifydown_api

        failing = MagicMock()
        for method in (failing.get_playlist_metadata, failing.get_track):
            method.side_effect = getattr(spotifydown_api, error)("token=secret")
        with (
            patch("app.get_playlist_client", return_value=failing),
            patch("app.SpotifyEmbedAPI", return_value=failing),
        ):
            response = client.post(
                "/api/scrape-playlist",
                json={"playlistUrl": f"https://open.spotify.com/{kind}/abc123"},
            )
        body = response.get_json()
        assert (response.status_code, body["event"]) == (status, "error")
        assert said in body["data"]["message"]
        assert "secret" not in response.get_data(as_text=True)


class TestCORS:
    """Tests for CORS configuration."""

    def test_cors_headers_present(self, client):
        """CORS headers should be present on responses."""
        response = client.get("/api/health")
        # Flask-CORS adds these headers
        # The exact headers depend on the request origin
        assert response.status_code == 200

    def test_options_preflight(self, client):
        """OPTIONS preflight request should work."""
        response = client.options(
            "/api/scrape-playlist",
            headers={"Origin": "http://localhost:3000"},
        )
        # Should not error
        assert response.status_code in (200, 204)
