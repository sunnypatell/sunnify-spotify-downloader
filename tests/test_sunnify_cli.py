"""Tests for the headless CLI (sunnify_cli).

No network, no downloads: command surface, settings registry parity,
config round-trips, error envelopes, and the folder lock. The real
download path is the engine's own, covered by test_sunnify_engine.py.
"""

from __future__ import annotations

import contextlib
import inspect
import json
import os
import re
import runpy
import signal
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
import requests

import sunnify_cli as cli
import sunnify_engine as engine

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _args(**kw):
    """Namespace with every download flag defaulted to None (not passed)."""
    base = {"url": "", "out": None, "json": False, "quiet": True}
    for s in engine.SETTINGS:
        if s.cli_flag:
            base[s.cli_flag.lstrip("-").replace("-", "_")] = None
    base.update(kw)
    return SimpleNamespace(**base)


class TestRegistryParity:
    """The single-source-of-truth guarantees: a new setting added to
    SETTINGS reaches config io, the scraper, and the CLI with no manual
    parity work - these tests fail loudly if that contract breaks."""

    def test_every_scraper_kwarg_is_a_real_ctor_param(self):
        params = inspect.signature(engine.MusicScraper.__init__).parameters
        for s in engine.SETTINGS:
            if s.scraper_kwarg:
                assert s.scraper_kwarg in params, f"{s.key} maps to unknown kwarg {s.scraper_kwarg}"

    def test_every_cli_flag_appears_in_download_help(self):
        help_text = (
            cli.build_parser()._subparsers._group_actions[0].choices["download"].format_help()
        )
        for s in engine.SETTINGS:
            if s.cli_flag:
                assert s.cli_flag in help_text, f"{s.cli_flag} missing from download --help"

    @pytest.mark.parametrize("folder", ["/music/100% Hits", "/music/%(prog)s %d", "/music/50%"])
    def test_a_percent_sign_in_a_saved_path_is_shown_not_formatted(
        self, monkeypatch, tmp_path, folder
    ):
        """argparse reads a help string as a format string, and checks it while the parser
        is built, so such a folder took every command down, "config --set" included."""
        (tmp_path / "config.json").write_text(
            json.dumps({"download_path": folder, "cookies_file": f"{folder}.txt"}), encoding="utf-8"
        )
        monkeypatch.setattr(engine, "_config_path", lambda: str(tmp_path / "config.json"))
        monkeypatch.setenv("COLUMNS", "200")
        download = cli.build_parser()._subparsers._group_actions[0].choices["download"]
        help_text = download.format_help()
        assert f"(default: {folder})" in help_text
        assert f"(default: {folder}.txt, from saved settings)" in help_text

    def test_load_config_keys_match_registry(self):
        cfg = engine.load_config()
        expected = {s.key for s in engine.SETTINGS} | {"version", "star_prompt_shown"}
        assert set(cfg) == expected

    def test_scraper_kwargs_from_covers_all_wired_settings(self):
        kwargs = engine.scraper_kwargs_from({s.key: s.default for s in engine.SETTINGS})
        assert set(kwargs) == {s.scraper_kwarg for s in engine.SETTINGS if s.scraper_kwarg}


class TestResolveSettings:
    def test_flag_overrides_saved_config(self):
        cfg = {s.key: s.default for s in engine.SETTINGS}
        cfg["format"] = "m4a"
        resolved = cli._resolve_settings(_args(format="flac"), cfg)
        assert resolved["format"] == "flac"

    def test_asking_for_an_order_overrides_saved_names_without_one(self):
        cfg = {**{s.key: s.default for s in engine.SETTINGS}, "title_only": True}
        assert cli._resolve_settings(_args(), cfg)["title_only"] is True
        assert cli._resolve_settings(_args(artist_first=False), cfg)["title_only"] is True
        resolved = cli._resolve_settings(_args(artist_first=True), cfg)
        assert (resolved["artist_first"], resolved["title_only"]) == (True, False)

    def test_unset_flag_falls_through_to_config(self):
        cfg = {s.key: s.default for s in engine.SETTINGS}
        cfg["artist_first"] = True
        resolved = cli._resolve_settings(_args(), cfg)
        assert resolved["artist_first"] is True

    def test_tags_are_written_whatever_the_windows_box_says(self):
        cfg = {**{s.key: s.default for s in engine.SETTINGS}, "add_meta_tags": False}
        assert engine.scraper_kwargs_from(cli._resolve_settings(_args(), cfg))["write_tags"] is True


class TestEmitter:
    def test_ndjson_events_are_parseable_lines(self, capsys):
        em = cli._Emitter(as_json=True)
        em.event("run_started", url="u", folder="f", format="mp3")
        em.event(
            "run_summary", landed=1, skipped=0, failed=0, elapsed_s=1.0, folder="f", exit_code=0
        )
        lines = capsys.readouterr().out.strip().splitlines()
        parsed = [json.loads(line) for line in lines]
        assert [p["event"] for p in parsed] == ["run_started", "run_summary"]

    def test_error_envelope_carries_code_and_hint(self, capsys):
        em = cli._Emitter(as_json=True)
        em.error("boom", code="ffmpeg_missing", hint="install it")
        parsed = json.loads(capsys.readouterr().out.strip())
        assert parsed == {
            "event": "error",
            "code": "ffmpeg_missing",
            "message": "boom",
            "hint": "install it",
        }

    @pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
    def test_json_is_plain_ascii_on_windows_and_readable_elsewhere(
        self, capsys, monkeypatch, tmp_path, platform
    ):
        """PowerShell decodes what a program prints with the old OEM code page, so a script
        there got "Beyonc├⌐" for a title and a path to a file that doesn't exist."""
        folder = tmp_path / "Müzik 아이유"
        folder.mkdir()
        monkeypatch.setattr(cli.sys, "platform", platform)
        cli._Emitter(as_json=True).event("track_done", file=str(folder))
        event = capsys.readouterr().out
        cli.cmd_status(SimpleNamespace(folder=str(folder), json=True))
        document = capsys.readouterr().out
        assert json.loads(event)["file"] == json.loads(document)["folder"] == str(folder)
        assert event.isascii() == document.isascii() == (platform == "win32")

    def test_quiet_suppresses_human_progress_not_errors(self, capsys):
        em = cli._Emitter(as_json=False, quiet=True)
        em.event("track_done", file="x.mp3")
        em.event("progress", message="busy")
        em.event("warning", message="only the first 100 tracks")
        em.error("kept", hint=None)
        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == "  ! only the first 100 tracks\nerror: kept\n"


