"""Tests for the weekly upstream probe's reading of a bot-gated runner.

A gated IP is refused the player, so a failed raw search proves nothing there;
anywhere else the same failure is a real alarm and must still fail the run.
No network is touched.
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
    def _run(monkeypatch, gated: bool) -> list[bool]:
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
        with contextlib.redirect_stdout(io.StringIO()):
            assert probe.main() == 0
        return seen

    @pytest.mark.parametrize("gated", [False, True])
    def test_the_gate_verdict_reaches_the_raw_check(self, monkeypatch, gated):
        assert self._run(monkeypatch, gated) == [gated]
