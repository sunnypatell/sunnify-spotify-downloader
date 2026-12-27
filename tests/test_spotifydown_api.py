"""Tests for spotifydown_api module."""

from __future__ import annotations

from dataclasses import replace

import pytest
import requests

from spotifydown_api import (
    ContentUnavailableError,
    ExtractionError,
    NetworkError,
    PlaylistClient,
    PlaylistInfo,
    RateLimitError,
    ShortListingError,
    SpotifyEmbedAPI,
    TrackInfo,
    _widest_image_url,
    detect_spotify_url_type,
    extract_album_id,
    extract_playlist_id,
    extract_track_id,
    image_sizes,
    pick_image,
    resolve_short_links,
    sanitize_filename,
)


class TestExtractPlaylistId:
    """Tests for extract_playlist_id function."""

    def test_valid_playlist_url(self):
        """Extract ID from standard playlist URL."""
        url = "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"
        assert extract_playlist_id(url) == "37i9dQZF1DXcBWIGoYBM5M"

    def test_playlist_url_with_query_params(self):
        """Extract ID from URL with query parameters."""
        url = "https://open.spotify.com/playlist/abc123?si=xyz789"
        # Current implementation uses re.match which won't match query params
        # This tests current behavior - ID before query params
        assert extract_playlist_id(url) == "abc123"

    def test_invalid_url_raises_valueerror(self):
        """Invalid URLs should raise ValueError."""
        with pytest.raises(ValueError, match="Invalid Spotify playlist URL"):
            extract_playlist_id("https://example.com/playlist/123")

    def test_track_url_raises_valueerror(self):
        """Track URLs should raise ValueError for playlist extraction."""
        with pytest.raises(ValueError, match="Invalid Spotify playlist URL"):
            extract_playlist_id("https://open.spotify.com/track/abc123")

    def test_album_url_raises_valueerror(self):
        """Album URLs should raise ValueError for playlist extraction."""
        with pytest.raises(ValueError, match="Invalid Spotify playlist URL"):
            extract_playlist_id("https://open.spotify.com/album/abc123")

    def test_empty_url_raises_valueerror(self):
        """Empty URL should raise ValueError."""
        with pytest.raises(ValueError):
            extract_playlist_id("")


class TestExtractAlbumId:
    """Tests for extract_album_id function."""

    def test_valid_album_url(self):
        """Extract ID from standard album URL."""
        url = "https://open.spotify.com/album/1JcLZljq8ADWNCdwVJKNID"
        assert extract_album_id(url) == "1JcLZljq8ADWNCdwVJKNID"

    def test_album_url_with_query_params(self):
        """Extract ID from album URL with trailing query params."""
        url = "https://open.spotify.com/album/abc123?si=xyz789"
        assert extract_album_id(url) == "abc123"

    def test_album_uri(self):
        """Extract ID from a spotify:album: URI."""
        assert extract_album_id("spotify:album:abc123") == "abc123"

    def test_playlist_url_raises_valueerror(self):
        """Playlist URLs should raise ValueError for album extraction."""
        with pytest.raises(ValueError, match="Invalid Spotify album URL"):
            extract_album_id("https://open.spotify.com/playlist/abc123")


class TestExtractTrackId:
    """Tests for extract_track_id function."""

    def test_valid_track_url(self):
        """Extract ID from standard track URL."""
        url = "https://open.spotify.com/track/4iV5W9uYEdYUVa79Axb7Rh"
        assert extract_track_id(url) == "4iV5W9uYEdYUVa79Axb7Rh"

    def test_invalid_url_raises_valueerror(self):
        """Invalid URLs should raise ValueError."""
        with pytest.raises(ValueError, match="Invalid Spotify track URL"):
            extract_track_id("https://example.com/track/123")

    def test_playlist_url_raises_valueerror(self):
        """Playlist URLs should raise ValueError for track extraction."""
        with pytest.raises(ValueError, match="Invalid Spotify track URL"):
            extract_track_id("https://open.spotify.com/playlist/abc123")


class TestDetectSpotifyUrlType:
    """Tests for detect_spotify_url_type function."""

    def test_detect_playlist(self):
        """Detect playlist URL type."""
        url = "https://open.spotify.com/playlist/abc123"
        url_type, item_id = detect_spotify_url_type(url)
        assert url_type == "playlist"
        assert item_id == "abc123"

    def test_detect_track(self):
        """Detect track URL type."""
        url = "https://open.spotify.com/track/xyz789"
        url_type, item_id = detect_spotify_url_type(url)
        assert url_type == "track"
        assert item_id == "xyz789"

    def test_invalid_url_raises_valueerror(self):
        """Invalid URLs should raise ValueError."""
        with pytest.raises(ValueError, match="Invalid Spotify URL"):
            detect_spotify_url_type("https://example.com/something")

    def test_detect_album(self):
        """Detect album URL type."""
        url = "https://open.spotify.com/album/1JcLZljq8ADWNCdwVJKNID"
        url_type, item_id = detect_spotify_url_type(url)
        assert url_type == "album"
        assert item_id == "1JcLZljq8ADWNCdwVJKNID"

    def test_detect_album_intl_and_query(self):
        """Detect album URL with locale prefix and trailing query params."""
        url = "https://open.spotify.com/intl-de/album/abc123?si=xyz"
        url_type, item_id = detect_spotify_url_type(url)
        assert url_type == "album"
        assert item_id == "abc123"