class TestDownloadGuards:
    """Fatal-path guards return typed envelopes without touching the network."""

    def test_invalid_url_is_fatal_with_code(self, capsys):
        rc = cli.cmd_download(_args(url="https://example.com/nope", json=True))
        assert rc == cli.EXIT_FATAL
        assert json.loads(capsys.readouterr().out)["code"] == "invalid_url"

    def test_missing_ffmpeg_is_fatal_with_code(self, tmp_path, capsys):
        with patch.object(engine, "get_ffmpeg_path", return_value=None):
            rc = cli.cmd_download(
                _args(
                    url="https://open.spotify.com/track/0VjIjW4GlUZAMYd2vXMi3b",
                    out=str(tmp_path),
                    json=True,
                )
            )
        assert rc == cli.EXIT_FATAL
        assert json.loads(capsys.readouterr().out)["code"] == "ffmpeg_missing"

    def test_locked_folder_is_fatal_and_still_ends_with_run_summary(self, tmp_path, capsys):
        locked = engine.FolderLockedError("another Sunnify download (pid 42) is already writing")
        with (
            patch.object(engine, "get_ffmpeg_path", return_value=str(tmp_path)),
            patch.object(engine.MusicScraper, "scrape_playlist", side_effect=locked),
        ):
            rc = cli.cmd_download(
                _args(
                    url="https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M",
                    out=str(tmp_path),
                    json=True,
                )
            )
        events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
        assert rc == cli.EXIT_FATAL
        assert [e["event"] for e in events] == ["run_started", "error", "run_summary"]
        assert events[1]["code"] == "folder_locked"
        assert events[-1]["exit_code"] == cli.EXIT_FATAL

    def test_run_failure_after_start_still_ends_with_run_summary(self, tmp_path, capsys):
        with (
            patch.object(engine, "get_ffmpeg_path", return_value=str(tmp_path)),
            patch.object(engine.MusicScraper, "scrape_track", side_effect=RuntimeError("boom")),
        ):
            rc = cli.cmd_download(
                _args(
                    url="https://open.spotify.com/track/0VjIjW4GlUZAMYd2vXMi3b",
                    out=str(tmp_path),
                    json=True,
                )
            )
        events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
        assert rc == cli.EXIT_FATAL
        assert events[1]["code"] == "run_failed"
        assert events[-1]["event"] == "run_summary"

    def test_the_summary_points_at_the_failed_list_and_the_start_names_the_cover_size(
        self, tmp_path, capsys
    ):
        listing = str(tmp_path / "Mix" / "Failed downloads.txt")

        def run(scraper, *_args):
            scraper._failed_tracks.append("Lost")
            scraper.failed_list_path = listing

        with (
            patch.object(engine, "get_ffmpeg_path", return_value=str(tmp_path)),
            patch.object(engine.MusicScraper, "scrape_playlist", autospec=True, side_effect=run),
        ):
            rc = cli.cmd_download(
                _args(
                    url="https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M",
                    out=str(tmp_path),
                    json=True,
                    cover_size="300",
                )
            )
        events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
        assert rc == cli.EXIT_PARTIAL
        assert events[0]["cover_size"] == "300"
        assert events[-1]["failed_list"] == listing
        assert events[-1]["failed_titles"] == ["Lost"]
        assert events[-1]["closest_titles"] == []
        assert events[-1]["closest_list"] is None

    def test_a_listing_spotify_cut_is_not_a_success(self, tmp_path, capsys):
        """Exit 0 means everything asked for is on disk."""

        def run(scraper, *_args):
            scraper.short_listing = "Spotify listed only the first 100 tracks"
            scraper.error_signal.emit(scraper.short_listing)

        url = "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"
        with (
            patch.object(engine, "get_ffmpeg_path", return_value=str(tmp_path)),
            patch.object(engine.MusicScraper, "scrape_playlist", autospec=True, side_effect=run),
        ):
            rc = cli.cmd_download(_args(url=url, out=str(tmp_path), json=True))
        events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
        assert rc == events[-1]["exit_code"] == cli.EXIT_PARTIAL
        assert {"event": "warning", "message": "Spotify listed only the first 100 tracks"} in events

    @pytest.mark.parametrize("cut", [True, False])
    def test_info_keeps_a_cut_listing_and_says_it_is_one(self, capsys, cut):
        from spotifydown_api import ShortListingError

        said = "Spotify listed only the first 100 tracks"

        def listing(*_a, **_k):
            yield SimpleNamespace(spotify_id="a", title="A", artists="B", duration_ms=1)
            if cut:
                raise ShortListingError(said)

        for as_json in (True, False):
            with patch.object(cli, "PlaylistClient") as client:
                client.return_value.iter_playlist_tracks.side_effect = listing
                client.return_value.get_playlist_metadata.return_value = SimpleNamespace(
                    name="Mix", owner="Me"
                )
                rc = cli.cmd_info(
                    SimpleNamespace(url="https://open.spotify.com/playlist/abc123", json=as_json)
                )
            assert rc == (cli.EXIT_PARTIAL if cut else cli.EXIT_OK)
            captured = capsys.readouterr()
            if as_json:
                payload = json.loads(captured.out)
                assert payload["track_count"] == 1
                assert payload["warning"] == (said if cut else None)
            else:
                assert "A - B" in captured.out
                assert captured.err == (f"  ! {said}\n" if cut else "")

    @pytest.mark.parametrize("cut", [True, False])
    def test_info_says_how_many_songs_have_no_name(self, capsys, cut):
        from spotifydown_api import ShortListingError

        said = 'Spotify gave no details for 2 of the 3 songs, listed here as "Unknown Artist"'

        def listing(*_a, **_k):
            for stand_in in (False, True, True):
                yield SimpleNamespace(
                    spotify_id="a", title="A", artists="B", duration_ms=1, stand_in=stand_in
                )
            if cut:
                raise ShortListingError("Only the first 100 tracks")

        with patch.object(cli, "PlaylistClient") as client:
            client.return_value.iter_playlist_tracks.side_effect = listing
            client.return_value.get_playlist_metadata.return_value = SimpleNamespace(
                name="Mix", owner="Me"
            )
            rc = cli.cmd_info(
                SimpleNamespace(url="https://open.spotify.com/playlist/abc123", json=True)
            )
        assert rc == cli.EXIT_PARTIAL
        payload = json.loads(capsys.readouterr().out)
        assert payload["track_count"] == 3
        assert payload["warning"] == (f"Only the first 100 tracks. {said}" if cut else said)

    def test_progress_is_not_a_warning(self, tmp_path, capsys):
        """Every tenth track of a listing was printed with the "!" of a failure and sent
        to scripts as a warning."""

        def run(scraper, *_args):
            scraper.status_signal.emit("Fetching track metadata (10 of 150)...")
            scraper.error_signal.emit("'Lost' not found on YouTube")

        url = "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"
        for as_json in (True, False):
            with (
                patch.object(engine, "get_ffmpeg_path", return_value=str(tmp_path)),
                patch.object(
                    engine.MusicScraper, "scrape_playlist", autospec=True, side_effect=run
                ),
            ):
                cli.cmd_download(_args(url=url, out=str(tmp_path), json=as_json, quiet=False))
            lines = capsys.readouterr().out.splitlines()
            if as_json:
                assert [json.loads(line)["event"] for line in lines] == [
                    "run_started",
                    "progress",
                    "warning",
                    "run_summary",
                ]
            else:
                assert lines[1:3] == [
                    "  · Fetching track metadata (10 of 150)...",
                    "  ! 'Lost' not found on YouTube",
                ]

    def test_scripts_see_the_documented_events_and_no_others(self, tmp_path, capsys):
        """The engine tells a window more than docs/CLI.md promises a script."""

        def run(scraper, *_args):
            scraper.song_Album.emit("Mix")
            scraper.count_updated.emit(1)
            scraper.PlaylistCompleted.emit("Done!")

        url = "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"
        with (
            patch.object(engine, "get_ffmpeg_path", return_value=str(tmp_path)),
            patch.object(engine.MusicScraper, "scrape_playlist", autospec=True, side_effect=run),
        ):
            cli.cmd_download(_args(url=url, out=str(tmp_path), json=True))
        lines = capsys.readouterr().out.splitlines()
        assert [json.loads(line)["event"] for line in lines] == ["run_started", "run_summary"]
        with open(os.path.join(REPO_ROOT, "docs", "CLI.md"), encoding="utf-8") as docs:
            documented = set(re.findall(r'^\{"event": "(\w+)"', docs.read(), re.MULTILINE))
        assert documented == {*cli._EVENTS, "error"}

    def test_the_summary_names_the_closest_results_and_their_list(self, tmp_path, capsys):
        listing = str(tmp_path / "Mix" / "Closest results.txt")

        def run(scraper, *_args):
            scraper._closest_titles.append("Guess")
            scraper.closest_list_path = listing

        url = "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"
        for as_json in (True, False):
            with (
                patch.object(engine, "get_ffmpeg_path", return_value=str(tmp_path)),
                patch.object(
                    engine.MusicScraper, "scrape_playlist", autospec=True, side_effect=run
                ),
            ):
                rc = cli.cmd_download(_args(url=url, out=str(tmp_path), json=as_json))
            assert rc == cli.EXIT_OK  # a closest result is saved, not failed
            captured = capsys.readouterr()
            if as_json:
                summary = json.loads(captured.out.splitlines()[-1])
                assert summary["closest_titles"] == ["Guess"]
                assert summary["closest_list"] == listing
                assert captured.err == ""
            else:
                assert "closest result, check it is the right song: Guess" in captured.err
                assert f"listed in: {listing}" in captured.err

    def test_unusable_cookies_file_is_fatal_with_code(self, tmp_path, capsys):
        with patch.object(engine, "get_ffmpeg_path", return_value=str(tmp_path)):
            rc = cli.cmd_download(
                _args(
                    url="https://open.spotify.com/track/0VjIjW4GlUZAMYd2vXMi3b",
                    out=str(tmp_path),
                    json=True,
                    cookies=str(tmp_path / "missing.txt"),
                )
            )
        assert rc == cli.EXIT_FATAL
        assert json.loads(capsys.readouterr().out)["code"] == "cookies_unusable"

    def test_cookies_without_deno_is_fatal_with_code(self, tmp_path, capsys):
        cookies = tmp_path / "cookies.txt"
        cookies.write_text(
            "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t2147483647\tPREF\tx\n",
            encoding="utf-8",
        )
        with (
            patch.object(engine, "get_ffmpeg_path", return_value=str(tmp_path)),
            patch.object(engine, "find_js_runtime", return_value=None),
        ):
            rc = cli.cmd_download(
                _args(
                    url="https://open.spotify.com/track/0VjIjW4GlUZAMYd2vXMi3b",
                    out=str(tmp_path),
                    json=True,
                    cookies=str(cookies),
                )
            )
        assert rc == cli.EXIT_FATAL
        assert json.loads(capsys.readouterr().out)["code"] == "deno_missing"

    def test_empty_cookies_flag_turns_saved_cookies_off(self):
        cfg = {s.key: s.default for s in engine.SETTINGS}
        cfg["cookies_file"] = "/saved/cookies.txt"
        assert not cli._resolve_settings(_args(cookies=""), cfg)["cookies_file"]


