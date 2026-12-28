"""Tests for the Android app's side of the engine, android/app/src/main/python/sunnify_android.py.

Nothing in it is Android's own, so all of it runs here. What only a phone can show, like the
converters and the shared Download folder, is in android/app/src/androidTest.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import spotifydown_api
import sunnify_engine as engine
from tests import test_sunnify_engine as fakes

sys.path.insert(0, str(Path(__file__).parent.parent / "android/app/src/main/python"))
import sunnify_android  # noqa: E402

pytestmark = pytest.mark.skipif(os.name == "nt", reason="it links programs the way Android needs")

PLAYLIST = "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"
TRACK = "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC"


def _install(folder: Path, ffmpeg: str) -> str:
    """The folder an install unpacks its programs into, which is a new one after each update."""
    folder.mkdir()
    for name, words in (
        ("ffmpeg", f"ffmpeg version {ffmpeg} Copyright"),
        ("ffprobe", ""),
        ("qjs", "QuickJS-ng version 1.2.3"),
    ):
        program = folder / f"lib{name}.so"
        program.write_text(f"#!/bin/sh\necho '{words}'\n")
        program.chmod(0o755)
    return str(folder)


@pytest.fixture
def app(tmp_path, monkeypatch):
    """The bridge as the app starts it; whatever it changes in this process is put back."""
    for name in ("HOME", "TMPDIR", "PATH", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME"):
        monkeypatch.setenv(name, os.environ.get(name, ""))
    monkeypatch.setattr(sys, "platform", "android")
    monkeypatch.setattr(tempfile, "tempdir", None)
    for name in ("folder_lock", "_fetch_cover_bytes", "write_tags", "has_tags"):
        monkeypatch.setattr(engine, name, getattr(engine, name))
    monkeypatch.setattr(engine, "setup_logging", lambda: "")
    handler = signal.getsignal(signal.SIGINT)
    native = _install(tmp_path / "native", "9.1")
    sunnify_android.start(str(tmp_path / "files"), str(tmp_path / "cache"), native)
    yield sunnify_android
    signal.signal(signal.SIGINT, handler)


class _Listener:
    def __init__(self):
        self.told = []

    def onEvent(self, name, fields):  # noqa: N802 - the app's Kotlin interface
        self.told.append((name, json.loads(fields)))

    def all(self, name):
        return [fields for told, fields in self.told if told == name]


def _download(app, folder, tracks, link=PLAYLIST, **how):
    """Run a playlist with the normal suite's stand-ins for Spotify and YouTube."""
    make, listener = fakes.TestCoverSizeAndFailedList._track, _Listener()
    songs = [make(name.lower(), name) for name in tracks]

    def scrape(scraper, _link, music_folder):
        scraper.MAX_WORKERS = 1
        fakes.TestClosestResultsList()._run(scraper, Path(music_folder), songs, **how)

    with (
        patch.object(engine.MusicScraper, "scrape", scrape),
        patch.object(engine, "write_tags"),
    ):
        app.download(link, str(folder), listener)
    return listener


def test_programs_answer_to_their_names_and_follow_an_update(app, tmp_path):
    found = json.loads(app.versions())
    assert (found["FFmpeg"], found["QuickJS"]) == ("9.1", "1.2.3")
    assert shutil.which("ffprobe") == str(tmp_path / "files/bin/ffprobe")
    updated = _install(tmp_path / "native-2", "9.2")
    app.start(str(tmp_path / "files"), str(tmp_path / "cache"), updated)
    assert json.loads(app.versions())["FFmpeg"] == "9.2"


def test_a_setting_is_kept_and_shown_as_text(app, tmp_path):
    form = json.loads(app.form())
    keys = [row["key"] for row in form["rows"]]
    assert keys == [row["key"] for row in engine.settings_form() if row["key"] != "ui_scale"]
    assert all(isinstance(value, str) for value in form["values"].values())
    for key, value in (("lyrics", "true"), ("filename_style", "song"), ("download_path", "/a")):
        assert json.loads(app.set_value(key, value))["values"][key] == value
    saved = json.loads((tmp_path / "files/config/Sunnify/config.json").read_text())
    assert (saved["lyrics"], saved["title_only"], saved["download_path"]) == (True, True, "/a")
    assert json.loads(app.set_value("download_path", ""))["values"]["download_path"] == ""
    assert engine.load_config()["download_path"] is None