class TestShortLinks:
    """spotify.link and spotify.app.link, which the phone app shares for some people."""

    PLAYLIST = "https://open.spotify.com/playlist/6tnwlnLiTMm8V98r976dv1"
    TRACK = "https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT"

    @staticmethod
    def _spotify(answers):
        from unittest.mock import MagicMock

        def get(url, **_kw):
            answer = answers[url]
            if isinstance(answer, Exception):
                raise answer
            if isinstance(answer, int):
                return MagicMock(status_code=answer, headers={})
            return MagicMock(status_code=307, headers={"Location": answer})

        return MagicMock(get=MagicMock(side_effect=get))

    def test_every_one_in_a_text_becomes_its_full_link(self):
        session = self._spotify(
            {
                "https://spotify.link/GF5WB1kgNDb": f"{self.PLAYLIST}?si=pr4F&nd=1&_branch_match_id=1",
                "https://spotify.app.link/x_-9": self.TRACK.replace("com/", "com/intl-de/"),
            }
        )
        text = (
            "Hör mal: https://spotify.link/GF5WB1kgNDb?si=1, http://spotify.link/GF5WB1kgNDb.\n"
            f"https://spotify.app.link/x_-9 {self.TRACK}?si=2"
        )
        assert resolve_short_links(text, session=session) == (
            f"Hör mal: {self.PLAYLIST}?si=1, {self.PLAYLIST}.\n{self.TRACK} {self.TRACK}?si=2"
        )
        assert session.get.call_count == 2
        for call in session.get.call_args_list:
            assert call.kwargs["allow_redirects"] is False
            assert call.kwargs["timeout"] <= 10
            assert "Mozilla" not in str(call.kwargs)  # a browser gets an intent:// address

    @pytest.mark.parametrize(
        "text",
        [
            "",
            "https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT?si=1",
            "https://spotify.link",
            "https://spotify.link/",
            "https://spotify.link.evil.example/abc",
            "https://notspotify.link/abc",
            "https://www.spotify.link/abc",
            "https://spotifyxlink/abc",
            "https://user@spotify.link/abc",
            "https://spotify.link@evil.example/abc",
            "https://spotify.link:8443/abc",
            "https://spotify.link/abc@evil.example",
            "https://spotify.link/abc/def",
            "https://evil.example/https://spotify.link/abc",
            "https://evil.example/?to=https://spotify.link/abc",
            "ftp://spotify.link/abc",
        ],
    )
    def test_anything_else_is_left_alone_without_a_request(self, text):
        session = self._spotify({})
        assert resolve_short_links(text, session=session) == text
        session.get.assert_not_called()

    @pytest.mark.parametrize(
        "answer",
        [
            200,  # what one that does not exist gets
            404,
            "https://open.spotify.com/",
            "https://open.spotify.com/artist/x?highlight=spotify:track:4cOdK2wGLETKBW3PvgPWqT",
            "https://open.spotify.com/episode/4cOdK2wGLETKBW3PvgPWqT",
            "https://evil.example/?to=https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT",
        ],
    )
    def test_one_that_leads_to_no_music_stays_and_the_others_do_not(self, answer):
        session = self._spotify(
            {"https://spotify.link/gone": answer, "https://spotify.link/ok": self.TRACK}
        )
        text = "https://spotify.link/gone https://spotify.link/ok"
        assert (
            resolve_short_links(text, session=session) == f"https://spotify.link/gone {self.TRACK}"
        )

    @pytest.mark.parametrize(
        ("answer", "error", "reason"),
        [
            (requests.ConnectionError("no route"), NetworkError, "Could not reach Spotify"),
            (requests.Timeout("slow"), NetworkError, "Could not reach Spotify"),
            (503, NetworkError, "Could not reach Spotify"),
            (429, RateLimitError, "Rate limited"),
            (403, ExtractionError, "refused the request"),
        ],
    )
    def test_spotify_out_of_reach_is_not_a_wrong_link(self, answer, error, reason):
        session = self._spotify({"https://spotify.link/abc": answer})
        with pytest.raises(error, match=reason):
            resolve_short_links("https://spotify.link/abc", session=session)


class TestSanitizeFilename:
    """Tests for sanitize_filename function."""

    def test_basic_sanitization(self):
        """Basic filename sanitization."""
        assert sanitize_filename("Hello World") == "Hello World"

    def test_removes_windows_reserved_chars(self):
        """Only the Windows-reserved characters are stripped (superset of mac/linux)."""
        assert sanitize_filename('a<b>c:d"e/f\\g|h?i*j') == "abcdefghij"

    def test_keeps_ordinary_punctuation(self):
        """Non-reserved punctuation is legal on all platforms and kept verbatim."""
        assert sanitize_filename("P!nk - Sober (Remix) [Explicit] & more") == (
            "P!nk - Sober (Remix) [Explicit] & more"
        )

    def test_preserves_allowed_chars(self):
        """Allowed characters should be preserved."""
        assert sanitize_filename("file-name_123.mp3") == "file-name_123.mp3"

    def test_collapses_multiple_spaces(self):
        """Multiple spaces should be collapsed to one."""
        assert sanitize_filename("Hello    World") == "Hello World"

    def test_no_spaces_option(self):
        """Test allow_spaces=False."""
        result = sanitize_filename("Hello World", allow_spaces=False)
        assert result == "HelloWorld"

    def test_empty_or_reserved_only_returns_unknown(self):
        """Empty input, or input that is entirely reserved chars, returns 'Unknown'."""
        assert sanitize_filename("") == "Unknown"
        assert sanitize_filename('/\\:*?"<>|') == "Unknown"

    def test_unicode_preserved(self):
        """Accented and non-Latin characters must be kept (closes the special-char bug)."""
        assert sanitize_filename("MONTAGEM BAILÃO") == "MONTAGEM BAILÃO"
        assert sanitize_filename("Café ☕ Music") == "Café ☕ Music"
        assert sanitize_filename("Beyoncé") == "Beyoncé"
        assert sanitize_filename("日本語の歌") == "日本語の歌"
        assert sanitize_filename("Метель") == "Метель"

    def test_control_chars_removed(self):
        """Control characters (tab, newline, NUL) are stripped on all platforms."""
        assert sanitize_filename("tab\there\nnewline\x00nul") == "tabherenewlinenul"

    def test_trailing_and_leading_dots_spaces_trimmed(self):
        """Windows rejects trailing dots/spaces; a leading dot hides files on Unix."""
        assert sanitize_filename("trailing. ") == "trailing"
        assert sanitize_filename("...Baby One More Time") == "Baby One More Time"

    def test_windows_reserved_device_names_escaped(self):
        """DOS device names (CON, NUL, COM1, ...) are escaped, incl. with extension."""
        assert sanitize_filename("NUL") == "_NUL"
        assert sanitize_filename("con.mp3") == "_con.mp3"
        assert sanitize_filename("COM1") == "_COM1"
        assert sanitize_filename("LPT9.flac") == "_LPT9.flac"
        # superscript COM/LPT variants are reserved too (per the 2024 MS docs)
        assert sanitize_filename("COM¹") == "_COM¹"
        assert sanitize_filename("LPT³") == "_LPT³"
        # COM0/LPT0 are NOT reserved (docs list COM1-9 / LPT1-9 only)
        assert sanitize_filename("COM0") == "COM0"
        # a normal title that merely contains a reserved word is untouched
        assert sanitize_filename("CONcrete") == "CONcrete"