class TestShortLinks:
    """The links Spotify's phone app shares for some people, through both commands."""

    SHORT = "https://spotify.link/GF5WB1kgNDb"
    FULL = "https://open.spotify.com/playlist/6tnwlnLiTMm8V98r976dv1"
    OFFLINE = requests.ConnectionError("no route")
    NOWHERE = SimpleNamespace(status_code=200, headers={})

    def _run(self, tmp_path, answer, *argv):
        """What each command says to the short link, and the links the engine was given."""
        args = cli.build_parser().parse_args([*argv, self.SHORT, "--json"])
        listed = MagicMock()
        listed.return_value.get_playlist_metadata.return_value = SimpleNamespace(
            name="Mix", owner="Me"
        )
        with (
            patch("requests.get", side_effect=[answer]),
            patch.object(engine, "get_ffmpeg_path", return_value=str(tmp_path)),
            patch.object(engine.MusicScraper, "scrape") as scrape,
            patch.object(cli, "PlaylistClient", listed),
        ):
            rc = args.func(args)
        return rc, scrape, listed.return_value.get_playlist_metadata

    def test_the_full_link_is_what_runs_and_what_is_reported(self, tmp_path, capsys):
        answer = SimpleNamespace(status_code=307, headers={"Location": f"{self.FULL}?si=1"})
        rc, scrape, _ = self._run(tmp_path, answer, "download", "-o", str(tmp_path))
        started = json.loads(capsys.readouterr().out.splitlines()[0])
        assert rc == cli.EXIT_OK
        assert (started["url"], started["type"]) == (self.FULL, "playlist")
        scrape.assert_called_once_with(self.FULL, str(tmp_path))

        rc, _, looked_at = self._run(tmp_path, answer, "info")
        assert rc == cli.EXIT_OK
        assert json.loads(capsys.readouterr().out)["id"] == "6tnwlnLiTMm8V98r976dv1"
        looked_at.assert_called_once_with("6tnwlnLiTMm8V98r976dv1", content_type="playlist")

    @pytest.mark.parametrize(
        ("command", "answer", "code", "words"),
        [
            ("download", OFFLINE, "run_failed", "Could not reach Spotify"),
            ("info", OFFLINE, "metadata_fetch_failed", "Could not reach Spotify"),
            ("download", NOWHERE, "invalid_url", f"playlist/album/track url: {SHORT}"),
            ("info", NOWHERE, "invalid_url", f"playlist/album/track url: {SHORT}"),
        ],
    )
    def test_out_of_reach_and_not_music_are_told_apart(
        self, tmp_path, capsys, command, answer, code, words
    ):
        rc, scrape, looked_at = self._run(tmp_path, answer, command)
        said = json.loads(capsys.readouterr().out)
        assert (rc, said["code"]) == (cli.EXIT_FATAL, code)
        assert words in said["message"]
        assert not scrape.called and not looked_at.called


