"""Tests for the weekly upstream probe: what it reads as a failure, and what it lets pass.

Each check has to see the thing it is named for: a YouTube check that skipped itself
or went by names alone stayed green with nothing working. The Spotify client fills a
gap in Spotify's pages instead of raising, so the probe has to look at what came back.
No network is touched.
"""

from __future__ import annotations

import contextlib
import io
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
)

import check_api_status as probe  # noqa: E402

# what the scheduled run of 2026-12-04 got back on a gated runner
DEC4 = "ERROR: [youtube] dQw4w9WgXcQ: Requested format is not available."


class _RefusingYDL:
    def __init__(self, *_args, **_kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def extract_info(self, *_args, **_kwargs):
        raise Exception(DEC4)


class TestSearchCheck:
    """It used to open the top hit as well, so it failed wherever YouTube bot-gates videos."""

    @staticmethod
    def _check(monkeypatch, entries):
        asked = []

        class Answering(_RefusingYDL):
            def __init__(self, opts):
                asked.append(opts)

            def extract_info(self, *_args, **_kwargs):
                return {"entries": entries}

        monkeypatch.setattr(probe, "YoutubeDL", Answering)
        return probe.check_youtube_search("q"), asked[0]

    def test_it_asks_for_the_results_page_alone(self, monkeypatch):
        result, opts = self._check(monkeypatch, [{"title": "Never Gonna Give You Up", "url": "u"}])
        assert result.ok and "Never Gonna Give You Up" in result.notes
        assert opts["extract_flat"] is True

    def test_an_empty_answer_fails(self, monkeypatch):
        """A results page yt-dlp can no longer read comes back empty instead of raising."""
        result, _opts = self._check(monkeypatch, [])
        assert not result.ok

    def test_a_refusal_fails(self, monkeypatch):
        monkeypatch.setattr(probe, "YoutubeDL", _RefusingYDL)
        result = probe.check_youtube_search("q")
        assert not result.ok
        assert "Requested format" in result.notes


class TestRetryClientsCheck:
    """The names were all still shipped while the set could only fetch the soundtrack of a
    360p video, on the few videos it could fetch at all, and the check passed every week."""

    @staticmethod
    def _check(answer=None):
        """The check against a yt-dlp that answers with `answer`, or refuses without one."""
        asked = []

        @contextlib.contextmanager
        def youtube(opts):
            asked.append(opts)
            ydl = _RefusingYDL()
            if answer:
                ydl.extract_info = lambda _url: answer
            yield ydl

        return probe.check_retry_clients(SimpleNamespace(_youtube=youtube)), asked

    def test_clients_that_serve_audio_pass(self):
        result, asked = self._check({"format_id": "140"})
        assert result.ok and "format 140" in result.notes
        assert asked[0]["format"] == "bestaudio"  # never "/best", which a video's soundtrack meets
        clients = asked[0]["extractor_args"]["youtube"]["player_client"]
        assert clients == list(probe._retry_player_clients())

    def test_clients_that_serve_nothing_fail(self):
        result, _asked = self._check()
        assert not result.ok
        assert "Requested format" in result.notes

    def test_a_retired_name_fails_before_anything_is_fetched(self, monkeypatch):
        monkeypatch.setattr(probe, "_retry_player_clients", lambda: ("android",))
        result, asked = self._check({"format_id": "140"})
        assert not result.ok and "RETIRED" in result.notes
        assert asked == []


class TestRealDownloadCheck:
    """It passed as "skipped" on every runner for weeks, so nothing watched the download."""

    def test_a_refused_download_fails_with_the_apps_reason(self):
        def refuse(*_args, **_kwargs):
            raise RuntimeError("YouTube asked this network to confirm it's not a bot")

        scraper = SimpleNamespace(download_track_audio=refuse)
        result = probe.check_real_download(scraper)
        assert not result.ok and "confirm it's not a bot" in result.notes

    def test_the_app_is_given_the_video_runners_are_served(self, monkeypatch):
        """The app's own pick was another upload on two of ten runners, and refused there."""
        asked = []

        @contextlib.contextmanager
        def youtube(_opts):
            yield SimpleNamespace(extract_info=lambda url, **_k: asked.append(url))

        monkeypatch.setattr("Spotify_Downloader.get_ffmpeg_path", lambda: "/usr/bin")
        scraper = probe.MusicScraper()
        scraper._youtube = youtube
        assert not probe.check_real_download(scraper).ok  # nothing was written
        assert set(asked) == {probe._OPEN_VIDEO}

    def test_a_video_that_is_gone_ends_the_check(self, monkeypatch):
        """Offered the same video again, the app would ask for it without end."""

        @contextlib.contextmanager
        def youtube(opts):
            def extract_info(_url, **_k):
                opts["logger"].error("ERROR: [youtube] x: Video unavailable")

            yield SimpleNamespace(extract_info=extract_info)

        monkeypatch.setattr("Spotify_Downloader.get_ffmpeg_path", lambda: "/usr/bin")
        scraper = probe.MusicScraper()
        scraper._youtube = youtube
        result = probe.check_real_download(scraper)
        assert not result.ok and "App download path failed" in result.notes

    @pytest.mark.parametrize("size, ok", [(5_000_000, True), (2_000, False)])
    def test_only_a_whole_file_passes(self, size, ok):
        def save(_query, destination, **_kwargs):
            with open(destination, "wb") as handle:
                handle.write(b"0" * size)
            return destination

        scraper = SimpleNamespace(download_track_audio=save)
        assert probe.check_real_download(scraper).ok is ok


class TestAlbumCheck:
    @pytest.mark.parametrize(
        "albums, ok", [({"a": "Hot Fuss"}, True), ({"b": "Hot Fuss"}, True), ({}, False)]
    )
    def test_one_song_with_an_album_is_enough(self, albums, ok):
        """Spotify answered 500 for one song's page on two runners in three, a day long."""
        api = SimpleNamespace(
            _fetch_track_album_from_page=albums.get, _fetch_track_album_from_record=lambda _id: "X"
        )
        assert probe.check_track_album_scrape(api, ["a", "b"]).ok is ok

    def test_a_record_without_an_album_fails(self):
        api = SimpleNamespace(
            _fetch_track_album_from_page=lambda _id: "Hot Fuss",
            _fetch_track_album_from_record=lambda _id: None,
        )
        assert not probe.check_track_album_scrape(api, ["a"]).ok


class TestExitCode:
    @staticmethod
    def _run(monkeypatch, failing: tuple[str, str] | None = None) -> int:
        def ok(name):
            return probe.EndpointResult(name, "u", "GET", True, None, "fine")

        for name in (
            "check_oembed_validation",
            "check_large_playlist_fallback",
            "check_track_album_scrape",
            "check_youtube_search",
            "check_youtube_match",
            "check_real_download",
            "check_retry_clients",
            "check_cookie_solver",
            "check_unavailable_detection",
            "check_lyrics_service",
        ):
            monkeypatch.setattr(probe, name, lambda *_a, _n=name, **_k: ok(_n))
        monkeypatch.setattr(probe, "check_embed_api", lambda *_a: (ok("spotify_embed_api"), None))
        monkeypatch.setattr(
            probe, "check_playlist_client", lambda *_a: (ok("playlist_client"), None)
        )

        if failing:
            check, name = failing
            broken = probe.EndpointResult(name, "u", "GET", False, None, "broken")
            monkeypatch.setattr(probe, check, lambda *_a, **_k: broken)
        with contextlib.redirect_stdout(io.StringIO()):
            return probe.main()

    def test_a_clean_run_passes(self, monkeypatch):
        assert self._run(monkeypatch) == 0

    @pytest.mark.parametrize(
        "failing",
        [
            ("check_large_playlist_fallback", "large_playlist_fallback"),
            ("check_track_album_scrape", "track_album_scrape"),
            ("check_youtube_match", "youtube_match_selector"),
            ("check_real_download", "youtube_real_download"),
            ("check_retry_clients", "youtube_retry_clients"),
        ],
    )
    def test_a_failed_check_fails_the_run(self, monkeypatch, failing):
        """A playlist cut short and a lost album were reported and then ignored: neither
        name was in the list that decides the exit code."""
        assert self._run(monkeypatch, failing) == 1


class _Listing:
    """A Spotify client that answers with a fixed playlist."""

    def __init__(self, tracks, reported=None):
        self._tracks = [SimpleNamespace(title=t, artists=a) for t, a in tracks]
        self._meta = SimpleNamespace(
            name="Mix", owner="Spotify", track_count=reported or len(tracks)
        )

    def get_playlist_metadata(self, _playlist_id):
        return self._meta

    def iter_playlist_tracks(self, _playlist_id):
        return iter(self._tracks)


class TestSpotifyChecks:
    """The client substitutes "Unknown Track" for a missing field and stops at the
    embed page's 100 tracks when spclient refuses it, both without an error, and the
    probe passed anything that did not raise: a renamed field or a refused token
    would have gone out to every user with the weekly run still green."""

    CHECKS = [probe.check_embed_api, probe.check_playlist_client]

    @pytest.mark.parametrize("check", CHECKS)
    def test_a_real_listing_passes(self, check):
        result, first = check(_Listing([("Song", "Artist"), ("Other", "Someone")]), "id")
        assert result.ok and "Song" in result.notes
        assert first.title == "Song"

    @pytest.mark.parametrize("check", CHECKS)
    @pytest.mark.parametrize(
        ("tracks", "why"),
        [
            ([], "listed no tracks"),
            ([("Unknown Track", "Artist")], "without its title"),
            ([("Song", "Artist"), ("", "Artist")], "without its title"),
            ([("Song", "Unknown Artist")], "without its artists"),
            ([("Song", "Artist"), ("Other", " ")], "without its artists"),
        ],
    )
    def test_a_listing_the_client_filled_in_fails(self, check, tracks, why):
        result, _ = check(_Listing(tracks), "id")
        assert not result.ok
        assert why in result.notes

    def test_a_playlist_past_the_embed_page_passes(self):
        result = probe.check_large_playlist_fallback(_Listing([("S", "A")] * 150), "id")
        assert result.ok and "150" in result.notes

    @pytest.mark.parametrize("count", [100, 99, 0])
    def test_a_playlist_cut_at_the_embed_page_fails(self, count):
        """Refused by spclient, the page's own count falls to 100 too, so the old
        "at least 100" and "expected N" both agreed with the truncated listing."""
        client = _Listing([("S", "A")] * count, reported=count)
        result = probe.check_large_playlist_fallback(client, "id")
        assert not result.ok
        assert "cut short" in result.notes