class TestCapFilename:
    """Tests for cap_filename (length capping to the cross-platform limit)."""

    def test_short_names_unchanged(self):
        from spotifydown_api import cap_filename

        assert cap_filename("Song Title - Artist.mp3") == "Song Title - Artist.mp3"

    def test_overlong_truncated_preserving_extension(self):
        from spotifydown_api import cap_filename

        out = cap_filename(("x" * 400) + ".mp3")
        assert len(out.encode("utf-8")) <= 250
        assert out.endswith(".mp3")

    def test_truncates_on_codepoint_boundary(self):
        from spotifydown_api import cap_filename

        # multibyte CJK must be cut on a char boundary (valid utf-8, no mojibake)
        out = cap_filename(("夜" * 300) + ".mp3")
        assert len(out.encode("utf-8")) <= 250
        out.encode("utf-8")  # raises if invalid/partial
        assert out.endswith(".mp3")

    def test_no_trailing_space_or_dot_after_cut(self):
        from spotifydown_api import cap_filename

        out = cap_filename(("ab " * 200) + ".mp3")  # the cut may land on a space
        stem = out[: -len(".mp3")]
        assert stem == stem.rstrip(" .")

    def test_no_real_extension_caps_whole_name(self):
        from spotifydown_api import cap_filename

        out = cap_filename("y" * 400)  # no extension
        assert len(out.encode("utf-8")) <= 250