class TestCtrlC:
    """The Linux binary starts through a launcher that passes signals on, and the terminal
    sends them to both, so the app sees one Ctrl+C twice, a few milliseconds apart."""

    @pytest.fixture(autouse=True)
    def _keep_the_handler(self):
        previous = signal.getsignal(signal.SIGINT)
        yield
        signal.signal(signal.SIGINT, previous)

    @staticmethod
    def _run(tmp_path, *presses):
        """A run that gets ^C at each of these moments, in seconds."""
        clock = SimpleNamespace(now=100.0)

        def run(_scraper, *_args):
            for at in presses:
                clock.now = 100.0 + at
                signal.raise_signal(signal.SIGINT)

        with (
            patch.object(cli, "time", SimpleNamespace(monotonic=lambda: clock.now)),
            patch.object(cli.os, "_exit", side_effect=SystemExit),
            patch.object(engine, "get_ffmpeg_path", return_value=str(tmp_path)),
            patch.object(engine.MusicScraper, "scrape_playlist", autospec=True, side_effect=run),
        ):
            url = "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"
            return cli.cmd_download(_args(url=url, out=str(tmp_path), json=True))

    def test_one_press_seen_twice_still_finishes_the_songs_in_flight(self, tmp_path, capsys):
        assert self._run(tmp_path, 0, 0.004) == cli.EXIT_PARTIAL
        events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
        assert [e["event"] for e in events] == ["run_started", "error", "run_summary"]
        assert events[-1]["stopped"] is True

    @pytest.mark.parametrize(
        ("same_press", "presses"),
        [(0.5, (0, 0.6)), (0.5, (0, 0.004, 5, 5.004)), (cli._SAME_PRESS_S, (0, 0.1))],
    )
    def test_a_second_press_quits_at_once(self, monkeypatch, tmp_path, same_press, presses):
        monkeypatch.setattr(cli, "_SAME_PRESS_S", same_press)
        with pytest.raises(SystemExit):
            self._run(tmp_path, *presses)

    @pytest.mark.parametrize(
        ("platform", "frozen", "seconds"),
        [("linux", True, 0.5), ("linux", False, 0.05), ("darwin", True, 0.05)],
    )
    def test_only_the_linux_binary_waits_long(self, monkeypatch, platform, frozen, seconds):
        monkeypatch.setattr(sys, "platform", platform)
        monkeypatch.setattr(sys, "frozen", frozen, raising=False)
        assert runpy.run_path(cli.__file__)["_SAME_PRESS_S"] == seconds

    def test_quitting_at_once_leaves_no_copy_of_the_users_cookies(self, monkeypatch, tmp_path):
        temp = tmp_path / "temp"
        temp.mkdir()
        monkeypatch.setattr(tempfile, "tempdir", str(temp))
        for pid in (os.getpid(), 1):
            (temp / f"sunnify-cookies-{pid}-x.txt").touch()
        with pytest.raises(SystemExit):
            self._run(tmp_path, 0, 5)
        assert [p.name for p in temp.iterdir()] == ["sunnify-cookies-1-x.txt"]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends a process without a signal")
