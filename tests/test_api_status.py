"""Tests for the weekly upstream probe: what it reads as a failure, and what it lets pass.

A gated IP is refused the player, so a failed raw search proves nothing there;
anywhere else the same failure is a real alarm and must still fail the run.
The Spotify client fills a gap in Spotify's pages instead of raising, so the
probe has to look at what came back. No network is touched.
"""

from __future__ import annotations

import contextlib
import io
import os
import sys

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


class _AnsweringYDL(_RefusingYDL):
    def extract_info(self, *_args, **_kwargs):
        return {"entries": [{"title": "Rick Astley - Never Gonna Give You Up", "id": "x"}]}


class TestRawSearchCheck:
    def test_a_refusal_with_no_gate_fails(self, monkeypatch):
        monkeypatch.setattr(probe, "YoutubeDL", _RefusingYDL)
        result = probe.check_youtube_search("q")
        assert not result.ok
        assert "Requested format" in result.notes

    def test_a_refusal_on_a_gated_runner_is_reported_skipped(self, monkeypatch):
        monkeypatch.setattr(probe, "YoutubeDL", _RefusingYDL)
        result = probe.check_youtube_search("q", gated=True)
        assert result.ok
        assert result.notes.startswith("SKIPPED")

    @pytest.mark.parametrize("gated", [False, True])
    def test_an_answer_passes_either_way(self, monkeypatch, gated):
        monkeypatch.setattr(probe, "YoutubeDL", _AnsweringYDL)
        result = probe.check_youtube_search("q", gated=gated)
        assert result.ok
        assert not result.notes.startswith("SKIPPED")


class TestProbeWiring:
    """The raw check can only be read next to the real download's verdict on the gate."""

    @staticmethod
    def _run(monkeypatch, gated: bool, failing: tuple[str, str] | None = None) -> list[bool]:
        def ok(name):
            return probe.EndpointResult(name, "u", "GET", True, None, "fine")

        for name in (
            "check_oembed_validation",
            "check_large_playlist_fallback",
            "check_track_album_scrape",
            "check_retry_clients_are_live",
            "check_cookie_solver",
            "check_unavailable_detection",
            "check_lyrics_service",
        ):
            monkeypatch.setattr(probe, name, lambda *_a, _n=name, **_k: ok(_n))
        monkeypatch.setattr(probe, "check_embed_api", lambda *_a: (ok("spotify_embed_api"), None))
        monkeypatch.setattr(
            probe, "check_playlist_client", lambda *_a: (ok("playlist_client"), None)
        )

        def real_download(scraper, *_args):
            scraper._network_blocked = gated
            return ok("youtube_real_download")

        seen = []
        monkeypatch.setattr(probe, "check_real_download", real_download)
        monkeypatch.setattr(
            probe,
            "check_youtube_search",
            lambda _query, gated=False: seen.append(gated) or ok("youtube_search"),
        )
        if failing:
            check, name = failing
            broken = probe.EndpointResult(name, "u", "GET", False, None, "broken")
            monkeypatch.setattr(probe, check, lambda *_a, **_k: broken)
        with contextlib.redirect_stdout(io.StringIO()):
            assert probe.main() == (1 if failing else 0)
        return seen

    @pytest.mark.parametrize("gated", [False, True])
    def test_the_gate_verdict_reaches_the_raw_check(self, monkeypatch, gated):
        assert self._run(monkeypatch, gated) == [gated]

    @pytest.mark.parametrize(
        "failing",
        [
            ("check_large_playlist_fallback", "large_playlist_fallback"),
            ("check_track_album_scrape", "track_album_scrape"),
        ],
    )
    def test_a_playlist_cut_short_or_a_lost_album_fails_the_run(self, monkeypatch, failing):
        """Both were reported and then ignored: neither name was in the list that
        decides the exit code, so the run stayed green with either one broken."""
        self._run(monkeypatch, False, failing)


class _Listing:
    """A Spotify client that answers with a fixed playlist."""

    def __init__(self, tracks, reported=None):
        from types import SimpleNamespace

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