class TestSpotifyEmbedAPI:
    """Tests for SpotifyEmbedAPI class."""

    def test_init_creates_session(self):
        """Init should create a requests session if not provided."""
        api = SpotifyEmbedAPI()
        assert api._session is not None

    def test_init_uses_provided_session(self):
        """Init should use provided session."""
        import requests

        session = requests.Session()
        api = SpotifyEmbedAPI(session=session)
        assert api._session is session

    def test_headers_include_user_agent(self):
        """Headers should include a user agent."""
        api = SpotifyEmbedAPI()
        headers = api._headers()
        assert "user-agent" in headers
        assert "Chrome" in headers["user-agent"]

    def test_embed_url_selection_by_content_type(self):
        """Album content uses the album embed endpoint, playlist the playlist one."""
        api = SpotifyEmbedAPI()
        assert api._embed_url_for("abc", "album") == ("https://open.spotify.com/embed/album/abc")
        assert api._embed_url_for("abc", "playlist") == (
            "https://open.spotify.com/embed/playlist/abc"
        )

    def test_phase1_assigns_playlist_position_from_embed_slot(self):
        """Every track yielded from the embed page carries its 1-based
        position in trackList. Closes #51 - the prior code left position
        unset, so the downloader had to enumerate yield-order which is
        only correct as long as phase 2 (spclient) never runs."""
        api = SpotifyEmbedAPI()
        data = {
            "props": {
                "pageProps": {
                    "state": {
                        "data": {
                            "entity": {
                                "trackList": [
                                    {
                                        "uri": f"spotify:track:t{i}",
                                        "title": f"Title {i}",
                                        "subtitle": f"Artist {i}",
                                        "duration": 100000,
                                    }
                                    for i in range(1, 6)
                                ]
                            }
                        }
                    }
                }
            }
        }
        api._fetch_embed_data = lambda _url: data  # type: ignore[assignment]
        api._session.get = lambda *_a, **_kw: AssertionError("spclient skipped")  # type: ignore[assignment]

        tracks = list(api.iter_playlist_tracks("PL", content_type="playlist"))
        assert [t.id for t in tracks] == ["t1", "t2", "t3", "t4", "t5"]
        assert [t.position for t in tracks] == [1, 2, 3, 4, 5]

    @staticmethod
    def _embed_page(ids):
        rows = [
            {"uri": f"spotify:track:{i}", "title": f"Title {i}", "subtitle": "A", "duration": 1}
            for i in ids
        ]
        return {"props": {"pageProps": {"state": {"data": {"entity": {"trackList": rows}}}}}}

    def _api(self, embed_ids, answers, fetch=None):
        """An api whose embed page lists `embed_ids` and whose spclient gives `answers` in turn:
        a list of track ids, an HTTP status, or an exception."""
        from unittest.mock import MagicMock

        api = SpotifyEmbedAPI()
        api._fetch_embed_data = lambda _url: self._embed_page(embed_ids)  # type: ignore[assignment]
        api._cached_token = "fake-token"

        def answer(*_a, **_kw):
            given = script.pop(0) if len(script) > 1 else script[0]
            if isinstance(given, Exception):
                raise given
            if isinstance(given, int):
                return MagicMock(status_code=given)
            items = [{"uri": f"spotify:track:{i}"} for i in given]
            return MagicMock(status_code=200, json=lambda: {"contents": {"items": items}})

        script = list(answers)
        api._session = MagicMock()
        api._session.get.side_effect = answer
        api._fetch_track_metadata = fetch or self._track  # type: ignore[assignment]
        return api

    @staticmethod
    def _track(tid):
        return TrackInfo(
            id=tid,
            title=f"Title {tid}",
            artists=f"Artist {tid}",
            album=None,
            release_date=None,
            cover_url=None,
            duration_ms=None,
            preview_url=None,
            raw={},
        )

    def test_a_long_playlist_is_listed_in_its_own_order(self):
        """Tracks past the 100th came out in whatever order their pages answered, so
        `sunnify info` and the web client listed the end of a long playlist shuffled,
        and #51 saw them numbered at random."""
        import threading

        last_is_in = threading.Event()

        def last_one_first(tid):
            if tid == "s6":
                last_is_in.set()
            else:
                assert last_is_in.wait(5)
            return self._track(tid)

        ids = ["p1", "p2", "s3", "s4", "s5", "s6"]
        api = self._api(["p1", "p2"], [ids], fetch=last_one_first)
        tracks = list(api.iter_playlist_tracks("PL", content_type="playlist"))
        assert [t.id for t in tracks] == ids
        assert [t.position for t in tracks] == [1, 2, 3, 4, 5, 6]
        assert not any(t.stand_in for t in tracks)

    def test_a_long_playlist_is_read_a_little_ahead_of_the_caller(self):
        asked = []

        def fetch(tid):
            asked.append(tid)
            return self._track(tid)

        ids = ["p1", *(f"s{n}" for n in range(200))]
        api = self._api(["p1"], [ids], fetch=fetch)
        totals = []
        tracks = api.iter_playlist_tracks("PL", skip_ids={"s0"}, on_total=totals.append)
        got = [next(tracks) for _ in range(11)]
        assert totals == [200]  # known before the details of the rest are read
        assert len(asked) <= 10 + api._READ_AHEAD
        assert [t.id for t in (*got, *tracks)] == [ids[0], *ids[2:]]
        assert len(asked) == 199

    def test_a_track_repeated_in_the_playlist_keeps_each_place(self):
        api = self._api(["p1"], [["p1", "again", "s3", "again"]])
        tracks = list(api.iter_playlist_tracks("PL", content_type="playlist"))
        assert [(t.id, t.position) for t in tracks] == [
            ("p1", 1),
            ("again", 2),
            ("s3", 3),
            ("again", 4),
        ]

    @pytest.fixture
    def _no_waiting(self, monkeypatch):
        import spotifydown_api

        monkeypatch.setattr(spotifydown_api.time, "sleep", lambda _s: None)

    PAGE = [f"p{n}" for n in range(1, 101)]

    @pytest.mark.parametrize(
        ("answer", "asked"),
        [(429, 3), (503, 3), (403, 1), (404, 1)],  # a refusal is final, an outage is retried
    )
    def test_a_cut_listing_says_so_after_the_tracks_it_has(self, _no_waiting, answer, asked):
        """It stopped at 100 without a word, and the app reported a complete download."""
        api = self._api(self.PAGE, [answer])
        got = []
        with pytest.raises(ShortListingError, match="only the first 100 tracks"):
            for track in api.iter_playlist_tracks("PL", content_type="playlist"):
                got.append(track.id)
        assert got == self.PAGE
        assert api._session.get.call_count == asked

    def test_an_outage_that_passes_costs_nothing(self, _no_waiting):
        import requests

        answers = [requests.ConnectionError("reset"), 503, [*self.PAGE, "p101"]]
        api = self._api(self.PAGE, answers)
        tracks = list(api.iter_playlist_tracks("PL", content_type="playlist"))
        assert [t.position for t in tracks] == list(range(1, 102))

    def test_a_changed_answer_is_a_cut_listing_too(self, _no_waiting):
        from unittest.mock import MagicMock

        api = self._api(self.PAGE, [503])
        api._session.get.side_effect = lambda *_a, **_kw: MagicMock(
            status_code=200, json=lambda: {"contents": None}
        )
        with pytest.raises(ShortListingError):
            list(api.iter_playlist_tracks("PL", content_type="playlist"))

    def test_a_page_below_the_cap_is_the_whole_playlist(self, _no_waiting):
        api = self._api(self.PAGE[:99], [503])
        assert len(list(api.iter_playlist_tracks("PL", content_type="playlist"))) == 99

    @pytest.mark.parametrize("status", [401, 403])
    def test_a_refused_page_is_not_called_private(self, status):
        """A private or removed playlist answers 200 with Spotify's own error page."""
        from unittest.mock import MagicMock

        session = MagicMock()
        session.get.return_value = MagicMock(status_code=status)
        with pytest.raises(ExtractionError, match=f"refused the request .HTTP {status}"):
            SpotifyEmbedAPI(session=session)._fetch_embed_data("https://open.spotify.com/embed/x")

    @pytest.mark.parametrize(
        ("answer", "error", "reason"),
        [
            (requests.ConnectionError("no route"), NetworkError, "Could not reach Spotify"),
            (429, RateLimitError, "Rate limited"),
            (403, ExtractionError, "refused the request"),
        ],
    )
    def test_a_track_that_cannot_be_read_says_why(self, _no_waiting, answer, error, reason):
        """A song link said "Could not fetch track <id>" where a playlist link gave the reason."""
        from unittest.mock import MagicMock

        api = SpotifyEmbedAPI(session=MagicMock())
        api._session.get.side_effect = [
            answer if isinstance(answer, Exception) else MagicMock(status_code=answer)
        ] * 4
        with pytest.raises(error, match=reason):
            api.get_track("t1")

    def test_phase2_failed_fetch_still_gets_correct_position(self):
        """If a track's metadata fetch fails in phase 2, the fallback
        TrackInfo (`title=f"Track {id}"`, `artists="Unknown Artist"`)
        must still carry the correct playlist position so the user can
        still see WHERE in the playlist the track that failed was."""
        api = SpotifyEmbedAPI()
        # Empty embed forces every track through phase 2.
        api._fetch_embed_data = lambda _url: {  # type: ignore[assignment]
            "props": {"pageProps": {"state": {"data": {"entity": {"trackList": []}}}}}
        }
        api._cached_token = "tok"
        api._session.get = lambda *_a, **_kw: type(  # type: ignore[assignment]
            "R",
            (),
            {
                "status_code": 200,
                "json": staticmethod(
                    lambda: {
                        "length": 3,
                        "contents": {
                            "items": [
                                {"uri": "spotify:track:a"},
                                {"uri": "spotify:track:b"},
                                {"uri": "spotify:track:c"},
                            ]
                        },
                    }
                ),
            },
        )()
        # Every fetch raises - simulates a region-locked or 429 storm.
        api._fetch_track_metadata = lambda _tid: (_ for _ in ()).throw(  # type: ignore[assignment]
            RuntimeError("boom")
        )

        tracks = list(api.iter_playlist_tracks("PL", content_type="playlist"))
        # All three should still come back, fallback-shaped, with correct
        # positions matching the spclient ordering.
        by_id = {t.id: t for t in tracks}
        assert set(by_id) == {"a", "b", "c"}
        assert by_id["a"].position == 1
        assert by_id["b"].position == 2
        assert by_id["c"].position == 3
        assert by_id["a"].title == "Track a"
        assert by_id["a"].artists == "Unknown Artist"
        assert all(t.stand_in for t in tracks)

    def test_album_iteration_tags_album_name_and_skips_spclient(self):
        """Album iteration uses the album embed URL, tags every track with the
        album name, and never invokes the playlist-only spclient fallback."""
        api = SpotifyEmbedAPI()
        fetched_urls: list[str] = []
        album_data = {
            "props": {
                "pageProps": {
                    "state": {
                        "data": {
                            "entity": {
                                "name": "My Album",
                                "trackList": [
                                    {
                                        "uri": "spotify:track:t1",
                                        "title": "One",
                                        "subtitle": "Artist A",
                                        "duration": 100000,
                                    },
                                    {
                                        "uri": "spotify:track:t2",
                                        "title": "Two",
                                        "subtitle": "Artist B",
                                        "duration": 200000,
                                    },
                                ],
                            }
                        }
                    }
                }
            }
        }

        def fake_fetch(url: str) -> dict:
            fetched_urls.append(url)
            return album_data

        def explode(*_args, **_kwargs):
            raise AssertionError("spclient must not be called for albums")

        api._fetch_embed_data = fake_fetch  # type: ignore[assignment]
        api._session.get = explode  # type: ignore[assignment]

        tracks = list(api.iter_playlist_tracks("ALBUMID", content_type="album"))

        assert len(tracks) == 2
        assert all(t.album == "My Album" for t in tracks)
        assert fetched_urls == ["https://open.spotify.com/embed/album/ALBUMID"]
        totals = []
        list(api.iter_playlist_tracks("ALBUMID", content_type="album", on_total=totals.append))
        assert totals == [2]
        assert api.get_playlist_metadata("ALBUMID", "album").track_count == 2

    LAST = "0HPD5WQqrq7wPWR7P7Dw1i"
    LAST_GID = "173aa89a98344479a054b2fe96ec55e8"

    def _long_album(self, record_status=200, fetch=None):
        """An album of 102 songs on two discs: a full page, and a record with all of them."""
        from unittest.mock import MagicMock

        page = self._embed_page([f"{n:022d}" for n in range(1, 101)])
        page["props"]["pageProps"]["state"]["data"]["entity"]["name"] = "My Album"
        gids = [{"gid": SpotifyEmbedAPI._id_to_hex(f"{n:022d}")} for n in range(1, 102)]
        discs = [{"track": gids[:75]}, {"track": [*gids[75:], {"gid": self.LAST_GID}]}]
        api = SpotifyEmbedAPI()
        api._fetch_embed_data = lambda _url: page  # type: ignore[assignment]
        api._cached_token = "fake-token"
        api._session = MagicMock()
        api._session.get.return_value = MagicMock(
            status_code=record_status, json=lambda: {"disc": discs}
        )
        api._fetch_track_metadata = fetch or (  # type: ignore[assignment]
            lambda tid, album: replace(self._track(tid), album=album)
        )
        return api

    def test_an_album_longer_than_its_page_is_listed_to_the_end(self):
        """An album stopped at its 100th song, and the app reported a complete download."""
        api = self._long_album()
        tracks = list(api.iter_playlist_tracks("abc", content_type="album"))
        assert [t.id for t in tracks] == [*(f"{n:022d}" for n in range(1, 102)), self.LAST]
        assert [t.position for t in tracks] == list(range(1, 103))
        assert {t.album for t in tracks} == {"My Album"}
        assert api.get_playlist_metadata("abc", "album").track_count == 102

    def test_a_resumed_album_asks_only_for_the_songs_it_misses(self):
        asked = []

        def fetch(tid, album):
            asked.append(tid)
            raise RuntimeError("no page")

        api = self._long_album(fetch=fetch)
        saved = {f"{n:022d}" for n in range(1, 102)}
        tracks = list(api.iter_playlist_tracks("abc", content_type="album", skip_ids=saved))
        assert asked == [self.LAST]
        assert [(t.id, t.position, t.album) for t in tracks] == [(self.LAST, 102, "My Album")]

    def test_a_known_album_costs_no_request_for_its_name(self):
        api = SpotifyEmbedAPI()
        api._fetch_embed_data = lambda _url: _entity_page({"name": "One"})  # type: ignore[assignment]
        api._session = None  # type: ignore[assignment]
        assert api._fetch_track_metadata("t1", album="My Album").album == "My Album"

    def test_counting_a_long_album_asks_once(self, _no_waiting):
        api = self._long_album()
        api._session.get.side_effect = requests.Timeout("timed out")
        assert api.get_playlist_metadata("abc", "album").track_count == 100
        assert api._session.get.call_count == 1

    @pytest.mark.parametrize("status", [403, 429])
    def test_an_album_spotify_cut_says_so(self, _no_waiting, status):
        api = self._long_album(record_status=status)
        got = []
        with pytest.raises(ShortListingError, match="first 100 tracks. If the album is longer"):
            for track in api.iter_playlist_tracks("abc", content_type="album"):
                got.append(track.position)
        assert got == list(range(1, 101))
        assert api.get_playlist_metadata("abc", "album").track_count == 100

    def test_artists_read_the_same_from_a_listing_and_from_the_tracks_own_page(self):
        """A listing joins artists with a no-break space. It looks the same, but a music
        library files "A,\xa0B" and "A, B" as two artists."""
        api = SpotifyEmbedAPI()
        listed = api._parse_track({"title": "One", "subtitle": "Artist A,\xa0Artist B"}, "t1")
        page = _entity_page(
            {"name": "One", "artists": [{"name": "Artist A"}, {"name": "Artist B"}]}
        )
        api._fetch_embed_data = lambda _url: page  # type: ignore[assignment]
        api._fetch_track_album_from_page = lambda _id: None  # type: ignore[assignment]
        assert listed.artists == api.get_track("t1").artists == "Artist A, Artist B"