class TestEndedFromOutside:
    """A service manager sends SIGTERM and a closed terminal SIGHUP, which nohup ignores."""

    @pytest.mark.parametrize(
        ("name", "before", "ended"),
        [("SIGTERM", "SIG_DFL", True), ("SIGHUP", "SIG_DFL", True), ("SIGHUP", "SIG_IGN", False)],
    )
    def test_the_cookie_copies_go_and_the_signal_still_ends_the_run(
        self, tmp_path, name, before, ended
    ):
        code = (
            "import os, signal, tempfile\n"
            "import sunnify_cli as cli\n"
            "for pid in (os.getpid(), 1):\n"
            "    copy = os.path.join(tempfile.gettempdir(), f'sunnify-cookies-{pid}-x.txt')\n"
            "    open(copy, 'w').close()\n"
            f"signal.signal(signal.{name}, signal.{before})\n"
            f"cli.cmd_config = lambda _args: os.kill(os.getpid(), signal.{name}) or 0\n"
            "raise SystemExit(cli.main(['config']))\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=REPO_ROOT,
            env={**os.environ, "TMPDIR": str(tmp_path)},
        )
        assert result.returncode == (-getattr(signal, name) if ended else 0), result.stderr
        left = [p.name for p in tmp_path.glob("sunnify-cookies-*")]
        assert "sunnify-cookies-1-x.txt" in left
        assert len(left) == (1 if ended else 2)


class TestStatusLock:
    def test_status_reports_the_engine_lock_holder(self, tmp_path, capsys):
        (tmp_path / engine.LOCK_FILENAME).write_text(str(os.getppid()), encoding="utf-8")
        assert cli.cmd_status(SimpleNamespace(folder=str(tmp_path), json=True)) == cli.EXIT_OK
        payload = json.loads(capsys.readouterr().out)
        assert payload["download_in_progress"] is True
        assert payload["active_pid"] == os.getppid()
        assert payload["active_folders"] == [str(tmp_path)]

    def test_the_download_folder_reports_a_playlist_being_written_inside_it(self, tmp_path, capsys):
        """A playlist run locks the playlist's own folder, and status with no
        argument looks at the folder above it."""
        locks = {"Done": None, "Crashed": 2**30, "Own pid": os.getpid(), "Mix": os.getppid()}
        for name, pid in locks.items():
            (tmp_path / name).mkdir()
            if pid:
                (tmp_path / name / engine.LOCK_FILENAME).write_text(str(pid), encoding="utf-8")
        (tmp_path / "Song.mp3").write_bytes(b"x")
        cli.cmd_status(SimpleNamespace(folder=str(tmp_path), json=True))
        payload = json.loads(capsys.readouterr().out)
        assert payload["download_in_progress"] is True
        assert payload["active_pid"] == os.getppid()
        assert payload["active_folders"] == [str(tmp_path / "Mix")]
        assert payload["audio_files"] == 1
        cli.cmd_status(SimpleNamespace(folder=str(tmp_path), json=False))
        assert f"downloading now in Mix (pid {os.getppid()})" in capsys.readouterr().out