def test_links_are_found_in_whatever_was_shared(app):
    shared = (
        "Hör dir das an: https://open.spotify.com/intl-de/track/4uLU6hMCjMI75M1A2tKUQC?si=a1\n"
        f"{PLAYLIST}, {TRACK}"
    )
    found = json.loads(app.find_links(shared))
    assert found["links"] == [TRACK, PLAYLIST]
    artist = json.loads(app.find_links(" https://open.spotify.com/artist/x "))
    assert artist == {"links": [], "other": "https://open.spotify.com/artist/x"}
    assert json.loads(app.find_links("  \n")) == {"links": [], "other": ""}
    assert json.loads(app.find_links("no" * 50_000))["other"] == "no" * 50  # it is shown


def test_a_short_link_is_asked_about_when_its_turn_comes(app, monkeypatch):
    short = "https://spotify.link/aB3_x"
    assert json.loads(app.find_links(f"Hör mal: {short}"))["links"] == [short]
    answer = SimpleNamespace(status_code=307, headers={"Location": f"{TRACK}?si=a1"})
    monkeypatch.setattr(spotifydown_api.requests, "get", lambda *_a, **_kw: answer)
    assert app.full_link(short) == TRACK
    answer.headers = {"Location": "https://open.spotify.com/artist/x"}
    with pytest.raises(ValueError, match="leads to no Spotify"):
        app.full_link(short)
    monkeypatch.setattr(spotifydown_api.requests, "get", None)
    assert app.full_link(PLAYLIST) == PLAYLIST


def test_every_song_is_told_with_how_it_ended(app, tmp_path):
    first = _download(app, tmp_path, ["Good", "Near", "Lost"], closest=["Near"], fail=["Lost"])
    ended = [(e["title"], e["closest"]) for e in first.all("track_done")]
    assert ended == [("Good", False), ("Near", True)]
    lost = {"title": "Lost", "artists": "Artist", "reason": "'Lost' not found on YouTube"}
    assert first.all("track_failed") == [lost]
    assert first.told[-1][0] == "run_summary"
    (tmp_path / "Mix" / engine.MANIFEST_FILENAME).unlink()
    again = _download(app, tmp_path, ["Good"])
    assert [(e["title"], e["closest"]) for e in again.all("track_skipped")] == [("Good", False)]


def test_a_cover_missed_offline_is_added_by_the_next_run(app, tmp_path):
    from mutagen.id3 import ID3

    path, meta = str(tmp_path / "t.mp3"), {"title": "T", "cover": "https://i.invalid/1"}
    fakes.TestSongsWithoutTags.MAKERS["mp3"](path)
    with patch.object(engine.requests, "get", side_effect=engine.requests.ConnectionError):
        engine.write_tags(meta, path)
    assert (str(ID3(path)["TIT2"]), engine.has_tags(path)) == ("T", False)
    answer = SimpleNamespace(status_code=200, content=b"cover")
    with patch.object(engine.requests, "get", return_value=answer):
        engine.write_tags(meta, path)
    assert (ID3(path).getall("APIC")[0].data, engine.has_tags(path)) == (b"cover", True)
    engine.write_tags({"title": "T"}, path)
    assert engine.has_tags(path) is True


def test_a_problem_is_put_in_the_words_of_a_phone(app, tmp_path, monkeypatch):
    assert app.problem(TRACK, str(tmp_path / "music")) is None
    monkeypatch.setattr(engine, "get_ffmpeg_path", lambda: None)
    found = json.loads(app.problem(TRACK, str(tmp_path)))
    assert found["code"] == "ffmpeg_missing"
    assert "Install Sunnify again" in found["message"]
    monkeypatch.setattr(engine.MusicScraper, "scrape", lambda *_: 1 / 0)
    listener = _Listener()
    app.download(TRACK, str(tmp_path), listener)
    assert listener.all("error")[0]["message"] == "division by zero"