def _sizes(*widths, key="maxWidth"):
    return [{"url": f"https://i.invalid/{w}", key: w} for w in widths]


def _entity_page(entity: dict) -> dict:
    return {"props": {"pageProps": {"state": {"data": {"entity": entity}}}}}


class TestCoverArtSize:
    """Spotify offers each cover at 64, 300 and 640 px, in an order that differs by
    page type. Taking the first one of 300 px or more embedded 300 px art in every file."""

    @pytest.mark.parametrize("order", [(300, 64, 640), (64, 300, 640), (640, 300, 64)])
    def test_the_widest_image_wins_in_any_order(self, order):
        assert _widest_image_url(_sizes(*order)) == "https://i.invalid/640"

    def test_width_is_read_under_either_key(self):
        assert _widest_image_url(_sizes(64, 300, key="width")) == "https://i.invalid/300"

    def test_without_any_widths_the_last_entry_is_used(self):
        images = [{"url": "https://i.invalid/a"}, {"url": "https://i.invalid/b"}]
        assert _widest_image_url(images) == "https://i.invalid/b"

    def test_a_sized_image_beats_an_unsized_one(self):
        images = [*_sizes(640), {"url": "https://i.invalid/unsized", "width": None}]
        assert _widest_image_url(images) == "https://i.invalid/640"

    @pytest.mark.parametrize(
        "images",
        [
            None,
            "https://i.invalid/x",
            {},
            [],
            [None, "x", {"url": ""}, {"url": 5}, {"maxWidth": 640}],
        ],
    )
    def test_anything_that_is_not_a_usable_list_gives_nothing(self, images):
        assert _widest_image_url(images) is None

    def test_a_width_that_is_not_a_number_counts_as_unsized(self):
        images = [
            {"url": "https://i.invalid/true", "maxWidth": True},
            {"url": "https://i.invalid/text", "maxWidth": "640"},
            *_sizes(64),
        ]
        assert _widest_image_url(images) == "https://i.invalid/64"

    def test_a_track_gets_its_640_px_cover(self):
        api = SpotifyEmbedAPI()
        entity = {"type": "track", "name": "T", "visualIdentity": {"image": _sizes(300, 64, 640)}}
        api._fetch_embed_data = lambda _url: _entity_page(entity)  # type: ignore[assignment]
        api._fetch_track_album_from_page = lambda _id: None  # type: ignore[assignment]
        assert api._fetch_track_metadata("t1").cover_url == "https://i.invalid/640"

    def test_a_playlist_prefers_the_sized_640_over_its_unsized_cover(self):
        api = SpotifyEmbedAPI()
        entity = {
            "name": "P",
            "coverArt": {"sources": [{"url": "https://i.invalid/unsized", "width": None}]},
            "visualIdentity": {"image": _sizes(64, 300, 640)},
            "trackList": [],
        }
        api._fetch_embed_data = lambda _url: _entity_page(entity)  # type: ignore[assignment]
        assert api.get_playlist_metadata("PL", "album").cover_url == "https://i.invalid/640"

    def test_a_playlist_with_only_an_unsized_cover_still_has_one(self):
        api = SpotifyEmbedAPI()
        entity = {
            "name": "P",
            "coverArt": {"sources": [{"url": "https://i.invalid/unsized"}]},
            "trackList": [],
        }
        api._fetch_embed_data = lambda _url: _entity_page(entity)  # type: ignore[assignment]
        assert api.get_playlist_metadata("PL", "album").cover_url == "https://i.invalid/unsized"

    def test_every_listed_size_travels_with_the_track(self):
        """The widest is the default; the 300 px copy is what older players need (#142)."""
        api = SpotifyEmbedAPI()
        entity = {"type": "track", "name": "T", "visualIdentity": {"image": _sizes(300, 64, 640)}}
        api._fetch_embed_data = lambda _url: _entity_page(entity)  # type: ignore[assignment]
        api._fetch_track_album_from_page = lambda _id: None  # type: ignore[assignment]
        track = api._fetch_track_metadata("t1")
        assert track.cover_sizes == {
            300: "https://i.invalid/300",
            64: "https://i.invalid/64",
            640: "https://i.invalid/640",
        }

    def test_a_playlists_sizes_include_its_unsized_cover(self):
        api = SpotifyEmbedAPI()
        entity = {
            "name": "P",
            "coverArt": {"sources": [{"url": "https://i.invalid/unsized"}]},
            "visualIdentity": {"image": _sizes(64, 300, 640)},
            "trackList": [],
        }
        api._fetch_embed_data = lambda _url: _entity_page(entity)  # type: ignore[assignment]
        meta = api.get_playlist_metadata("PL", "album")
        assert sorted(meta.cover_sizes) == [0, 64, 300, 640]

    @pytest.mark.parametrize(
        ("limit", "wanted"), [(None, 640), (640, 640), (300, 300), (299, 64), (10, 64)]
    )
    def test_pick_image_takes_the_widest_that_fits(self, limit, wanted):
        sizes = image_sizes(_sizes(300, 64, 640))
        assert pick_image(sizes, limit) == f"https://i.invalid/{wanted}"

    def test_pick_image_of_nothing_is_none(self):
        assert pick_image({}, 300) is None
        assert pick_image({}) is None

    def test_a_page_with_no_images_has_no_cover(self):
        api = SpotifyEmbedAPI()
        entity = {"name": "P", "coverArt": None, "visualIdentity": "broken", "trackList": []}
        api._fetch_embed_data = lambda _url: _entity_page(entity)  # type: ignore[assignment]
        assert api.get_playlist_metadata("PL", "album").cover_url is None