class TestDoctorEngineChecks:
    """doctor used to pass while every download failed: nothing in it touched
    youtube, and it had no opinion on a three-month-old engine."""

    @staticmethod
    def _youtube(info=None, error=None, raises=None):
        """A stand-in for MusicScraper._youtube that answers like yt-dlp would."""

        @contextlib.contextmanager
        def fake(_self, opts):
            ydl = MagicMock()
            if raises:
                ydl.extract_info.side_effect = raises
            else:
                ydl.extract_info.return_value = info
            if error:
                opts["logger"].error(error)
            yield ydl

        return patch.object(engine.MusicScraper, "_youtube", fake)

    def test_a_resolved_stream_passes(self):
        with self._youtube(info={"url": "https://rr.example/audio"}):
            check = cli._youtube_check(None, None)
        assert check == {
            "check": "youtube",
            "ok": True,
            "detail": "audio stream resolved without cookies",
        }

    def test_cookies_are_named_only_when_they_were_used(self, tmp_path):
        good = tmp_path / "cookies.txt"
        good.write_text(
            "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t2000000000\tSID\tx\n"
        )
        with self._youtube(info={"url": "https://rr.example/audio"}):
            used = cli._youtube_check(str(good), None)
            unreadable = cli._youtube_check(str(tmp_path / "gone.txt"), None)
        assert used["detail"] == "audio stream resolved with your cookies"
        assert unreadable["detail"] == "audio stream resolved without cookies"

    def test_the_issue_131_failure_is_reported_with_the_way_out(self):
        reason = "ERROR: [youtube] dQw4w9WgXcQ: The page needs to be reloaded."
        with self._youtube(info=None, error=reason):
            check = cli._youtube_check("/some/cookies.txt", "2026.11.23")
        assert check["ok"] is False
        assert "The page needs to be reloaded" in check["detail"]
        assert "yt-dlp 2026.11.23 is out and may fix this" in check["detail"]

    def test_a_bot_gate_is_explained_rather_than_blamed_on_the_engine(self):
        with self._youtube(raises=RuntimeError("Sign in to confirm you're not a bot")):
            check = cli._youtube_check(None, "2026.11.23")
        assert check["ok"] is False
        assert "prove it isn't a bot" in check["detail"]
        assert "or use cookies" in check["detail"]
        assert "may fix this" not in check["detail"]

    def test_a_bot_gate_with_cookies_loaded_blames_the_cookies(self, tmp_path):
        jar = tmp_path / "cookies.txt"
        jar.write_text(
            "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t2000000000\tSID\tx\n"
        )
        with self._youtube(raises=RuntimeError("Sign in to confirm you're not a bot")):
            check = cli._youtube_check(str(jar), None)
        assert check["ok"] is False
        assert "they have usually expired, export them again" in check["detail"]
        assert "or use cookies" not in check["detail"]

    @pytest.mark.parametrize(
        ("pypi", "expected"),
        [("2026.11.23", "2026.11.23"), ("2026.8.19", None), ("2026.08.19", None), ("", None)],
    )
    def test_newer_engine_compares_date_versions_as_numbers(self, pypi, expected):
        response = MagicMock(status_code=200)
        response.json.return_value = {"info": {"version": pypi}}
        with patch.object(engine.requests, "get", return_value=response):
            assert cli._newer_engine("2026.08.19") == expected

    def _doctor(self, capsys):
        with (
            patch.object(engine.requests, "get", side_effect=OSError("offline")),
            patch.object(cli, "SpotifyEmbedAPI"),
            self._youtube(info={"url": "https://rr.example/audio"}),
        ):
            rc = cli.cmd_doctor(SimpleNamespace(json=True))
        return rc, {c["check"]: c for c in json.loads(capsys.readouterr().out)["checks"]}

    def test_an_unusable_settings_folder_is_a_failed_check_not_a_crash(self, capsys):
        with patch.object(engine, "_config_dir", side_effect=PermissionError("denied: /home/x")):
            rc, checks = self._doctor(capsys)
        assert rc == cli.EXIT_FATAL
        assert checks["config"]["ok"] is False
        assert "denied: /home/x" in checks["config"]["detail"]
        assert checks["youtube"]["ok"] is True

    @pytest.mark.parametrize("saved", ['{"format": "flac",', '{"download_path": "/m/M\xfcz"}'])
    def test_an_unreadable_settings_file_is_a_failed_check(self, tmp_path, capsys, saved):
        """The app runs on with the defaults, so this check is where a user finds out."""
        cfg_file = tmp_path / "config.json"
        cfg_file.write_bytes(saved.encode("cp1252"))
        with patch.object(engine, "_config_dir", return_value=str(tmp_path)):
            _, checks = self._doctor(capsys)
        assert checks["config"]["ok"] is False
        assert str(cfg_file) in checks["config"]["detail"]

    def test_doctor_does_not_credit_cookies_it_just_refused(self, tmp_path, capsys):
        """A file exported from the wrong tab loads fine and holds nothing for youtube."""
        jar = tmp_path / "cookies.txt"
        jar.write_text(
            "# Netscape HTTP Cookie File\n.example.com\tTRUE\t/\tTRUE\t2000000000\tSID\tx\n"
        )
        (tmp_path / "config.json").write_text(json.dumps({"cookies_file": str(jar)}))
        with patch.object(engine, "_config_dir", return_value=str(tmp_path)):
            _, checks = self._doctor(capsys)
        assert "no youtube.com cookies" in checks["youtube_cookies"]["detail"]
        assert checks["youtube"]["detail"] == "audio stream resolved without cookies"

    def test_newer_engine_is_silent_when_pypi_is_unreachable(self):
        with patch.object(engine.requests, "get", side_effect=OSError("offline")):
            assert cli._newer_engine("2026.08.19") is None


class TestStatusManifest:
    def test_status_survives_lines_that_are_not_records(self, tmp_path, capsys):
        (tmp_path / "a.mp3").write_bytes(b"x")
        (tmp_path / engine.MANIFEST_FILENAME).write_text(
            '42\n[]\n"text"\nnot json\n{"id": "id_a", "file": "a.mp3"}\n', encoding="utf-8"
        )
        assert cli.cmd_status(SimpleNamespace(folder=str(tmp_path), json=True)) == cli.EXIT_OK
        assert json.loads(capsys.readouterr().out)["manifest_entries"] == 1