def test_cookies_are_copied_only_when_they_can_be_used(app, tmp_path):
    kept, picked = tmp_path / "files/cookies.txt", tmp_path / "picked.txt"
    picked.write_text("a shopping list")
    assert "no YouTube cookies" in app.use_cookies(str(picked))
    assert not picked.exists() and not kept.exists()
    picked.write_text(fakes.GOOD_COOKIES)
    assert app.use_cookies(str(picked)) is None
    assert engine.load_config()["cookies_file"] == str(kept)
    assert app.problem(TRACK, str(tmp_path)) is None
    app.drop_cookies()
    assert not kept.exists() and engine.load_config()["cookies_file"] is None


def test_settings_restored_without_their_cookies_forget_them(app, tmp_path):
    app.set_value("cookies_file", str(tmp_path / "files/cookies.txt"))
    app.start(str(tmp_path / "files"), str(tmp_path / "cache"), str(tmp_path / "native"))
    assert engine.load_config()["cookies_file"] is None


def test_what_a_run_needs_is_not_in_the_cache(app, tmp_path):
    """Android empties it when space runs low, and the user can at any time."""
    handle, copy = tempfile.mkstemp(prefix="sunnify-cookies")
    os.close(handle)
    shutil.rmtree(tmp_path / "cache", ignore_errors=True)
    assert os.path.exists(copy)
    app.start(str(tmp_path / "files"), str(tmp_path / "cache"), str(tmp_path / "native"))
    assert not os.path.exists(copy)  # a killed run may leave one


def test_a_run_makes_no_lock(app, tmp_path):
    """Android 11 refuses to make it again once a killed run left one in a folder since deleted."""
    with engine.folder_lock(str(tmp_path)):
        assert not (tmp_path / engine.LOCK_FILENAME).exists()


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root reads it all")
def test_songs_of_an_earlier_install_are_noticed(app, tmp_path):
    """Android shows them as files that are there and can't be opened."""
    manifest = tmp_path / "Mix" / engine.MANIFEST_FILENAME
    manifest.parent.mkdir()
    manifest.touch()
    assert app.locked_out(str(tmp_path)) is False
    manifest.chmod(0)
    assert app.locked_out(str(tmp_path)) is True
    assert app.locked_out(str(tmp_path / "none")) is False


def test_a_card_taken_out_ends_the_run_and_not_the_app(app, tmp_path):
    """Android's signal alone would leave every waiting song to fail one by one."""
    stopped = []

    def scrape(scraper, *_):
        try:
            os.kill(os.getpid(), signal.SIGINT)
        finally:
            stopped.append(scraper.is_cancelled())

    with patch.object(engine.MusicScraper, "scrape", scrape), pytest.raises(OSError) as raised:
        app.download(TRACK, str(tmp_path), _Listener())
    assert str(raised.value) == "The SD card was taken out"
    assert stopped == [True]


def test_a_star_is_asked_for_once(app):
    assert [app.claim_star(), app.claim_star()] == [True, False]


def test_a_setting_changed_while_the_star_is_claimed_is_kept(app, monkeypatch):
    save, saving = engine.save_config, threading.Event()

    def slowly(config):
        saving.set()
        time.sleep(0.2)
        return save(config)

    monkeypatch.setattr(engine, "save_config", slowly)
    claim = threading.Thread(target=app.claim_star)
    claim.start()
    saving.wait()
    app.set_value("lyrics", "true")
    claim.join()
    saved = engine.load_config()
    assert (saved["lyrics"], saved["star_prompt_shown"]) == (True, True)


def test_a_newer_release_is_offered(app, monkeypatch):
    apk = f"https://github.com/{engine.GITHUB_REPO}/releases/download/v99.0.0/Sunnify-Android.apk"
    page = f"https://github.com/{engine.GITHUB_REPO}/releases/tag/v99.0.0"
    files = [{"name": "Sunnify-Windows.exe", "browser_download_url": apk}]
    release = {"tag_name": "v99.0.0", "html_url": page, "assets": files}
    answer = SimpleNamespace(status_code=200, json=lambda: release)
    monkeypatch.setattr(engine.requests, "get", lambda *_a, **_kw: answer)
    assert app.check_update() is None
    files.append({"name": "Sunnify-Android.apk", "browser_download_url": apk})
    assert json.loads(app.check_update()) == {"version": "99.0.0", "url": apk, "page": page}