class TestUnavailableContentDetection:
    """Spotify serves its own error page for private, removed, and
    region-locked links, and for every link in countries it has left.

    Reported as issue #94 from Russia, where the parser dump
    ("pageProps keys: [...]") was the only thing the user could see.
    Shapes below are the real ones, captured from live embed pages.
    """

    ERROR_PAGE = {
        "props": {
            "pageProps": {
                "status": 404,
                "title": "Page not found",
                "description": "We can't seem to find the page you're looking for.",
                "links": [],
                "rtl": False,
                "_sentryTraceData": "x",
                "_sentryBaggage": "y",
            }
        }
    }
    CONTENT_PAGE_KEYS = ("config", "state", "_sentryTraceData", "_sentryBaggage")

    def test_error_page_raises_the_actionable_error(self):
        api = SpotifyEmbedAPI()
        with pytest.raises(ContentUnavailableError) as exc:
            api._extract_entity(self.ERROR_PAGE)
        message = str(exc.value).lower()
        assert "unavailable" in message
        assert "region-locked" in message and "country" in message

    def test_it_is_still_a_spotifydown_error(self):
        """Callers that catch the base class must keep catching this."""
        from spotifydown_api import SpotifyDownAPIError

        assert issubclass(ContentUnavailableError, SpotifyDownAPIError)

    def test_unparseable_content_page_still_raises_the_parser_error(self):
        """A real content page that we simply cannot parse is a different
        bug and must not be mislabelled as region-locked."""
        api = SpotifyEmbedAPI()
        weird = {"props": {"pageProps": {k: {} for k in self.CONTENT_PAGE_KEYS}}}
        with pytest.raises(ExtractionError) as exc:
            api._extract_entity(weird)
        assert not isinstance(exc.value, ContentUnavailableError)

    def test_status_key_alone_does_not_trigger_on_content(self):
        """Guard against a false positive if Spotify ever adds a status
        field to real content pages: state present means it is content."""
        api = SpotifyEmbedAPI()
        page = {"props": {"pageProps": {"status": 200, "state": {"data": {}}}}}
        with pytest.raises(ExtractionError) as exc:
            api._extract_entity(page)
        assert not isinstance(exc.value, ContentUnavailableError)


class TestParseOgDescriptionAlbum:
    """Parser-level tests for the og:description -> album extraction.

    The format `Artist · Album · Song · Year` is Spotify's social-share
    canonical and has been stable for years. These tests pin the parser
    to that contract and to the regex's attribute-order tolerance + HTML
    entity decoding.
    """

    def test_extracts_album_from_canonical_format(self):
        html = '<meta property="og:description" content="The Weeknd · After Hours · Song · 2020">'
        assert SpotifyEmbedAPI._parse_og_description_album(html) == "After Hours"

    def test_handles_attribute_order_reversed(self):
        """Attribute order in HTML isn't guaranteed by spec; the regex
        uses a lookahead so it matches either order. A Spotify deploy
        that reorders meta attributes must not silently kill albums."""
        html = (
            '<meta content="Queen · A Night At The Opera · Song · 1975" property="og:description">'
        )
        assert SpotifyEmbedAPI._parse_og_description_album(html) == "A Night At The Opera"

    def test_decodes_html_entities(self):
        """Albums with `&` or `\"` get HTML-encoded in the meta content;
        the parser must unescape before returning, otherwise the album
        tag ends up `Tom &amp; Jerry` in the ID3 frame."""
        html = (
            '<meta property="og:description" '
            'content="Tom &amp; Jerry · Greatest &quot;Hits&quot; · Song · 2010">'
        )
        assert SpotifyEmbedAPI._parse_og_description_album(html) == 'Greatest "Hits"'

    def test_returns_none_when_tag_missing(self):
        assert SpotifyEmbedAPI._parse_og_description_album("<html></html>") is None

    def test_returns_none_when_format_too_short(self):
        """One-part og:description (no album segment) returns None
        rather than misreporting the artist as the album."""
        html = '<meta property="og:description" content="Just one part">'
        assert SpotifyEmbedAPI._parse_og_description_album(html) is None

    def test_returns_none_when_album_empty_after_strip(self):
        html = '<meta property="og:description" content="Artist ·     · Song · 2020">'
        assert SpotifyEmbedAPI._parse_og_description_album(html) is None