class TestConfigCommand:
    def _run(self, tmp_path, *set_pairs, as_json=False):
        cfg_file = tmp_path / "config.json"
        with patch.object(engine, "_config_path", return_value=str(cfg_file)):
            args = SimpleNamespace(set=list(set_pairs) or None, json=as_json)
            rc = cli.cmd_config(args)
        return rc, cfg_file

    def test_set_persists_and_validates(self, tmp_path, capsys):
        rc, cfg_file = self._run(tmp_path, "format=flac", "artist_first=true")
        assert rc == cli.EXIT_OK
        saved = json.loads(cfg_file.read_text())
        assert saved["format"] == "flac"
        assert saved["artist_first"] is True

    def test_a_tilde_means_the_home_folder(self, tmp_path):
        """The window takes the saved path as it is, so a literal ~ became a folder
        with that name. Files written by older versions still hold one."""
        home = os.path.expanduser("~")
        _, cfg_file = self._run(tmp_path, "download_path=~/Music/X")
        assert json.loads(cfg_file.read_text())["download_path"] == os.path.join(home, "Music", "X")
        cfg_file.write_text('{"download_path": "~/Music/X", "cookies_file": ""}')
        with patch.object(engine, "_config_path", return_value=str(cfg_file)):
            cfg = engine.load_config()
        assert (cfg["download_path"], cfg["cookies_file"]) == (f"{home}/Music/X", "")

    def test_a_relative_path_is_kept_as_the_place_it_named(self, tmp_path, monkeypatch):
        """The window opens in another folder than the shell the setting was typed in."""
        monkeypatch.chdir(tmp_path)
        _, cfg_file = self._run(tmp_path, "cookies_file=cookies.txt", "download_path=")
        saved = json.loads(cfg_file.read_text())
        assert saved["cookies_file"] == os.path.join(os.getcwd(), "cookies.txt")
        assert saved["download_path"] == ""

    def test_a_setting_that_was_not_saved_is_an_error(self, capsys):
        with patch.object(engine, "_config_dir", side_effect=PermissionError("denied")):
            rc = cli.cmd_config(SimpleNamespace(set=["format=flac"], json=True))
        out = json.loads(capsys.readouterr().out)
        assert (rc, out["code"]) == (cli.EXIT_FATAL, "config_not_saved")

    def test_replacing_an_unreadable_file_is_said(self, tmp_path, capsys):
        (tmp_path / "config.json").write_bytes(b'{"download_path": "/m/M\xfcz"}')
        rc, cfg_file = self._run(tmp_path, "format=flac", as_json=True)
        out, err = capsys.readouterr()
        assert (rc, json.loads(out)["format"]) == (cli.EXIT_OK, "flac")
        assert "could not be read" in err and str(cfg_file) in err
        self._run(tmp_path)
        assert capsys.readouterr().err == ""

    def test_bad_value_is_usage_error(self, tmp_path, capsys):
        rc, _ = self._run(tmp_path, "format=wma")
        assert rc == cli.EXIT_USAGE

    def test_unknown_key_is_usage_error(self, tmp_path, capsys):
        rc, _ = self._run(tmp_path, "volume=11")
        assert rc == cli.EXIT_USAGE

    def test_internal_state_is_hidden_from_output(self, tmp_path, capsys):
        rc, _ = self._run(tmp_path, as_json=True)
        shown = json.loads(capsys.readouterr().out)
        assert "star_prompt_shown" not in shown
        assert "version" not in shown


class TestStatusCommand:
    def test_reads_manifest_basenames(self, tmp_path, capsys):
        (tmp_path / engine.MANIFEST_FILENAME).write_text(
            json.dumps({"id": "a", "file": "here.mp3"})
            + "\n"
            + json.dumps({"id": "b", "file": "gone.mp3"})
            + "\n"
        )
        (tmp_path / "here.mp3").write_bytes(b"x")
        rc = cli.cmd_status(SimpleNamespace(folder=str(tmp_path), json=True))
        assert rc == cli.EXIT_OK
        payload = json.loads(capsys.readouterr().out)
        assert payload["audio_files"] == 1
        assert payload["recorded_but_missing"] == 1
        assert payload["download_in_progress"] is False

    def test_a_song_saved_again_under_another_name_is_not_missing(self, tmp_path, capsys):
        records = [("a", "Song.mp3"), ("a", "Song.flac"), ("", "Closest.mp3"), ("", "Gone.mp3")]
        (tmp_path / engine.MANIFEST_FILENAME).write_text(
            "".join(json.dumps({"id": i, "file": f}) + "\n" for i, f in records)
        )
        for name in ("Song.flac", "Closest.mp3"):
            (tmp_path / name).write_bytes(b"x")
        cli.cmd_status(SimpleNamespace(folder=str(tmp_path), json=True))
        payload = json.loads(capsys.readouterr().out)
        assert (payload["manifest_entries"], payload["recorded_but_missing"]) == (4, 1)


class TestBinaryDispatch:
    """The one binary serves both personalities; these drive the real
    dispatch through a subprocess exactly as a shell would."""

    def _run(self, *argv):
        return subprocess.run(
            [sys.executable, os.path.join(REPO_ROOT, "Spotify_Downloader.py"), *argv],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=REPO_ROOT,
        )

    def test_version_via_dispatch(self):
        result = self._run("--version")
        assert result.returncode == 0
        assert result.stdout.strip() == f"sunnify {engine.__version__}"

    def test_help_lists_all_commands(self):
        result = self._run("--help")
        assert result.returncode == 0
        for command in ("download", "info", "status", "config", "doctor"):
            assert command in result.stdout

    def test_unknown_command_is_usage_error(self):
        result = self._run("download")  # missing url
        assert result.returncode == cli.EXIT_USAGE

    def test_conflicting_naming_flags_are_rejected(self):
        result = self._run("download", "spotify:track:x", "--title-only", "--artist-first")
        assert result.returncode == cli.EXIT_USAGE
        assert "conflict" in result.stderr

    def test_title_only_with_no_artist_first_is_fine(self):
        result = self._run("download", "not-a-url", "--title-only", "--no-artist-first")
        # passes the conflict guard, fails later on the url as usual
        assert result.returncode == cli.EXIT_FATAL
        assert "conflict" not in result.stderr

    def test_typoed_command_suggests_instead_of_launching_gui(self):
        result = self._run("downlaod", "some-url")
        assert result.returncode == cli.EXIT_USAGE
        assert "did you mean 'download'" in result.stderr

    def test_typoed_command_is_case_insensitive(self):
        result = self._run("Download", "some-url")
        assert result.returncode == cli.EXIT_USAGE
        assert "did you mean 'download'" in result.stderr

    def test_unknown_word_is_rejected_not_swallowed(self):
        result = self._run("upgrade")
        assert result.returncode == cli.EXIT_USAGE
        assert "unknown command 'upgrade'" in result.stderr

    @pytest.mark.parametrize("link", ["https://open.spotify.com/track/x", "spotify:track:x"])
    def test_a_link_without_the_command_is_not_dropped_for_a_window(self, link):
        result = self._run(link)
        assert result.returncode == cli.EXIT_USAGE
        assert "sunnify download <link>" in result.stderr

    @pytest.mark.parametrize("flags", [("--json",), ("-f", "flac")])
    def test_a_flag_before_the_command_is_not_a_window_launch(self, flags):
        result = self._run(*flags, "download", "https://open.spotify.com/track/x")
        assert result.returncode == cli.EXIT_USAGE
        assert "usage: sunnify" in result.stderr

    def test_help_command_alias(self):
        result = self._run("help")
        assert result.returncode == 0
        assert "usage: sunnify" in result.stdout

    def test_help_command_with_topic(self):
        result = self._run("help", "download")
        assert result.returncode == 0
        assert "usage: sunnify download" in result.stdout


class TestNoDisplayLibraries:
    """On a server or in a container qt's gui modules can't load (no libGL, no
    libEGL). The app's own file imports them at the top, and even --version died
    there. Each test runs that entry point in a process where they fail."""

    # what a missing shared library looks like to python: the import raises
    BLOCK_GUI = (
        "import sys, runpy\n"
        "sys.modules['PyQt6.QtGui'] = None\n"
        "sys.modules['PyQt6.QtWidgets'] = None\n"
        "sys.argv = ['Spotify_Downloader.py'] + sys.argv[1:]\n"
        "runpy.run_path('Spotify_Downloader.py', run_name='__main__')\n"
    )

    def _run(self, *argv, tmp_path):
        env = {**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}
        return subprocess.run(
            [sys.executable, "-c", self.BLOCK_GUI, *argv],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=REPO_ROOT,
            env=env,
        )

    def test_version_answers(self, tmp_path):
        result = self._run("--version", tmp_path=tmp_path)
        assert (result.returncode, result.stdout.strip()) == (0, f"sunnify {engine.__version__}")

    def test_config_and_status_run(self, tmp_path):
        config = self._run("config", "--json", tmp_path=tmp_path)
        assert config.returncode == 0, config.stderr
        assert json.loads(config.stdout)["format"] == "mp3"
        status = self._run("status", str(tmp_path), "--json", tmp_path=tmp_path)
        assert status.returncode == 0, status.stderr
        assert json.loads(status.stdout)["manifest_entries"] == 0

    def test_the_engine_builds(self, tmp_path):
        code = self.BLOCK_GUI.replace(
            "runpy.run_path('Spotify_Downloader.py', run_name='__main__')",
            "import Spotify_Downloader as sd\n"
            "assert sd.GUI_IMPORT_ERROR is not None\n"
            "print(type(sd.engine.MusicScraper()).__name__)",
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=REPO_ROOT,
            env={**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)},
        )
        assert (result.returncode, result.stdout.strip()) == (0, "MusicScraper"), result.stderr

    @pytest.mark.parametrize("argv", [(), ("-psn_0_12345",)])  # macos adds the second one
    def test_asking_for_the_window_says_why_it_cannot_open(self, tmp_path, argv):
        result = self._run(*argv, tmp_path=tmp_path)
        assert result.returncode == 1
        assert "desktop window can't start here" in result.stderr
        assert "sunnify --help" in result.stderr
        assert "Traceback" not in result.stderr


class TestWithoutQt:
    """The `sunnify` command is the engine and the terminal, so it runs where Qt can't."""

    @pytest.mark.parametrize("argv", [["--version"], ["config", "--json"], ["status", "."]])
    def test_the_command_never_loads_it(self, tmp_path, argv):
        code = (
            "import sys\n"
            "sys.modules['PyQt6'] = None\n"  # any import of it, or of anything in it, now raises
            "import sunnify_cli\n"
            f"raise SystemExit(sunnify_cli.main({argv}))\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=REPO_ROOT,
            env={**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)},
        )
        assert (result.returncode, result.stderr) == (0, "")