class TestFetchTrackAlbumFromPage:
    """Tests for the per-track HTML scrape + caching + retry shell."""

    def _stub_session_returning(self, body: str, status: int = 200):
        """Build a fake session that returns one canned response."""
        from unittest.mock import MagicMock

        resp = MagicMock(status_code=status, text=body)
        sess = MagicMock()
        sess.get = MagicMock(return_value=resp)
        return sess

    def test_fetcher_returns_album_from_real_shape(self):
        body = (
            '<meta property="og:description" content="Linkin Park · Hybrid Theory · Song · 2000">'
        )
        api = SpotifyEmbedAPI(session=self._stub_session_returning(body))
        assert api._fetch_track_album_from_page("abc123") == "Hybrid Theory"

    def test_fetcher_returns_none_on_non_200(self):
        """Spotify dropping a 404/500 must not corrupt downstream metadata."""
        api = SpotifyEmbedAPI(session=self._stub_session_returning("error page", status=500))
        assert api._fetch_track_album_from_page("abc123") is None

    @pytest.mark.parametrize(
        "record, album",
        [({"album": {"name": "Animal"}}, "Animal"), ({"error": "gone"}, None), ({}, None)],
    )
    def test_a_failed_page_leaves_the_album_to_the_record(self, record, album):
        """Songs such as TiK ToK have a page that answers 500 in parts of the US."""
        from unittest.mock import MagicMock

        asked = []

        def get(url, **_kwargs):
            asked.append(url)
            if "/metadata/" in url:
                return MagicMock(status_code=200, json=lambda: record)
            return MagicMock(status_code=500, text="Page not available")

        api = SpotifyEmbedAPI(session=MagicMock(get=get))
        api._cached_token = "token"
        api._fetch_embed_data = lambda _url: {}  # type: ignore[assignment]
        api._extract_entity = lambda _data: {"name": "TiK ToK"}  # type: ignore[assignment]
        assert api.get_track("0HPD5WQqrq7wPWR7P7Dw1i").album == album
        assert "/metadata/4/track/173aa89a98344479a054b2fe96ec55e8" in asked[-1]

    def test_fetcher_caches_result_to_avoid_re_fetch(self):
        """Second call for the same track_id must NOT hit the session;
        re-downloading the same playlist would otherwise re-pay the
        HTTP cost per track."""
        body = '<meta property="og:description" content="Daft Punk · Discovery · Song · 2001">'
        sess = self._stub_session_returning(body)
        api = SpotifyEmbedAPI(session=sess)
        assert api._fetch_track_album_from_page("xyz") == "Discovery"
        assert api._fetch_track_album_from_page("xyz") == "Discovery"
        assert sess.get.call_count == 1

    def test_fetcher_caches_none_too(self):
        """A track without an og:description tag should also be cached as
        None so a retry-loop in the caller doesn't repeatedly re-fetch."""
        api = SpotifyEmbedAPI(session=self._stub_session_returning("<html></html>", status=200))
        sess = api._session
        assert api._fetch_track_album_from_page("no-og") is None
        assert api._fetch_track_album_from_page("no-og") is None
        assert sess.get.call_count == 1

    def test_fetcher_uses_social_crawler_user_agent(self):
        """The /track/ HTML page serves a JS app shell (NO og:description)
        when fetched with a browser-shaped UA and serves the SEO page
        (WITH og:description) when fetched with a social-crawler UA.
        Verified empirically by hitting the endpoint with each."""
        body = '<meta property="og:description" content="Artist · Album · Song · 2020">'
        sess = self._stub_session_returning(body)
        api = SpotifyEmbedAPI(session=sess)
        api._fetch_track_album_from_page("ua-test")
        _, kwargs = sess.get.call_args
        assert kwargs["headers"]["user-agent"] == "facebookexternalhit/1.1"

    def test_fetcher_retries_then_returns_none_on_persistent_network_error(self):
        """Transient network errors back off (3 attempts) and degrade
        gracefully to no album rather than blowing up the whole
        per-track metadata fetch path."""
        from unittest.mock import MagicMock

        import requests as _requests

        sess = MagicMock()
        sess.get = MagicMock(side_effect=_requests.ConnectionError("boom"))
        api = SpotifyEmbedAPI(session=sess)
        assert api._fetch_track_album_from_page("flaky") is None
        # 3 retry attempts before giving up
        assert sess.get.call_count == 3

    def test_cache_eviction_when_at_capacity(self):
        """Cache is bounded at 256 entries; oldest gets evicted FIFO."""
        from unittest.mock import MagicMock

        # Build a session that returns the album corresponding to track_id
        sess = MagicMock()

        def _resp(url, **_kw):
            tid = url.rsplit("/", 1)[-1]
            r = MagicMock(status_code=200)
            r.text = f'<meta property="og:description" content="A · album-{tid} · Song · 2020">'
            return r

        sess.get = MagicMock(side_effect=_resp)
        api = SpotifyEmbedAPI(session=sess)
        # Fill cache to capacity + 1
        for i in range(257):
            api._fetch_track_album_from_page(f"t{i}")
        # t0 should be evicted, t1..t256 should still be cached
        assert "t0" not in api._album_cache
        assert "t256" in api._album_cache
        # Re-fetching t0 hits the network again
        before = sess.get.call_count
        api._fetch_track_album_from_page("t0")
        assert sess.get.call_count == before + 1


class TestPlaylistClient:
    """Tests for PlaylistClient class."""

    def test_init_creates_embed_api(self):
        """Init should create an embed API instance."""
        client = PlaylistClient()
        assert client._embed_api is not None
        assert isinstance(client._embed_api, SpotifyEmbedAPI)

    def test_get_track_download_link_returns_none(self):
        """Download link should return None (feature deprecated)."""
        client = PlaylistClient()
        assert client.get_track_download_link("abc123") is None

    def test_get_track_youtube_id_returns_none(self):
        """YouTube ID should return None (feature deprecated)."""
        client = PlaylistClient()
        assert client.get_track_youtube_id("abc123") is None


class TestTrackInfo:
    """Tests for TrackInfo dataclass."""

    def test_spotify_id_property(self):
        """spotify_id property should return the id field."""
        track = TrackInfo(
            id="abc123",
            title="Test",
            artists="Artist",
            album=None,
            release_date=None,
            cover_url=None,
            duration_ms=None,
            preview_url=None,
            raw={},
        )
        assert track.spotify_id == "abc123"


class TestPlaylistInfo:
    """Tests for PlaylistInfo dataclass."""

    def test_dataclass_fields(self):
        """Test dataclass field defaults."""
        info = PlaylistInfo(
            name="Test",
            owner=None,
            description=None,
            cover_url=None,
        )
        assert info.name == "Test"
        assert info.track_count is None


class TestDeepFind:
    """Tests for SpotifyEmbedAPI._deep_find static method."""

    def test_finds_key_at_top_level(self):
        data = {"trackList": [1, 2, 3], "other": "value"}
        result = SpotifyEmbedAPI._deep_find(data, "trackList")
        assert result is data

    def test_finds_key_nested(self):
        data = {"a": {"b": {"trackList": [1]}}}
        result = SpotifyEmbedAPI._deep_find(data, "trackList")
        assert result == {"trackList": [1]}

    def test_returns_none_when_missing(self):
        data = {"a": {"b": {"c": "d"}}}
        assert SpotifyEmbedAPI._deep_find(data, "trackList") is None

    def test_respects_max_depth(self):
        data = {"a": {"b": {"c": {"trackList": [1]}}}}
        assert SpotifyEmbedAPI._deep_find(data, "trackList", max_depth=2) is None
        assert SpotifyEmbedAPI._deep_find(data, "trackList", max_depth=4) is not None

    def test_non_dict_returns_none(self):
        assert SpotifyEmbedAPI._deep_find("string", "key") is None  # type: ignore
        assert SpotifyEmbedAPI._deep_find([], "key") is None  # type: ignore


class TestResolvePath:
    """Tests for SpotifyEmbedAPI._resolve_path static method."""

    def test_resolves_valid_path(self):
        data = {"a": {"b": {"c": "value"}}}
        assert SpotifyEmbedAPI._resolve_path(data, ("a", "b", "c")) == "value"

    def test_returns_none_on_missing_key(self):
        data = {"a": {"b": "value"}}
        assert SpotifyEmbedAPI._resolve_path(data, ("a", "x")) is None

    def test_returns_none_on_non_dict_intermediate(self):
        data = {"a": "string"}
        assert SpotifyEmbedAPI._resolve_path(data, ("a", "b")) is None

    def test_empty_path_returns_data(self):
        data = {"a": 1}
        assert SpotifyEmbedAPI._resolve_path(data, ()) is data


class TestResilientExtraction:
    """Tests for resilient entity and token extraction across JSON structures."""

    def test_extract_entity_standard_path(self):
        """Entity found via standard state.data.entity path."""
        api = SpotifyEmbedAPI()
        data = {"props": {"pageProps": {"state": {"data": {"entity": {"name": "Test"}}}}}}
        assert api._extract_entity(data) == {"name": "Test"}

    def test_extract_entity_no_state(self):
        """Entity found when 'state' wrapper is missing."""
        api = SpotifyEmbedAPI()
        data = {"props": {"pageProps": {"data": {"entity": {"name": "NoState"}}}}}
        assert api._extract_entity(data) == {"name": "NoState"}

    def test_extract_entity_flat(self):
        """Entity found directly under pageProps."""
        api = SpotifyEmbedAPI()
        data = {"props": {"pageProps": {"entity": {"name": "Flat"}}}}
        assert api._extract_entity(data) == {"name": "Flat"}

    def test_extract_entity_deep_find_fallback(self):
        """Entity found via _deep_find when no known path matches."""
        api = SpotifyEmbedAPI()
        data = {
            "props": {
                "pageProps": {
                    "weirdKey": {
                        "nested": {"trackList": [{"uri": "spotify:track:x"}], "name": "Deep"}
                    }
                }
            }
        }
        result = api._extract_entity(data)
        assert result["name"] == "Deep"
        assert "trackList" in result

    def test_extract_entity_missing_raises(self):
        """ExtractionError raised with pageProps keys when entity not found."""
        api = SpotifyEmbedAPI()
        data = {"props": {"pageProps": {"someKey": "value", "otherKey": 42}}}
        with pytest.raises(ExtractionError, match="pageProps keys:"):
            api._extract_entity(data)

    def test_token_extraction_standard(self):
        """Token extracted from standard path."""
        api = SpotifyEmbedAPI()
        data = {
            "props": {
                "pageProps": {
                    "state": {
                        "data": {"entity": {"name": "Test"}},
                        "settings": {
                            "session": {
                                "accessToken": "tok123",
                                "accessTokenExpirationTimestampMs": 9999999999999,
                            }
                        },
                    }
                }
            }
        }
        # Simulate what _fetch_embed_data does for token caching
        _TOKEN_PATHS = (
            ("props", "pageProps", "state", "settings", "session"),
            ("props", "pageProps", "settings", "session"),
            ("props", "pageProps", "session"),
        )
        for path in _TOKEN_PATHS:
            session_data = api._resolve_path(data, path)
            if isinstance(session_data, dict) and "accessToken" in session_data:
                api._cached_token = session_data.get("accessToken")
                break
        assert api._cached_token == "tok123"

    def test_token_extraction_no_state(self):
        """Token extracted when 'state' wrapper is missing."""
        api = SpotifyEmbedAPI()
        data = {
            "props": {
                "pageProps": {
                    "settings": {
                        "session": {
                            "accessToken": "tok_alt",
                            "accessTokenExpirationTimestampMs": 9999999999999,
                        }
                    }
                }
            }
        }
        _TOKEN_PATHS = (
            ("props", "pageProps", "state", "settings", "session"),
            ("props", "pageProps", "settings", "session"),
            ("props", "pageProps", "session"),
        )
        for path in _TOKEN_PATHS:
            session_data = api._resolve_path(data, path)
            if isinstance(session_data, dict) and "accessToken" in session_data:
                api._cached_token = session_data.get("accessToken")
                break
        assert api._cached_token == "tok_alt"

    def test_token_extraction_flat(self):
        """Token extracted from flat session path."""
        api = SpotifyEmbedAPI()
        data = {
            "props": {
                "pageProps": {
                    "session": {
                        "accessToken": "tok_flat",
                        "accessTokenExpirationTimestampMs": 9999999999999,
                    }
                }
            }
        }
        _TOKEN_PATHS = (
            ("props", "pageProps", "state", "settings", "session"),
            ("props", "pageProps", "settings", "session"),
            ("props", "pageProps", "session"),
        )
        for path in _TOKEN_PATHS:
            session_data = api._resolve_path(data, path)
            if isinstance(session_data, dict) and "accessToken" in session_data:
                api._cached_token = session_data.get("accessToken")
                break
        assert api._cached_token == "tok_flat"
