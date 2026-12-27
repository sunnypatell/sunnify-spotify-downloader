"""Tests for the engine, sunnify_engine.py."""

from __future__ import annotations

import contextlib
import errno
import os
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import requests


def _finish(opts, data=b"audio", ended_as="mp3"):
    """Leave an mp3 the way yt-dlp does, and return what it says about the file it ended with."""
    Path(opts["outtmpl"] % {"ext": "mp3"}).write_bytes(data)
    return {"requested_downloads": [{"filepath": opts["outtmpl"] % {"ext": ended_as}}]}


def _download_with(extract_info, destination, fmt="mp3"):
    """Run download_track_audio on one upload, with extract_info(opts) as yt-dlp."""
    from sunnify_engine import MusicScraper

    scraper = MusicScraper(audio_format=fmt)
    scraper._select_youtube_match = lambda *_a, **_k: "https://www.youtube.com/watch?v=x"

    @contextlib.contextmanager
    def youtube(opts):
        yield MagicMock(extract_info=lambda *_a, **_k: extract_info(opts))

    scraper._youtube = youtube
    with patch("sunnify_engine.get_ffmpeg_path", return_value="/usr/bin"):
        return scraper.download_track_audio("Song Artist", str(destination))


class TestGetFfmpegPath:
    """Tests for get_ffmpeg_path function."""

    def test_bundled_ffmpeg_macos(self, tmp_path):
        """Test bundled FFmpeg detection on macOS."""
        # Import the function
        from sunnify_engine import get_ffmpeg_path

        # Mock frozen attribute for PyInstaller
        with (
            patch.object(sys, "frozen", True, create=True),
            patch.object(sys, "_MEIPASS", str(tmp_path), create=True),
            patch("sys.platform", "darwin"),
        ):
            # Create mock ffmpeg in bundled path
            ffmpeg_dir = tmp_path / "ffmpeg"
            ffmpeg_dir.mkdir()
            ffmpeg_path = ffmpeg_dir / "ffmpeg"
            ffmpeg_path.touch()

            result = get_ffmpeg_path()
            assert result == str(ffmpeg_dir)

    def test_bundled_ffmpeg_windows(self, tmp_path):
        """Test bundled FFmpeg detection on Windows."""
        from sunnify_engine import get_ffmpeg_path

        with (
            patch.object(sys, "frozen", True, create=True),
            patch.object(sys, "_MEIPASS", str(tmp_path), create=True),
            patch("sys.platform", "win32"),
        ):
            ffmpeg_dir = tmp_path / "ffmpeg"
            ffmpeg_dir.mkdir()
            ffmpeg_path = ffmpeg_dir / "ffmpeg.exe"
            ffmpeg_path.touch()

            result = get_ffmpeg_path()
            assert result == str(ffmpeg_dir)

    @pytest.mark.skipif(
        sys.platform == "win32",
        reason="POSIX path probe; os.path.join uses backslash on Windows so the "
        "exists() mock keyed on '/opt/homebrew/bin/ffmpeg' never matches",
    )
    def test_homebrew_ffmpeg(self, tmp_path):
        """Test homebrew FFmpeg detection."""
        from sunnify_engine import get_ffmpeg_path

        # Mock not frozen (running from source)
        with (
            patch.object(sys, "frozen", False, create=True),
            patch("sys.platform", "darwin"),
            patch("os.path.exists") as mock_exists,
        ):
            # Return True only for homebrew path
            def exists_side_effect(path):
                return path == "/opt/homebrew/bin/ffmpeg"

            mock_exists.side_effect = exists_side_effect

            result = get_ffmpeg_path()
            assert result == "/opt/homebrew/bin"

    @pytest.mark.skipif(
        sys.platform == "win32",
        reason="POSIX path probe; os.path.join uses backslash on Windows so the "
        "exists() mock keyed on '/usr/bin/ffmpeg' never matches",
    )
    def test_system_ffmpeg_linux(self, tmp_path):
        """Test system FFmpeg detection on Linux."""
        from sunnify_engine import get_ffmpeg_path

        with (
            patch.object(sys, "frozen", False, create=True),
            patch("sys.platform", "linux"),
            patch("os.path.exists") as mock_exists,
        ):

            def exists_side_effect(path):
                return path == "/usr/bin/ffmpeg"

            mock_exists.side_effect = exists_side_effect

            result = get_ffmpeg_path()
            assert result == "/usr/bin"

    def test_ffmpeg_in_path(self):
        """Test FFmpeg detection via PATH."""
        from sunnify_engine import get_ffmpeg_path

        with (
            patch.object(sys, "frozen", False, create=True),
            patch("os.path.exists", return_value=False),
            patch("shutil.which", return_value="/custom/path/ffmpeg"),
        ):
            result = get_ffmpeg_path()
            assert result == "/custom/path"

    def test_ffmpeg_not_found(self):
        """Test when FFmpeg is not found anywhere."""
        from sunnify_engine import get_ffmpeg_path

        with (
            patch.object(sys, "frozen", False, create=True),
            patch("os.path.exists", return_value=False),
            patch("shutil.which", return_value=None),
        ):
            result = get_ffmpeg_path()
            assert result is None


class TestWingetStrandedFfmpeg:
    """winget can upgrade a portable ffmpeg and leave it with no PATH entry
    and no link (microsoft/winget-cli#6461): installed, and invisible."""

    @staticmethod
    def _install(root, package, *inner):
        folder = root.joinpath("Microsoft", "WinGet", "Packages", package, *inner)
        folder.mkdir(parents=True)
        (folder / "ffmpeg.exe").write_bytes(b"")
        return folder

    def test_finds_ffmpeg_inside_a_winget_package(self, tmp_path, monkeypatch):
        from sunnify_engine import _winget_ffmpeg_dir

        folder = self._install(
            tmp_path,
            "Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe",
            "ffmpeg-8.1-full_build",
            "bin",
        )
        self._install(tmp_path, "Some.OtherTool_Microsoft.Winget.Source_8wekyb3d8bbwe")
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
        monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "nowhere"))
        assert _winget_ffmpeg_dir() == str(folder)

    def test_a_package_that_is_not_ffmpeg_is_never_searched(self, tmp_path, monkeypatch):
        """Only folders named for ffmpeg are walked, so a large unrelated
        package can't slow every download down."""
        from sunnify_engine import _winget_ffmpeg_dir

        self._install(tmp_path, "Some.OtherTool_Microsoft.Winget.Source_8wekyb3d8bbwe")
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
        monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "nowhere"))
        assert _winget_ffmpeg_dir() is None

    def test_no_winget_at_all_is_not_an_error(self, tmp_path, monkeypatch):
        from sunnify_engine import _winget_ffmpeg_dir

        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "missing"))
        monkeypatch.delenv("PROGRAMFILES", raising=False)
        assert _winget_ffmpeg_dir() is None

    def test_windows_discovery_falls_back_to_it(self, tmp_path, monkeypatch):
        """The whole chain on a simulated Windows: nothing bundled, nothing on
        PATH or in the usual folders, and the registry has no entry either."""
        import sunnify_engine as engine

        folder = self._install(
            tmp_path, "yt-dlp.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe", "bin"
        )
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
        monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "nowhere"))
        real_exists = os.path.exists
        with (
            patch.object(sys, "frozen", False, create=True),
            patch("sys.platform", "win32"),
            patch("shutil.which", return_value=None),
            patch(
                "os.path.exists",
                side_effect=lambda p: str(p).startswith(str(tmp_path)) and real_exists(p),
            ),
        ):
            assert engine.get_ffmpeg_path() == str(folder)


class TestMusicScraper:
    """Tests for MusicScraper class."""

    def test_sanitize_text(self):
        """Test text sanitization for filenames."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        assert scraper.sanitize_text("Hello World") == "Hello World"
        # ordinary punctuation is legal in filenames and kept verbatim
        assert scraper.sanitize_text("Test@Song#123") == "Test@Song#123"
        # accented/non-Latin titles must survive (special-char download bug)
        assert scraper.sanitize_text("MONTAGEM BAILÃO") == "MONTAGEM BAILÃO"
        # Windows-reserved characters are still stripped
        assert scraper.sanitize_text("A: B / C") == "A B C"

    def test_format_playlist_name(self):
        """Test playlist name formatting."""
        from spotifydown_api import PlaylistInfo
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()

        # With owner
        meta = PlaylistInfo(
            name="My Playlist",
            owner="Test User",
            description=None,
            cover_url=None,
        )
        result = scraper.format_playlist_name(meta)
        assert result == "My Playlist - Test User"

        # Without owner
        meta_no_owner = PlaylistInfo(
            name="Solo Playlist",
            owner=None,
            description=None,
            cover_url=None,
        )
        result = scraper.format_playlist_name(meta_no_owner)
        assert result == "Solo Playlist - Spotify"

    def test_prepare_playlist_folder(self, tmp_path):
        """Test playlist folder creation."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        base = str(tmp_path)

        result = scraper.prepare_playlist_folder(base, "Test Playlist")
        assert os.path.exists(result)
        assert "Test Playlist" in result

    def test_prepare_playlist_folder_sanitizes_name(self, tmp_path):
        """Test that folder names are sanitized."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        base = str(tmp_path)

        result = scraper.prepare_playlist_folder(base, "Test/Playlist:Name")
        assert os.path.exists(result)

    def test_prepare_playlist_folder_escapes_reserved_device_name(self, tmp_path):
        """A playlist named like a Windows reserved device name must not produce
        an uncreatable folder on Windows (CON -> _CON)."""
        from spotifydown_api import _RESERVED_DEVICE_NAMES
        from sunnify_engine import MusicScraper

        result = MusicScraper().prepare_playlist_folder(str(tmp_path), "CON")
        assert os.path.basename(result).split(".")[0].upper() not in _RESERVED_DEVICE_NAMES
        assert os.path.isdir(result)

    def test_prepare_playlist_folder_keeps_unicode_and_punctuation(self, tmp_path):
        """Accented/non-Latin letters survive and punctuation is preserved now
        that folders use sanitize_filename (matches the track-file behavior)."""
        from sunnify_engine import MusicScraper

        result = MusicScraper().prepare_playlist_folder(str(tmp_path), "Café Mix - RØRY")
        assert os.path.basename(result) == "Café Mix - RØRY"
        assert os.path.isdir(result)

    def test_prepare_playlist_folder_shortens_only_a_name_the_disk_refuses(
        self, tmp_path, monkeypatch
    ):
        """Linux and Android count bytes, so 86 Japanese characters are too many there.
        Elsewhere the same name fits, and an existing folder must keep it."""
        from sunnify_engine import MusicScraper

        name = "\u66f2" * 100
        monkeypatch.setattr(os, "makedirs", lambda *_a, **_k: None)
        assert os.path.basename(MusicScraper().prepare_playlist_folder(str(tmp_path), name)) == name

        real = os.mkdir

        def counts_bytes(path, exist_ok=False):
            if len(os.path.basename(path).encode()) > 255:
                raise OSError(errno.ENAMETOOLONG, "File name too long", path)
            if not os.path.isdir(path):
                real(path)

        monkeypatch.setattr(os, "makedirs", counts_bytes)
        first = MusicScraper().prepare_playlist_folder(str(tmp_path), name)
        assert os.path.isdir(first)
        assert os.path.basename(first) == "\u66f2" * 83
        assert MusicScraper().prepare_playlist_folder(str(tmp_path), name) == first

    def test_prepare_playlist_folder_still_raises_anything_else(self, tmp_path, monkeypatch):
        from sunnify_engine import MusicScraper

        def full(path, exist_ok=False):
            raise OSError(errno.ENOSPC, "No space left on device", path)

        monkeypatch.setattr(os, "makedirs", full)
        with pytest.raises(OSError, match="No space left"):
            MusicScraper().prepare_playlist_folder(str(tmp_path), "Mix")

    def test_prepare_playlist_folder_reuses_legacy_folder(self, tmp_path):
        """Backward-compat: reuse a folder from the older ascii-only naming so
        the per-folder resume manifest isn't orphaned by the sanitizer switch."""
        from sunnify_engine import MusicScraper

        base = str(tmp_path)
        legacy = os.path.join(base, "My Mix  Owner")  # old build dropped the hyphen
        os.makedirs(legacy)
        open(os.path.join(legacy, ".sunnify-manifest.jsonl"), "w").close()

        result = MusicScraper().prepare_playlist_folder(base, "My Mix - Owner")
        assert result == legacy  # reused, didn't orphan the previous download

    def test_prepare_playlist_folder_escapes_superscript_device_name(self, tmp_path):
        """Windows reserves the superscript COM/LPT variants too (COM(1-3));
        a playlist named that must not produce an uncreatable folder."""
        from spotifydown_api import _RESERVED_DEVICE_NAMES
        from sunnify_engine import MusicScraper

        result = MusicScraper().prepare_playlist_folder(str(tmp_path), "COM¹")
        assert os.path.basename(result).split(".")[0].upper() not in _RESERVED_DEVICE_NAMES
        assert os.path.isdir(result)
        # Special chars should be removed
        assert "/" not in os.path.basename(result)
        assert ":" not in os.path.basename(result)

    def test_increment_counter(self):
        """Test counter incrementing."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        assert scraper.counter == 0

        # Mock the signal emit
        scraper.count_updated = MagicMock()

        scraper.increment_counter()
        assert scraper.counter == 1
        scraper.count_updated.emit.assert_called_once_with(1)


class TestResumeManifest:
    """Tests for the resume manifest that skips already-downloaded tracks (#40)."""

    @staticmethod
    def _scraper():
        from sunnify_engine import MusicScraper

        return MusicScraper()

    def test_load_manifest_absent_returns_empty(self, tmp_path):
        """No manifest file means nothing to skip."""
        assert self._scraper()._load_manifest(str(tmp_path)) == set()

    def test_lines_that_are_not_records_are_skipped(self, tmp_path):
        """Valid JSON that isn't an object (a number, a list, a string) used to
        raise out of the loader and take the whole run with it."""
        (tmp_path / "a.mp3").write_bytes(b"x")
        (tmp_path / ".sunnify-manifest.jsonl").write_text(
            '42\n[]\n"text"\nnull\nnot json\n{"id": "id_a", "file": "a.mp3"}\n', encoding="utf-8"
        )
        assert self._scraper()._load_manifest(str(tmp_path)) == {"id_a"}

    def test_record_then_load_roundtrip(self, tmp_path):
        """Recorded tracks (whose files exist) come back as skip IDs."""
        folder = str(tmp_path)
        writer = self._scraper()
        writer._load_manifest(folder)  # arms _manifest_path
        (tmp_path / "a.mp3").write_bytes(b"x")
        (tmp_path / "b.mp3").write_bytes(b"x")
        writer._record_in_manifest("id_a", str(tmp_path / "a.mp3"))
        writer._record_in_manifest("id_b", str(tmp_path / "b.mp3"))

        assert self._scraper()._load_manifest(folder) == {"id_a", "id_b"}

    def test_load_prunes_missing_files(self, tmp_path):
        """A manifest entry whose file was deleted is not treated as done."""
        folder = str(tmp_path)
        writer = self._scraper()
        writer._load_manifest(folder)
        (tmp_path / "present.mp3").write_bytes(b"x")
        writer._record_in_manifest("present", str(tmp_path / "present.mp3"))
        writer._record_in_manifest("ghost", str(tmp_path / "ghost.mp3"))  # never created

        assert self._scraper()._load_manifest(folder) == {"present"}

    def test_record_without_manifest_path_is_noop(self, tmp_path):
        """Recording before a manifest is armed must not raise or write."""
        scraper = self._scraper()
        scraper._manifest_path = None
        scraper._record_in_manifest("id", str(tmp_path / "x.mp3"))
        assert self._scraper()._load_manifest(str(tmp_path)) == set()


class TestSongsWithoutTags:
    """A run that was killed can leave a saved song without its tags."""

    MAKERS = {
        # an empty ID3 header and enough frames for mutagen to recognise it by itself
        "mp3": lambda path: Path(path).write_bytes(
            b"ID3\x03" + b"\x00" * 6 + (b"\xff\xfb\x90\x00" + b"\x00" * 413) * 4
        ),
        "flac": lambda path: TestFlacMetadata._minimal_flac(path),
        "opus": lambda path: TestOpusAndWavMetadata._minimal_opus(path),
        "wav": lambda path: TestOpusAndWavMetadata._minimal_wav(path),
    }

    def _run(self, tmp_path, **options):
        """A folder with one bare song per format and a tagged one, run again."""
        import json

        from sunnify_engine import _METADATA_WRITERS, MusicScraper

        folder = tmp_path / "T"
        folder.mkdir()
        rows = []
        for ext, make in self.MAKERS.items():
            make(str(folder / f"{ext} - Artist.{ext}"))
            rows.append({"id": ext, "file": f"{ext} - Artist.{ext}"})
        rows[1]["closest"] = {"title": "flac", "artists": "Artist", "upload": "u", "url": "u"}
        self.MAKERS["mp3"](str(folder / "tagged - Artist.mp3"))
        _METADATA_WRITERS[".mp3"](str(folder / "tagged - Artist.mp3"), {"title": "Mine"}, None)
        rows.append({"id": "tagged", "file": "tagged - Artist.mp3"})
        manifest = folder / ".sunnify-manifest.jsonl"
        manifest.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

        scraper = MusicScraper(**options)
        for sig in ("song_meta", "add_song_meta", "dlprogress_signal", "PlaylistCompleted"):
            setattr(scraper, sig, MagicMock())
        scraper.download_track_audio = MagicMock(side_effect=AssertionError("a download"))
        make_track = TestParallelDownloads()._make_track
        api = MagicMock()
        api.get_playlist_metadata.return_value = SimpleNamespace(
            name="T", owner="O", cover_url=None, cover_sizes={}, track_count=5
        )
        api.iter_playlist_tracks.side_effect = lambda *_a, skip_ids=None, **_k: iter(
            [make_track(row["id"], row["id"]) for row in rows if row["id"] not in skip_ids]
        )
        scraper.ensure_spotifydown_api = MagicMock(return_value=api)
        scraper.format_playlist_name = lambda _m: "T"
        before = manifest.read_text(encoding="utf-8")
        scraper.scrape_playlist("https://open.spotify.com/playlist/abc", str(tmp_path))
        assert manifest.read_text(encoding="utf-8") == before
        assert scraper._failed_tracks == []
        sent = [call.args[0] for call in scraper.add_song_meta.emit.call_args_list]
        return sorted((meta["title"], os.path.basename(meta["file"])) for meta in sent)

    @pytest.mark.parametrize(
        "options",
        [{}, {"title_only": True}, {"include_track_number": True}, {"audio_format": "m4a"}],
    )
    def test_the_next_run_sends_them_for_tags_and_downloads_nothing(self, tmp_path, options):
        """Found by its record, so other names or another format make no second file."""
        assert self._run(tmp_path, **options) == [
            (ext, f"{ext} - Artist.{ext}") for ext in sorted(self.MAKERS)
        ]

    def test_they_stay_as_they_are_when_tags_are_off(self, tmp_path):
        assert self._run(tmp_path, write_tags=False) == []

    @pytest.mark.parametrize("ext", sorted(MAKERS))
    def test_a_title_is_what_counts(self, tmp_path, ext):
        from sunnify_engine import _METADATA_WRITERS, has_tags

        path = str(tmp_path / f"t.{ext}")
        self.MAKERS[ext](path)
        assert has_tags(path) is False
        _METADATA_WRITERS[f".{ext}"](path, {"title": "T"}, None)
        assert has_tags(path) is True

    def test_m4a_keeps_its_title_in_the_itunes_atom(self):
        from sunnify_engine import has_tags

        for tags, tagged in (({"\xa9nam": ["T"]}, True), ({"\xa9too": ["Lavf"]}, False)):
            with patch("mutagen.File", return_value=SimpleNamespace(tags=tags)):
                assert has_tags("t.m4a") is tagged

    def test_a_file_that_cannot_be_read_is_left_alone(self, tmp_path):
        from sunnify_engine import has_tags

        (tmp_path / "t.mp3").write_bytes(b"x")
        assert has_tags(str(tmp_path / "t.mp3")) is True
        assert has_tags(str(tmp_path / "gone.mp3")) is True

    @pytest.mark.parametrize("ext", sorted(MAKERS))
    def test_a_writer_that_is_killed_leaves_the_song_as_it_was(self, tmp_path, monkeypatch, ext):
        """It moves the audio to make room, so a song it stopped in would skip for good."""
        import sunnify_engine as engine

        path, seen = tmp_path / f"t.{ext}", []
        self.MAKERS[ext](str(path))
        before, real = path.read_bytes(), engine._METADATA_WRITERS[f".{ext}"]

        def watched(filename, *rest):
            real(filename, *rest)
            seen.append(path.read_bytes() == before)

        monkeypatch.setitem(engine._METADATA_WRITERS, f".{ext}", watched)
        assert engine.write_tags({"title": "T"}, str(path)) == "Tags added successfully"
        assert (seen, engine.has_tags(str(path))) == ([True], True)
        assert os.listdir(tmp_path) == [path.name]

    def test_a_song_is_on_the_disk_before_it_has_its_name(self, tmp_path, monkeypatch):
        """A power cut keeps the name and not the audio, and the next run would skip the song."""
        import sunnify_engine as engine

        did, final, move = [], tmp_path / "t.mp3", os.replace
        monkeypatch.setattr(os, "fsync", lambda fd: did.append(("flushed", os.fstat(fd).st_ino)))
        monkeypatch.setattr(
            os, "replace", lambda a, b: did.append(("named", os.stat(a).st_ino)) or move(a, b)
        )
        made = tmp_path / "audio.mp3"
        self.MAKERS["mp3"](str(made))
        engine._move_into_place(str(made), str(final))
        engine.write_tags({"title": "T"}, str(final))
        steps, songs = zip(*did, strict=True)
        assert steps == ("flushed", "named") * 2
        assert (songs[0], songs[2]) == (songs[1], songs[3])

    def test_a_song_that_cannot_be_swapped_is_tagged_in_place(self, tmp_path, monkeypatch):
        import sunnify_engine as engine

        path = tmp_path / "t.mp3"
        self.MAKERS["mp3"](str(path))
        monkeypatch.setattr(os, "replace", MagicMock(side_effect=PermissionError("in use")))
        assert engine.write_tags({"title": "T"}, str(path)) == "Tags added successfully"
        assert engine.has_tags(str(path)) is True
        assert os.listdir(tmp_path) == [path.name]

    def test_two_writers_never_share_a_file(self, tmp_path):
        """A song that is twice in a playlist is tagged twice, and overlapping writes ruin it."""
        import sunnify_engine as engine

        path = tmp_path / "t.mp3"
        path.touch()
        busy, overlaps = threading.Lock(), []

        def writer(*_a):
            overlaps.append(not busy.acquire(blocking=False))
            threading.Event().wait(0.05)
            if not overlaps[-1]:
                busy.release()

        with patch.dict(engine._METADATA_WRITERS, {".mp3": writer}):
            threads = [
                threading.Thread(target=engine.write_tags, args=({}, str(path))) for _ in range(4)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        assert overlaps == [False] * 4


class TestSongsOlderVersionsCutOff:
    """Up to 2.10.1 a song was converted next to its source, and a run that was stopped
    in the middle left both: a song that plays for a while and a .webm."""

    SOURCE = b"\x1aE\xdf\xa3\x42\x82\x84webm A_OPUS OpusHead"
    VIDEO = b"\x1aE\xdf\xa3\x42\x82\x84webm V_VP9 A_OPUS OpusHead"
    NAME = "Song - Artist"

    def _folder(self, tmp_path, source, recorded=True):
        folder = tmp_path / "Mix"
        folder.mkdir()
        (folder / f"{self.NAME}.mp3").write_bytes(b"half")
        (folder / f"{self.NAME}.webm").write_bytes(source)
        if recorded:
            (folder / ".sunnify-manifest.jsonl").write_text(
                f'{{"id": "a", "file": "{self.NAME}.mp3"}}\n', encoding="utf-8"
            )
        return folder

    @pytest.mark.parametrize("recorded", [True, False])
    @pytest.mark.parametrize(
        "source, refused, kept",
        [(SOURCE, False, b"whole"), (SOURCE, True, b"half"), (VIDEO, False, b"half")],
    )
    def test_the_next_run_fetches_it_again(self, tmp_path, recorded, source, refused, kept):
        """The old file goes only once the whole song is there, and a video is the user's."""
        import sunnify_engine as engine

        folder = self._folder(tmp_path, source, recorded)
        helper = TestCoverSizeAndFailedList()
        scraper = helper._scraper()
        outcome = engine.Download("spotify:playlist:x", str(tmp_path), {}, MagicMock())
        scraper.song_meta.emit.side_effect = outcome._on_track_started
        song = folder / f"{self.NAME}.mp3"

        def download(_query, dest, **_k):
            if refused:
                raise RuntimeError("no answer from YouTube")
            return _download_with(lambda opts: _finish(opts, b"whole"), dest)

        track = helper._track("a", "Song", "https://i.invalid/640")
        helper._run(scraper, tmp_path, [track], download=download)
        assert song.read_bytes() == kept
        assert (folder / f"{self.NAME}.webm").exists() is (kept == b"half")
        assert len(scraper._failed_tracks) == refused
        assert bool(outcome._already_here) is (source == self.VIDEO and not recorded)

    def test_a_single_song_too(self, tmp_path):
        folder = self._folder(tmp_path, self.SOURCE)
        helper = TestCoverSizeAndFailedList()
        scraper = helper._scraper()
        scraper.ensure_spotifydown_api = MagicMock()
        scraper.ensure_spotifydown_api.return_value.get_track.return_value = helper._track(
            "a", "Song"
        )
        scraper.download_track_audio = lambda _q, dest, **_k: (
            Path(dest).write_bytes(b"whole") and dest
        )
        scraper.scrape_track("https://open.spotify.com/track/a", str(folder))
        assert (folder / f"{self.NAME}.mp3").read_bytes() == b"whole"

    def test_only_the_songs_own_leftovers_go(self, tmp_path):
        names = ("Song [1].webm", "Song [1].webm.part", "Song [1].webm.ytdl", "Song 1.webm.part")
        for name in names:
            (tmp_path / name).write_bytes(self.SOURCE)
        _download_with(lambda opts: _finish(opts, b"whole"), tmp_path / "Song [1].mp3")
        assert sorted(f.name for f in tmp_path.iterdir()) == ["Song 1.webm.part", "Song [1].mp3"]


class TestLongPathsOnWindows:
    """Windows refuses a path of 260 characters, and classical titles get there."""

    TITLE = "Christen, ätzet diesen Tag, BWV 63: No. 1, Chor. " * 5

    def _path(self, folder, filename, platform="win32"):
        from sunnify_engine import _song_path

        with patch("sys.platform", platform):
            return _song_path(str(folder), filename)

    def test_the_name_gives_way_and_the_id_stays(self, tmp_path):
        first = self._path(tmp_path, f"{self.TITLE}.mp3")
        other = self._path(tmp_path, f"{self.TITLE[:200]} [4cOdK2wGLETKBW3PvgPWqT].flac")
        for path in (first, other):
            assert len(path) <= 259 and os.path.dirname(path) == str(tmp_path)
        assert first.endswith(".mp3") and not first.endswith((" .mp3", "..mp3"))
        assert other.endswith(" [4cOdK2wGLETKBW3PvgPWqT].flac")

    def test_characters_windows_counts_twice(self, tmp_path):
        folder = tmp_path / ("d" * (200 - len(str(tmp_path))))
        path = self._path(folder, "\U0001f3b5" * 40 + ".mp3")
        assert len(path) < 250 and len(path.encode("utf-16-le")) // 2 <= 259

    def test_what_fits_keeps_its_name(self, tmp_path):
        assert self._path(tmp_path, "Song. - A.mp3") == str(tmp_path / "Song. - A.mp3")
        room = 259 - len(str(tmp_path)) - 1
        name = "x" * (room - 4) + ".mp3"
        assert self._path(tmp_path, name) == str(tmp_path / name)

    def test_a_long_name_is_fine_elsewhere_or_when_it_is_there_already(self, tmp_path):
        name = f"{'x' * 240}.mp3"
        assert self._path(tmp_path, name, "linux") == str(tmp_path / name)
        with patch("os.path.exists", return_value=True):
            assert self._path(tmp_path, name) == str(tmp_path / name)


class TestDownloadTrackAudioOpts:
    """Tests for yt-dlp performance options in download_track_audio."""

    def test_ydl_opts_include_retries(self):
        """Verify yt-dlp retries option is set."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        with (
            patch("sunnify_engine.get_ffmpeg_path", return_value="/usr/bin"),
            patch("sunnify_engine.YoutubeDL") as mock_ydl,
        ):
            mock_ydl.return_value.__enter__ = MagicMock(return_value=mock_ydl)
            mock_ydl.return_value.__exit__ = MagicMock(return_value=False)
            mock_ydl.extract_info = MagicMock(return_value={"entries": []})
            with contextlib.suppress(Exception):
                scraper.download_track_audio("test query", "/tmp/test.mp3")
            call_args = mock_ydl.call_args
            opts = call_args[0][0] if call_args[0] else call_args[1]
            assert opts["retries"] == 5

    @pytest.mark.parametrize(
        "name", ["100% Pure Love", "Hot %(uploader)s Take", "50%% Off", "%s", "A %(title)s B"]
    )
    def test_a_percent_sign_in_the_name_or_the_folder_is_text(self, name, tmp_path):
        """yt-dlp gets a template, where a bare percent sign is a field."""
        from yt_dlp import YoutubeDL

        info = {"ext": "mp3", "uploader": "Someone", "title": "Other", "id": "x"}

        def extract_info(opts):
            with YoutubeDL({"quiet": True}) as real:
                made = real.evaluate_outtmpl(opts["outtmpl"], info)
            Path(made).write_bytes(b"audio")
            return {"requested_downloads": [{"filepath": made}]}

        folder = tmp_path / name
        folder.mkdir()
        destination = folder / f"{name} - Artist.mp3"
        assert _download_with(extract_info, destination) == str(destination)
        assert [p.name for p in folder.iterdir()] == [destination.name]

    def test_a_song_cut_off_in_the_conversion_is_not_saved(self, tmp_path):
        """ffmpeg leaves a short song that plays when Ctrl+C or a full disk ends it early."""

        def extract_info(opts):
            opts["logger"].error("ERROR: audio conversion failed: Exiting normally, signal 2.")
            return _finish(opts, b"half a song", ended_as="webm")

        with pytest.raises(RuntimeError, match="audio conversion failed"):
            _download_with(extract_info, tmp_path / "Song - Artist.mp3")
        assert list(tmp_path.iterdir()) == []

    def test_a_notice_on_yt_dlps_error_channel_costs_no_song(self, tmp_path):
        """It logs deprecations there, and errors it went on to recover from."""

        def extract_info(opts):
            opts["logger"].error("Deprecated Feature: Support for Python version 3.11")
            return _finish(opts)

        destination = tmp_path / "Song - Artist.mp3"
        assert _download_with(extract_info, destination) == str(destination)
        assert destination.read_bytes() == b"audio"

    def test_the_second_try_replaces_a_song_that_was_cut_off(self, tmp_path):
        tries = []

        def extract_info(opts):
            tries.append(opts["outtmpl"])
            if len(tries) == 1:
                return _finish(opts, b"half", ended_as="webm")
            return _finish(opts, b"whole song")

        destination = tmp_path / "Song - Artist.mp3"
        _download_with(extract_info, destination)
        assert destination.read_bytes() == b"whole song"
        assert len(set(tries)) == 2  # nothing of the first try is there to continue from

    def test_another_format_of_the_same_song_is_left_alone(self, tmp_path):
        """yt-dlp names its own download after the song too, and that file was taken for it."""
        mine = tmp_path / "Song - Artist.m4a"
        mine.write_bytes(b"mine")
        _download_with(_finish, tmp_path / "Song - Artist.mp3")
        assert mine.read_bytes() == b"mine"

    def test_a_virus_scanner_holding_the_new_file_is_waited_out(self, tmp_path):
        """Windows refuses to move a file another program has open."""
        import sunnify_engine as engine

        made, final = tmp_path / "audio.mp3", tmp_path / "Song.mp3"
        made.write_bytes(b"audio")
        replace, refusals = os.replace, [PermissionError(13, "in use")] * 2

        def held(*args):
            if refusals:
                raise refusals.pop()
            replace(*args)

        with patch.object(engine.os, "replace", held), patch.object(engine.time, "sleep"):
            engine._move_into_place(str(made), str(final))
        assert final.read_bytes() == b"audio"

    def test_only_what_a_killed_run_left_is_cleared(self, tmp_path):
        import sunnify_engine as engine

        old, new = (tmp_path / f"{engine.WORK_FOLDER_PREFIX}{name}" for name in ("old", "new"))
        for folder in (old, new):
            folder.mkdir()
            (folder / "audio.webm.part").write_bytes(b"x")
        (tmp_path / "Song.mp3").write_bytes(b"x")
        os.utime(old, (0, 0))
        engine._clear_work_folders(str(tmp_path), older_than_s=3600)
        assert sorted(p.name for p in tmp_path.iterdir()) == [new.name, "Song.mp3"]
        engine._clear_work_folders(str(tmp_path))
        assert [p.name for p in tmp_path.iterdir()] == ["Song.mp3"]

    def test_a_single_song_leaves_the_work_of_other_runs_alone(self, tmp_path):
        """Several can save into one folder at the same time; a playlist's is locked."""
        import sunnify_engine as engine

        killed, live = (tmp_path / f"{engine.WORK_FOLDER_PREFIX}{name}" for name in ("a", "b"))
        killed.mkdir()
        live.mkdir()
        os.utime(killed, (0, 0))
        scraper = engine.MusicScraper()
        api = MagicMock()
        api.get_track.return_value = MagicMock(title="Song", artists="Artist", duration_ms=0)
        scraper.ensure_spotifydown_api = lambda: api
        scraper.download_track_audio = MagicMock(side_effect=RuntimeError("no upload"))
        scraper.scrape_track("https://open.spotify.com/track/" + "a" * 22, str(tmp_path))
        assert [p.name for p in tmp_path.iterdir()] == [live.name]

    @pytest.mark.parametrize(
        "fmt, quality, asked",
        [("opus", "320", "256"), ("opus", "128", "128"), ("mp3", "320", "320")],
    )
    def test_opus_is_asked_for_a_rate_it_has_in_mono_too(self, tmp_path, fmt, quality, asked):
        from sunnify_engine import MusicScraper

        scraper = MusicScraper(audio_format=fmt, audio_quality=quality)
        with (
            patch("sunnify_engine.get_ffmpeg_path", return_value="/fake/ffmpeg"),
            patch.object(scraper, "_select_youtube_match", return_value="https://youtu.be/x"),
            patch("sunnify_engine.YoutubeDL") as ydl,
            contextlib.suppress(RuntimeError),  # nothing is saved here
        ):
            scraper.download_track_audio("Song Artist", str(tmp_path / f"song.{fmt}"))
        [converter] = ydl.call_args[0][0]["postprocessors"]
        assert (converter["preferredcodec"], converter["preferredquality"]) == (fmt, asked)

    def test_ydl_opts_include_socket_timeout(self):
        """Verify yt-dlp socket_timeout is set."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        with (
            patch("sunnify_engine.get_ffmpeg_path", return_value="/usr/bin"),
            patch("sunnify_engine.YoutubeDL") as mock_ydl,
        ):
            mock_ydl.return_value.__enter__ = MagicMock(return_value=mock_ydl)
            mock_ydl.return_value.__exit__ = MagicMock(return_value=False)
            with contextlib.suppress(Exception):
                scraper.download_track_audio("test query", "/tmp/test.mp3")
            opts = mock_ydl.call_args[0][0]
            assert opts["socket_timeout"] == 15

    def test_ydl_opts_include_concurrent_fragments(self):
        """Verify yt-dlp concurrent_fragment_downloads is set."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        with (
            patch("sunnify_engine.get_ffmpeg_path", return_value="/usr/bin"),
            patch("sunnify_engine.YoutubeDL") as mock_ydl,
        ):
            mock_ydl.return_value.__enter__ = MagicMock(return_value=mock_ydl)
            mock_ydl.return_value.__exit__ = MagicMock(return_value=False)
            with contextlib.suppress(Exception):
                scraper.download_track_audio("test query", "/tmp/test.mp3")
            opts = mock_ydl.call_args[0][0]
            assert opts["concurrent_fragment_downloads"] == 4


class TestYoutubeMatchSelection:
    """Tests for duration-aware YouTube match selection.

    The top search hit is often the music video (extra intro/outro) which plays
    as a different recording than the Spotify track. Selection must steer to the
    candidate whose duration matches the Spotify track.
    """

    @staticmethod
    def _scraper():
        from sunnify_engine import MusicScraper

        return MusicScraper()

    def _patched(self, entries):
        candidates = {"entries": entries}
        ctx = patch("sunnify_engine.YoutubeDL")
        mock_ydl = ctx.start()
        mock_ydl.return_value.__enter__ = MagicMock(return_value=mock_ydl)
        mock_ydl.return_value.__exit__ = MagicMock(return_value=False)
        mock_ydl.extract_info = MagicMock(return_value=candidates)
        return ctx

    def test_picks_duration_closest_not_top_hit(self):
        """With a known duration, the closest-length candidate wins over #1."""
        entries = [
            {"id": "musicvideo", "duration": 183, "title": "WAGWAN [MUSIC VIDEO]"},
            {"id": "audio", "duration": 127, "title": "Wagwan (Official Audio)"},
        ]
        ctx = self._patched(entries)
        try:
            url = self._scraper()._select_youtube_match("ytsearch5:wagwan", 127)
        finally:
            ctx.stop()
        assert url == "https://www.youtube.com/watch?v=audio"

    def test_loose_match_off_rejects_cross_script(self):
        """Default (strict): a Latin Spotify title can't match a Greek-script
        YouTube title, so it returns None - the #52 wrong-audio safeguard holds."""
        entries = [
            {"id": "greek", "duration": 200, "title": "Στους 31 Δρόμους"},
            {"id": "other", "duration": 400, "title": "Κάτι Άλλο"},
        ]
        ctx = self._patched(entries)
        try:
            url = self._scraper()._select_youtube_match(
                "ytsearch5:Stous 31 Dromous",
                200,
                expected_title="Stous 31 Dromous",
                expected_artists="Some Artist",
            )
        finally:
            ctx.stop()
        assert url is None

    def test_loose_match_on_recovers_cross_script(self):
        """Opt-in loose mode: recovers the duration-closest result when strict
        title/artist matching finds nothing (the cross-script i18n case)."""
        entries = [
            {"id": "greek", "duration": 200, "title": "Στους 31 Δρόμους"},
            {"id": "other", "duration": 400, "title": "Κάτι Άλλο"},
        ]
        scraper = self._scraper()
        scraper.loose_match = True
        ctx = self._patched(entries)
        try:
            url = scraper._select_youtube_match(
                "ytsearch5:Stous 31 Dromous",
                200,
                expected_title="Stous 31 Dromous",
                expected_artists="Some Artist",
            )
        finally:
            ctx.stop()
        assert url == "https://www.youtube.com/watch?v=greek"  # duration-closest match

    # what the search for #146's track returned: Spotify spells it "Tainu Leke", the
    # album-length uploads spell it "Tenu Leke", and the one upload with Spotify's
    # spelling and the artists is a film edit 43 seconds shorter
    TAINU_LEKE = [
        {
            "id": "official",
            "duration": 260,
            "title": "Tenu Leke (Full Song) | Salaam-E-Ishq | Salman Khan, Priyanka Chopra",
            "channel": "T-Series",
        },
        {
            "id": "lyrics",
            "duration": 252,
            "title": "Tainu Leke : Salaam-e-ishq full song with lyrics",
            "channel": "Redlory Music",
        },
        {
            "id": "album_cut",
            "duration": 277,
            "title": "Tenu Leke - Salaam-e-Ishq (2007) - Sonu Nigam & Mahalakshmi - 320Kbps",
            "channel": "Leo Studio 27",
        },
        {
            "id": "film_edit",
            "duration": 231,
            "title": "Tainu Leke - Video Song | Salaam-E-Ishq | Sonu Nigam, Mahalakshmi Iyer",
            "channel": "T-Series Bollywood Classics",
        },
    ]

    def _tainu_leke(self, scraper):
        ctx = self._patched(self.TAINU_LEKE)
        try:
            return scraper._select_youtube_match(
                "ytsearch5:Tainu Leke Sonu Nigam, Mahalakshmi Iyer audio",
                273.577,
                expected_title='Tainu Leke (From "Salaam-E-Ishq")',
                expected_artists="Sonu Nigam, Mahalakshmi Iyer",
            )
        finally:
            ctx.stop()

    def test_a_match_of_another_length_is_still_skipped_by_default(self):
        scraper = self._scraper()
        assert self._tainu_leke(scraper) is None
        assert scraper._pick.closest is None

    def test_loose_match_covers_a_match_of_another_length(self):
        """With the option on, the length rejection gave up too, so the setting
        that promises the closest result returned nothing (#146)."""
        scraper = self._scraper()
        scraper.loose_match = True
        assert self._tainu_leke(scraper) == "https://www.youtube.com/watch?v=album_cut"
        assert scraper._pick.closest == {
            "url": "https://www.youtube.com/watch?v=album_cut",
            "upload": "Tenu Leke - Salaam-e-Ishq (2007) - Sonu Nigam & Mahalakshmi - 320Kbps",
            "duration": 277,
        }

    def test_a_confident_match_clears_an_earlier_closest_pick(self):
        """The pick is per thread and a worker moves from track to track."""
        scraper = self._scraper()
        scraper.loose_match = True
        self._tainu_leke(scraper)
        assert scraper._pick.closest is not None
        ctx = self._patched([{"id": "audio", "duration": 127, "title": "Artist - Wagwan"}])
        try:
            url = scraper._select_youtube_match(
                "ytsearch5:wagwan", 127, expected_title="Wagwan", expected_artists="Artist"
            )
        finally:
            ctx.stop()
        assert url == "https://www.youtube.com/watch?v=audio"
        assert scraper._pick.closest is None

    def test_keeps_top_hit_when_its_duration_is_already_close(self):
        """No regression: a top hit within tolerance is kept even if another
        candidate is a hair closer (avoids preferring a same-length wrong edit)."""
        entries = [
            {"id": "official", "duration": 204, "title": "Song (Official Audio)"},
            {"id": "spedup", "duration": 200, "title": "Song (sped up)"},
        ]
        ctx = self._patched(entries)
        try:
            # expected 200s; top is 4s off (within 7s tolerance) so it stays
            url = self._scraper()._select_youtube_match("ytsearch5:song", 200)
        finally:
            ctx.stop()
        assert url == "https://www.youtube.com/watch?v=official"

    def test_falls_back_to_first_without_expected_duration(self):
        """No known duration keeps the top available result (legacy behavior)."""
        entries = [
            {"id": "first", "duration": 183, "title": "A"},
            {"id": "second", "duration": 127, "title": "B"},
        ]
        ctx = self._patched(entries)
        try:
            url = self._scraper()._select_youtube_match("ytsearch5:x", None)
        finally:
            ctx.stop()
        assert url == "https://www.youtube.com/watch?v=first"

    def test_returns_none_on_no_results(self):
        """An empty search returns None so the caller can fall through / fail."""
        ctx = self._patched([])
        try:
            url = self._scraper()._select_youtube_match("ytsearch5:nothing", 200)
        finally:
            ctx.stop()
        assert url is None

    def test_rejects_wrong_song_by_right_artist_close_duration(self):
        """The Mi Gente / Mi Chico failure mode (closes #52).

        Spotify says `Mi Gente` by `DJ Goja` is 114.8s. YouTube's top hit
        for that search is `Dj Goja - Mi Chico` at 117s - same artist,
        almost identical duration, completely different song. The prior
        duration-only matcher trusted the top hit and shipped Mi Chico
        audio under Mi Gente metadata. With title-and-artist matching,
        Mi Chico fails the title test, no other candidate has both `Mi
        Gente` AND `DJ Goja` in its YouTube title, so we return None and
        the user gets a clear `not found` instead of wrong audio.
        """
        entries = [
            {"id": "michico", "duration": 117, "title": "Dj Goja - Mi Chico (Official Video)"},
            {"id": "remix", "duration": 126, "title": "Mi Gente Remix by SkywiinPROD"},
            {"id": "balvin", "duration": 192, "title": "J Balvin Mi Gente (Bass Boost)"},
        ]
        ctx = self._patched(entries)
        try:
            url = self._scraper()._select_youtube_match(
                "ytsearch5:Mi Gente DJ Goja audio",
                expected_duration_s=114.8,
                expected_title="Mi Gente",
                expected_artists="DJ Goja",
            )
        finally:
            ctx.stop()
        assert url is None

    def test_picks_artist_and_title_match_over_artist_only(self):
        """Given the title-match passes for several candidates, prefer the
        one that also has the artist in the YouTube title."""
        entries = [
            {"id": "remix", "duration": 200, "title": "Blinding Lights Remix (by SomeoneElse)"},
            {"id": "right", "duration": 200, "title": "The Weeknd - Blinding Lights (Official)"},
        ]
        ctx = self._patched(entries)
        try:
            url = self._scraper()._select_youtube_match(
                "ytsearch5:Blinding Lights The Weeknd audio",
                expected_duration_s=200,
                expected_title="Blinding Lights",
                expected_artists="The Weeknd",
            )
        finally:
            ctx.stop()
        assert url == "https://www.youtube.com/watch?v=right"

    def test_youtube_artist_song_format_doesnt_get_split(self):
        """Regression for an intermediate bug: an early variant-strip in
        the normalizer split `The Weeknd - Blinding Lights` into just
        `The Weeknd` and lost the song name, killing every legitimate
        match. The fix only strips variants from the Spotify side.
        """
        entries = [
            {"id": "yt", "duration": 200, "title": "The Weeknd - Blinding Lights (Official Audio)"},
        ]
        ctx = self._patched(entries)
        try:
            url = self._scraper()._select_youtube_match(
                "ytsearch5:Blinding Lights The Weeknd audio",
                expected_duration_s=200,
                expected_title="Blinding Lights",
                expected_artists="The Weeknd",
            )
        finally:
            ctx.stop()
        assert url == "https://www.youtube.com/watch?v=yt"

    def test_strips_spotify_variant_suffix(self):
        """Spotify ` - Remastered YYYY` / ` - Live` / etc. shouldn't keep
        legitimate YouTube uploads from matching."""
        entries = [
            {"id": "queen", "duration": 354, "title": "Queen - Bohemian Rhapsody (Official Video)"},
        ]
        ctx = self._patched(entries)
        try:
            url = self._scraper()._select_youtube_match(
                "ytsearch5:Bohemian Rhapsody Queen audio",
                expected_duration_s=354,
                expected_title="Bohemian Rhapsody - Remastered 2011",
                expected_artists="Queen",
            )
        finally:
            ctx.stop()
        assert url == "https://www.youtube.com/watch?v=queen"

    def test_rejects_when_only_match_has_wildly_wrong_duration(self):
        """Even when title+artist both match, a candidate that's >30s off
        the Spotify duration is almost certainly a live cover or extended
        edit; shipping it would still corrupt the user's library."""
        entries = [
            {"id": "live", "duration": 500, "title": "Queen - Bohemian Rhapsody (Live Aid 1985)"},
        ]
        ctx = self._patched(entries)
        try:
            url = self._scraper()._select_youtube_match(
                "ytsearch5:Bohemian Rhapsody Queen audio",
                expected_duration_s=354,
                expected_title="Bohemian Rhapsody",
                expected_artists="Queen",
            )
        finally:
            ctx.stop()
        assert url is None

    def test_handles_collaboration_artists_via_any_match(self):
        """For tracks with multiple artists (Spotify `Artist A, Artist B`),
        ANY of the artists appearing in the YouTube title is sufficient
        - YouTube uploads often credit only the primary artist in the title."""
        entries = [
            {"id": "fonsi", "duration": 228, "title": "Luis Fonsi - Despacito (Audio)"},
        ]
        ctx = self._patched(entries)
        try:
            url = self._scraper()._select_youtube_match(
                "ytsearch5:Despacito Luis Fonsi audio",
                expected_duration_s=228,
                expected_title="Despacito",
                expected_artists="Luis Fonsi, Daddy Yankee",
            )
        finally:
            ctx.stop()
        assert url == "https://www.youtube.com/watch?v=fonsi"

    def test_normalize_strips_apostrophes_without_creating_word_breaks(self):
        """`I'm Yours` -> `im yours` (not `i m yours`) so it matches a YT
        upload titled `Jason Mraz - I'm Yours`."""
        from sunnify_engine import MusicScraper

        assert MusicScraper._normalize_title("I'm Yours") == "im yours"
        assert MusicScraper._normalize_title("Don't Stop Me Now") == "dont stop me now"

    def test_normalize_strips_diacritics(self):
        """Café -> cafe (NFKD); MONTAGEM BAILÃO -> montagem bailao."""
        from sunnify_engine import MusicScraper

        assert MusicScraper._normalize_title("Café") == "cafe"
        assert MusicScraper._normalize_title("MONTAGEM BAILÃO") == "montagem bailao"
        assert MusicScraper._normalize_title("Beyoncé") == "beyonce"

    def test_normalize_preserves_non_latin_scripts(self):
        """The old [^a-z0-9] class erased Cyrillic/CJK/Greek titles to "" so
        no candidate could ever match (#77). Normalization must keep word
        characters from any script, lowercased where the script has case."""
        from sunnify_engine import MusicScraper

        assert MusicScraper._normalize_title("Группа крови") == "группа крови"
        assert MusicScraper._normalize_title("君の名は") == "君の名は"
        assert MusicScraper._normalize_title("Ελλάδα") == "ελλαδα"
        # punctuation still collapses regardless of script
        assert MusicScraper._normalize_title("Кино: «Группа крови»!") == "кино группа крови"
        # Indic vowel signs are Mn/Mc marks with combining class 0: they
        # must survive normalization or distinct words collapse to the same
        # consonant skeleton ("दिल" heart vs "दाल" lentils) and the title
        # filter gains a wrong-audio vector.
        assert MusicScraper._normalize_title("दिल") != MusicScraper._normalize_title("दाल")
        assert MusicScraper._normalize_title("देवनागरी गीत") == "देवनागरी गीत"
        assert MusicScraper._normalize_title("เพลงไทย") == "เพลงไทย"

    def test_normalize_arabic_variants_tatweel_and_eastern_digits(self):
        """Arabic Spotify vs YouTube titles routinely differ in Alef/Hamza forms,
        Alef Maksura vs Yeh, Teh Marbuta vs Heh, kashida/tatweel, tashkeel, and
        Eastern-Arabic numerals."""
        from sunnify_engine import MusicScraper

        assert MusicScraper._normalize_title("أُغْنِيَةُ الحُبّ ـ ٢٠٢٦") == (
            MusicScraper._normalize_title("اغنيه الحب 2026")
        )
        assert MusicScraper._normalize_title("فؤاد وموسى والرسائل") == "فواد وموسي والرسايل"

    def test_normalize_folds_persian_letter_forms(self):
        """Persian and Urdu keyboards type yeh, kaf and heh as different code
        points from the Arabic ones a title is usually stored with."""
        from sunnify_engine import MusicScraper

        norm = MusicScraper._normalize_title
        assert norm("علی") == norm("علي")  # farsi yeh
        assert norm("کتاب") == norm("كتاب")  # keheh
        assert norm("خانهٔ") == norm("خانه")  # heh with hamza above
        assert norm("ٱلله") == norm("الله")  # alef wasla

    def test_normalize_folds_hamza_seats_without_a_table(self):
        """NFKD splits a hamza seat into its base letter and a mark, so these
        fold through the same path as latin accents."""
        from sunnify_engine import MusicScraper

        norm = MusicScraper._normalize_title
        for seated, bare in (("أنا", "انا"), ("إنت", "انت"), ("آه", "اه"), ("فؤاد", "فواد")):
            assert norm(seated) == norm(bare)

    @pytest.mark.parametrize("digits", ["٢٠٢٦", "۲۰۲۶", "२०२६", "২০২৬", "๒๐๒๖", "２０２６"])
    def test_normalize_reads_any_scripts_digits_as_ascii(self, digits):
        from sunnify_engine import MusicScraper

        assert MusicScraper._normalize_title(f"Hits {digits}") == "hits 2026"

    def test_non_latin_artist_falls_back_to_title_only(self):
        """A native-script artist whose YouTube uploads are romanized must not
        arm the artist gate into rejecting everything. Pre-unicode these
        tokens vanished and the gate was skipped; that semantic is kept
        (Молчат Дома vs 'Molchat Doma' uploads)."""
        entries = [
            {"id": "md", "duration": 205, "title": "Molchat Doma - Discoteque (Official Audio)"},
            {"id": "other", "duration": 400, "title": "Something Else Entirely"},
        ]
        ctx = self._patched(entries)
        try:
            url = self._scraper()._select_youtube_match(
                "ytsearch5:Discoteque Молчат Дома audio",
                205,
                expected_title="Discoteque",
                expected_artists="Молчат Дома",
            )
        finally:
            ctx.stop()
        assert url == "https://www.youtube.com/watch?v=md"

    def test_latin_artist_gate_still_enforced(self):
        """The fallback must NOT weaken #52 for Latin artists: right title by
        the wrong uploader still gets rejected when the artist never appears."""
        entries = [
            {"id": "cover", "duration": 200, "title": "Mi Gente (Best Cover 2024)"},
        ]
        ctx = self._patched(entries)
        try:
            url = self._scraper()._select_youtube_match(
                "ytsearch5:Mi Gente DJ Goja audio",
                200,
                expected_title="Mi Gente",
                expected_artists="DJ Goja",
            )
        finally:
            ctx.stop()
        assert url is None

    def test_same_script_cyrillic_title_matches_strict(self):
        """A Cyrillic Spotify track vs a Cyrillic YouTube upload must match in
        STRICT mode - this was the #77 report ('files with Cyrillic in the
        name don't download'): an identical title was rejected."""
        entries = [
            {"id": "kino", "duration": 285, "title": "Кино - Группа крови (Официальное аудио)"},
            {"id": "wrong", "duration": 500, "title": "Кино - Пачка сигарет"},
        ]
        ctx = self._patched(entries)
        try:
            url = self._scraper()._select_youtube_match(
                "ytsearch5:Группа крови Кино audio",
                285,
                expected_title="Группа крови",
                expected_artists="Кино",
            )
        finally:
            ctx.stop()
        assert url == "https://www.youtube.com/watch?v=kino"

    def test_latin_matching_pins_unchanged(self):
        """Pin the exact normalized forms the #52 guardrail decisions rely on;
        the unicode-aware class must be byte-identical to the old ASCII one
        for Latin input (proven by 100k-case fuzz before shipping)."""
        from sunnify_engine import MusicScraper

        pins = {
            "Mi Gente (feat. J Balvin)": "mi gente",
            "Hello - Live": "hello live",
            "I'm Yours": "im yours",
            "Blinding Lights": "blinding lights",
            "wag_wan": "wag wan",
        }
        for raw, expected in pins.items():
            assert MusicScraper._normalize_title(raw) == expected, raw

    @pytest.mark.parametrize(
        ("title", "upload", "matches"),
        [
            ("(sic)", "Slipknot - (Sic) (Audio)", True),
            ("(sic)", "Slipknot - SIC [HD]", True),
            ("(515)", "(515)", True),
            ("(Nice Dream)", "[Nice Dream]", True),
            ("(JFK)", "MUSE | [JFK]", True),
            ("[Intro]", "J. Cole - Intro", True),
            # a bracket behind another song's name is still an addition to that song
            ("(Interlude)", "Feeling U, Feeling Me (Interlude)", False),
            ("(Interlude)", "Alicia Keys - Never Felt This Way (Interlude)", False),
            # an artist's other interludes and intros carry the word in their own names
            ("(Interlude)", "Kehlani - shooter interlude [Official Audio]", False),
            ("(Intro)", "J. Cole - 39 Intro (Official Audio)", False),
            ("(Skit)", "Skit #1", False),
            ("[Drill Sergeant]", "Muse - Psycho [Intro: Drill Sergeant] - Live", False),
            ("(Take-Off)", "Artist - (Take-Off) (Audio)", True),
            ("(sic)", "Slipknot - (Sickness)", False),
            ("(sic)", "Slipknot - Psychosocial [Official Video]", False),
            # nothing in the brackets to compare
            ("( )", "Sigur Ros - ( )", False),
            ("(feat. X)", "Artist - (feat. X)", False),
            # a title with words outside brackets never reads the upload's brackets
            ("JFK", "Muse - [JFK]", False),
            ("Runnin' (Interlude)", "Kehlani - (Interlude)", False),
        ],
    )
    def test_a_title_all_in_brackets_is_compared_by_its_words(self, title, upload, matches):
        """ "(sic)" normalized to nothing, so every upload of it was rejected."""
        from sunnify_engine import MusicScraper

        assert MusicScraper._title_plausibly_matches(upload, title) is matches

    def test_a_title_all_in_brackets_passes_the_other_gates_too(self):
        entries = [
            {"id": "live", "duration": 199, "title": "Slipknot - (sic) (Live At Dynamo)"},
            {"id": "cover", "duration": 199, "title": "(sic)", "channel": "Some Drummer"},
            {"id": "medley", "duration": 238, "title": "Slipknot - 742617000027 & sic"},
        ]
        real = {"id": "real", "duration": 200, "title": "Slipknot - (Sic) (Audio)"}
        for found, wanted in ((entries, None), ([*entries, real], "real")):
            ctx = self._patched(found)
            try:
                url = self._scraper()._select_youtube_match(
                    "ytsearch5:(sic) Slipknot audio",
                    199,
                    expected_title="(sic)",
                    expected_artists="Slipknot",
                )
            finally:
                ctx.stop()
            assert url == (wanted and f"https://www.youtube.com/watch?v={wanted}")


class TestMatcherOtherCutsAndChannels:
    """The strict selector's two blind spots, measured on regional chart tracks:
    an upload naming another cut of the song (cover, live, instrumental, 8D)
    passed the title check with its brackets stripped, and the artist's own
    channel failed the artist check when the title was the song name alone."""

    @staticmethod
    def _select(entries, title, artists, duration=200, **scraper_kw):
        from sunnify_engine import MusicScraper

        scraper = MusicScraper(**scraper_kw)

        @contextlib.contextmanager
        def fake_youtube(_opts):
            ydl = MagicMock()
            ydl.extract_info.return_value = {"entries": entries}
            yield ydl

        scraper._youtube = fake_youtube
        return scraper._select_youtube_match(
            "ytsearch5:x", duration, expected_title=title, expected_artists=artists
        )

    @pytest.mark.parametrize(
        "yt_title",
        [
            "Pretender (Instrumental)",
            "Sakuranbo (Inst.)",
            "Shotta's. (8D Audio)",
            "KALYANI (7000D Audio Feel The Experience)",
            "Choi Yu Ree - When I Stop Thinking (Live)",
            "Catch Catch (Chinese Ver.)",
            "Resenha dos Amigos | Piano Cover | Karaoke",
            "PERMA - Bugünlerde (Speed Up)",
            "Liberdade Provisória (Ao Vivo)",
            "Corazón Partío (Acústico)",
            "Song_Name_live_at_wembley",
        ],
    )
    def test_an_upload_naming_another_cut_is_one(self, yt_title):
        from sunnify_engine import MusicScraper

        assert MusicScraper._names_other_cut(yt_title, "Some Studio Track", "Some Artist")

    @pytest.mark.parametrize(
        ("yt_title", "title", "artists"),
        [
            ("The Weeknd - Blinding Lights (Official Audio)", "Blinding Lights", "The Weeknd"),
            ("Queen - Bohemian Rhapsody (Live Aid)", "Bohemian Rhapsody - Live Aid", "Queen"),
            ("Felipe & Rodrigo - Pós (Live)", "Pós - Ao Vivo", "Felipe & Rodrigo"),
            ("Hello (Remix)", "Hello - Remix", "Adele"),
            ("Billy Joel - Piano Man (Official HD Video)", "Piano Man", "Billy Joel"),
            ("The Piano Guys - A Thousand Years", "A Thousand Years", "The Piano Guys"),
            ("Olive - You're Not Alone", "You're Not Alone", "Olive"),
            ("Sia - Alive (Official Video)", "Alive", "Sia"),
            ("Mariah Carey - Hero [English Lyrics]", "Hero", "Mariah Carey"),
            ("Happy Xmas (War Is Over) (Ultimate Mix)", "Happy Xmas (War Is Over)", "John Lennon"),
            ("Jung Kook - 3D (feat. Jack Harlow)", "3D (feat. Jack Harlow)", "Jung Kook"),
        ],
    )
    def test_the_same_cut_is_not_flagged(self, yt_title, title, artists):
        """A marker the track uses itself, in its title or its artists, is not a
        difference, and a marker inside another word is not a marker."""
        from sunnify_engine import MusicScraper

        assert not MusicScraper._names_other_cut(yt_title, title, artists)

    def test_other_cut_alone_means_not_found(self):
        entries = [{"id": "inst", "duration": 200, "title": "Artist - Song (Instrumental)"}]
        assert self._select(entries, "Song", "Artist") is None

    def test_clean_upload_wins_over_an_other_cut_of_the_exact_length(self):
        """The duration tie-break used to pick the instrumental: same title,
        same artist, closer length."""
        entries = [
            {"id": "inst", "duration": 200, "title": "Song (Instrumental)", "channel": "Artist"},
            {"id": "audio", "duration": 203, "title": "Artist - Song (Official Audio)"},
        ]
        assert self._select(entries, "Song", "Artist").endswith("v=audio")

    def test_a_live_track_still_matches_its_live_upload(self):
        entries = [{"id": "live", "duration": 200, "title": "Artist - Song (Live at Wembley)"}]
        assert self._select(entries, "Song - Live at Wembley", "Artist").endswith("v=live")

    @pytest.mark.parametrize(
        ("artists", "channel"),
        [
            ("Fadel Chaker", "Fadel Chaker"),
            ("Ayed", "Ayed - Topic"),
            ("Shreya Ghoshal, Farhan Saeed", "Shreya Ghoshal Official"),
            ("Louay Adnan", "Louay Adnan لؤي عدنان"),
            ("John Lennon, Yoko Ono", "johnlennon"),
            ("The Weeknd", "TheWeekndVEVO"),
        ],
    )
    def test_the_artists_own_channel_passes_the_artist_gate(self, artists, channel):
        entries = [{"id": "art", "duration": 200, "title": "Song", "channel": channel}]
        assert self._select(entries, "Song", artists).endswith("v=art")

    @pytest.mark.parametrize("channel", ["Asia Music", "Lyrics Hub", "", None])
    def test_another_channel_does_not_pass_it(self, channel):
        """Whole names only: "sia" inside "asia" is someone else's channel."""
        entries = [{"id": "x", "duration": 200, "title": "Song", "channel": channel}]
        assert self._select(entries, "Song", "Sia") is None

    def test_uploader_stands_in_when_channel_is_missing(self):
        entries = [{"id": "art", "duration": 200, "title": "Song", "uploader": "Fadel Chaker"}]
        assert self._select(entries, "Song", "Fadel Chaker").endswith("v=art")


class TestSaveConfigIsAtomic:
    """A crash, a full disk or a bad value mid-save must leave the previous
    settings file, never half of a new one (which loads as all defaults)."""

    @staticmethod
    def _saved(tmp_path):
        import json

        return json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))

    def test_save_replaces_the_file_and_leaves_no_temp_behind(self, tmp_path):
        import sunnify_engine as engine

        with patch.object(engine, "_config_path", return_value=str(tmp_path / "config.json")):
            engine.save_config({"format": "flac"})
            engine.save_config({"format": "m4a"})
        assert self._saved(tmp_path) == {"format": "m4a"}
        assert [p.name for p in tmp_path.iterdir()] == ["config.json"]

    def test_a_write_that_dies_midway_keeps_the_previous_file(self, tmp_path):
        import json

        import sunnify_engine as engine

        def dies_midway(_obj, handle, **_kw):
            handle.write('{"format": "fl')
            raise OSError("No space left on device")

        with patch.object(engine, "_config_path", return_value=str(tmp_path / "config.json")):
            engine.save_config({"format": "flac"})
            with patch.object(json, "dump", dies_midway):
                engine.save_config({"format": "opus"})
        assert self._saved(tmp_path) == {"format": "flac"}
        assert [p.name for p in tmp_path.iterdir()] == ["config.json"]

    def test_a_value_json_cannot_write_keeps_the_previous_file(self, tmp_path):
        import sunnify_engine as engine

        with patch.object(engine, "_config_path", return_value=str(tmp_path / "config.json")):
            engine.save_config({"format": "flac"})
            engine.save_config({"format": {"a", "set"}})
        assert self._saved(tmp_path) == {"format": "flac"}
        assert [p.name for p in tmp_path.iterdir()] == ["config.json"]


class TestLoadConfigEncodings:
    """Notepad and PowerShell save text with a byte order mark or as utf-16, and
    older editors in the local code page."""

    @staticmethod
    def _load(tmp_path, data):
        import sunnify_engine as engine

        (tmp_path / "config.json").write_bytes(data)
        with patch.object(engine, "_config_path", return_value=str(tmp_path / "config.json")):
            return engine.load_config()

    @pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "utf-16-le"])
    def test_a_file_saved_in_a_unicode_encoding_is_read(self, tmp_path, encoding):
        text = '{"format": "flac", "download_path": "/music/Müzik 아이유"}'
        cfg = self._load(tmp_path, text.encode(encoding))
        assert (cfg["format"], cfg["download_path"]) == ("flac", "/music/Müzik 아이유")

    @pytest.mark.parametrize(
        "data", ['{"format": "flac", "x": "Müzik"}'.encode("cp1252"), b"\xff\xfe{", b"", b"{"]
    )
    def test_a_file_that_cannot_be_read_gives_the_defaults(self, tmp_path, data):
        assert self._load(tmp_path, data)["format"] == "mp3"


class TestNextUploadWhenOneIsGone:
    """The best match can be blocked in the user's country, removed or private.
    The loop used to retry that one upload and report the track not found,
    while the same search held another acceptable result."""

    @staticmethod
    def _run(tmp_path, picks, reasons):
        """Drive download_track_audio with a scripted selector and a yt-dlp that
        writes a file only for the upload named "good", else reports reasons[id]."""
        import sunnify_engine as engine

        scraper = engine.MusicScraper()
        destination = tmp_path / "Song - Artist.mp3"
        asked, tried = [], []

        def select(_query, _duration, exclude=(), **_kwargs):
            asked.append(set(exclude))
            left = [video for video in picks if video not in exclude]
            return f"https://www.youtube.com/watch?v={left[0]}" if left else None

        @contextlib.contextmanager
        def youtube(opts):
            ydl = MagicMock()

            def extract(url, download=False):
                video = url.rsplit("=", 1)[-1]
                tried.append(video)
                if video == "good":
                    return _finish(opts)
                opts["logger"].error(reasons[video])

            ydl.extract_info.side_effect = extract
            yield ydl

        scraper._select_youtube_match = select
        scraper._youtube = youtube
        with patch("sunnify_engine.get_ffmpeg_path", return_value="/usr/bin"):
            try:
                result = scraper.download_track_audio(
                    "ytsearch1:Song Artist audio", str(destination)
                )
            except RuntimeError as exc:
                result = exc
        return result, asked, tried

    @pytest.mark.parametrize(
        "reason",
        [
            "ERROR: [youtube] gone: Video unavailable",
            "ERROR: [youtube] gone: This content isn\u2019t available.",
            "ERROR: [youtube] gone: The uploader has not made this video available in your country",
            "ERROR: [youtube] gone: Private video. Sign in if you've been granted access",
            "ERROR: [youtube] gone: This video has been removed by the uploader",
            "ERROR: [youtube] gone: Join this channel to get access to members-only content",
            "ERROR: [youtube] gone: Sign in to confirm your age.",
        ],
    )
    def test_a_gone_upload_is_skipped_for_the_next_acceptable_one(self, tmp_path, reason):
        result, asked, tried = self._run(tmp_path, ["gone", "good"], {"gone": reason})
        assert str(result).endswith("Song - Artist.mp3")
        assert asked == [set(), {"gone"}]
        assert tried == [
            "gone",
            "gone",
            "good",
        ]  # default and fallback clients, then the next upload

    def test_a_failure_that_is_not_about_the_upload_does_not_fan_out(self, tmp_path):
        """A broken engine or a gated network fails the same way for every
        upload; trying three of them only makes each track fail slower."""
        reasons = {"a": "ERROR: [youtube] a: The page needs to be reloaded."}
        result, asked, tried = self._run(tmp_path, ["a", "good"], reasons)
        assert isinstance(result, RuntimeError)
        assert "good" not in tried
        assert all(not exclusions for exclusions in asked)

    def test_a_rate_limited_session_is_not_a_gone_upload(self, tmp_path):
        """YouTube words its hourly limit "This content isn't available, try again later".
        Read as a blocked upload, it cost three uploads on every track left in the playlist."""
        reasons = dict.fromkeys("abc", TestNetworkBlockNotice.RATE_LIMITED)
        result, asked, tried = self._run(tmp_path, ["a", "b", "c", "good"], reasons)
        assert isinstance(result, RuntimeError)
        assert tried == ["a", "a"]  # default and fallback clients, and no second search
        assert asked == [set()]

    def test_it_gives_up_after_three_gone_uploads(self, tmp_path):
        reasons = dict.fromkeys("abcd", "ERROR: Video unavailable")
        result, _asked, tried = self._run(tmp_path, ["a", "b", "c", "d", "good"], reasons)
        assert isinstance(result, RuntimeError)
        assert sorted(set(tried)) == ["a", "b", "c"]

    def test_the_selector_leaves_excluded_uploads_out(self):
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        entries = [
            {"id": "first", "duration": 200, "title": "Artist - Song"},
            {"id": "second", "duration": 203, "title": "Artist - Song (Official Audio)"},
        ]

        @contextlib.contextmanager
        def youtube(_opts):
            ydl = MagicMock()
            ydl.extract_info.return_value = {"entries": entries}
            yield ydl

        scraper._youtube = youtube
        pick = lambda exclude: scraper._select_youtube_match(  # noqa: E731
            "ytsearch5:x", 200, expected_title="Song", expected_artists="Artist", exclude=exclude
        )
        assert pick(()).endswith("v=first")
        assert pick({"first"}).endswith("v=second")
        assert pick({"first", "second"}) is None


class TestSearchWithoutAudio:
    """YouTube matches the word "audio" too, so a little-played upload can be missing from
    the results for "<title> <artist> audio" and first for the title and artist alone (#158)."""

    RIGHT = {"id": "right", "duration": 201, "title": "Song", "channel": "Artist - Topic"}
    OTHER = {"id": "other", "duration": 200, "title": "Something Else (Official Audio)"}

    @staticmethod
    def _run(tmp_path, results, title="Song", loose=False, refusal=""):
        """Drive download_track_audio with the real selector over scripted results per query."""
        import sunnify_engine as engine

        scraper = engine.MusicScraper(loose_match=loose)
        destination = tmp_path / "Song - Artist.mp3"
        asked, tried = [], []

        @contextlib.contextmanager
        def youtube(opts):
            ydl = MagicMock()

            def extract(target, download=False):
                if not download:
                    asked.append(target.removeprefix("ytsearch5:"))
                    return {"entries": results.get(asked[-1], [])}
                tried.append(target.rsplit("=", 1)[-1])
                if not refusal:
                    return _finish(opts)
                opts["logger"].error(refusal)

            ydl.extract_info.side_effect = extract
            yield ydl

        scraper._youtube = youtube
        with patch("sunnify_engine.get_ffmpeg_path", return_value="/usr/bin"):
            try:
                scraper.download_track_audio(
                    f"ytsearch1:{title} Artist audio",
                    str(destination),
                    expected_duration_s=200,
                    expected_title=title,
                    expected_artists="Artist",
                )
            except RuntimeError as exc:
                return asked, tried, str(exc)
        return asked, tried, scraper._pick.closest

    def test_a_song_the_first_search_misses_is_found_without_the_word(self, tmp_path):
        results = {"Song Artist audio": [self.OTHER], "Song Artist": [self.OTHER, self.RIGHT]}
        asked, tried, closest = self._run(tmp_path, results)
        assert asked == ["Song Artist audio", "Song Artist"]
        assert tried == ["right"]
        assert closest is None

    def test_a_song_the_first_search_finds_is_not_searched_again(self, tmp_path):
        asked, tried, _closest = self._run(tmp_path, {"Song Artist audio": [self.RIGHT]})
        assert asked == ["Song Artist audio"]
        assert tried == ["right"]

    def test_brackets_are_dropped_before_the_word_is(self, tmp_path):
        asked, tried, said = self._run(tmp_path, {}, title="Song (528 Hz)")
        assert asked == ["Song (528 Hz) Artist audio", "Song Artist audio", "Song (528 Hz) Artist"]
        assert tried == []
        assert "no playable audio source" in said

    def test_a_confident_match_comes_before_an_earlier_closest_result(self, tmp_path):
        """With loose matching on, the first search's closest result was saved while
        the next search held the song itself."""
        results = {"Song Artist audio": [self.OTHER], "Song Artist": [self.RIGHT]}
        _asked, tried, closest = self._run(tmp_path, results, loose=True)
        assert tried == ["right"]
        assert closest is None

    def test_the_closest_result_is_still_the_first_search_that_has_one(self, tmp_path):
        later = {**self.OTHER, "id": "later"}
        results = {"Song Artist audio": [self.OTHER], "Song Artist": [later]}
        _asked, tried, closest = self._run(tmp_path, results, loose=True)
        assert tried == ["other"]
        assert closest["upload"] == "Something Else (Official Audio)"

    def test_a_refused_match_is_not_traded_for_a_closest_result(self, tmp_path):
        """The song is there, YouTube just won't serve it now: saving another one in its
        place would also keep the next run from fetching it."""
        results = {"Song Artist audio": [self.RIGHT], "Song Artist": [self.OTHER]}
        _asked, tried, said = self._run(
            tmp_path, results, loose=True, refusal=TestNetworkBlockNotice.BLOCKED
        )
        assert set(tried) == {"right"}
        assert "not a bot" in said


class TestDetectImageMime:
    """Tests for _detect_image_mime image-format sniffing (closes #46).

    Spotify currently serves JPEG cover art but the writer code now sniffs
    the magic bytes so a future content-type change does not silently
    produce broken APIC / covr / Picture frames mis-tagged as JPEG.
    """

    def test_jpeg_magic(self):
        from sunnify_engine import _detect_image_mime

        # JPEG: every variant starts with FF D8 FF (JFIF / Exif / SOI markers)
        assert _detect_image_mime(b"\xff\xd8\xff\xe0\x00\x10JFIF") == "image/jpeg"
        assert _detect_image_mime(b"\xff\xd8\xff\xdb") == "image/jpeg"

    def test_png_magic(self):
        from sunnify_engine import _detect_image_mime

        # PNG: 8-byte signature per W3C spec section 5.2
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
        assert _detect_image_mime(png) == "image/png"

    def test_unknown_falls_back_to_jpeg(self):
        from sunnify_engine import _detect_image_mime

        # Anything we can't identify (a future webp/avif response, say) is
        # claimed as jpeg so we still hand the writer *something* coherent.
        assert _detect_image_mime(b"RIFF\x00\x00\x00\x00WEBP") == "image/jpeg"
        assert _detect_image_mime(b"") == "image/jpeg"


class TestMp3MetadataIsV23:
    """End-to-end verification that mp3 metadata writes are v2.3-compliant.

    Real mutagen + real file, not mocks: we want to catch a regression where
    the format byte slips back to v2.4 or the APIC encoding goes back to
    UTF-8 (both of which are what was being shipped pre-2.0.8 and broke cover
    display on iTunes / Windows Media Player / car head-units).
    """

    @staticmethod
    def _minimal_mp3(path):
        # MPEG-1 Layer III frame: sync + valid header + 417 zero bytes
        # (same trick used by other tests). Not playable but mutagen treats
        # it as a real mp3 for tag-write purposes. Seed an empty ID3v2 tag
        # so EasyID3 has something to read (the production path is fine
        # because yt-dlp + FFmpeg always emit a TSSE tag, but a freshly-
        # constructed fixture file has no header).
        from mutagen.id3 import ID3

        with open(path, "wb") as f:
            f.write(b"\xff\xfb\x90\x00" + b"\x00" * 417)
        empty = ID3()
        empty.save(path)

    def test_writes_id3v23_header(self, tmp_path):
        from sunnify_engine import _write_metadata_mp3

        path = str(tmp_path / "v23.mp3")
        self._minimal_mp3(path)
        _write_metadata_mp3(
            path,
            {"title": "T", "artists": "A", "album": "Al", "releaseDate": "2025", "trackNumber": 1},
            None,
        )

        # First 5 bytes of an ID3 tag are "ID3" + major + minor.
        # We want major=3 (v2.3), not the mutagen default 4 (v2.4).
        with open(path, "rb") as f:
            head = f.read(5)
        assert head[:3] == b"ID3"
        assert head[3] == 3, f"expected ID3v2.3, got v2.{head[3]}"

    def test_apic_frame_v23_encoding(self, tmp_path):
        from mutagen.id3 import ID3

        from sunnify_engine import _write_metadata_mp3

        path = str(tmp_path / "apic.mp3")
        self._minimal_mp3(path)
        # Real JPEG header so the writer's sniffer picks image/jpeg.
        cover = b"\xff\xd8\xff\xe0" + b"\x00" * 200
        _write_metadata_mp3(
            path,
            {
                "title": "T",
                "artists": "A",
                "album": "Al",
                "releaseDate": "2025",
                "trackNumber": 1,
            },
            cover,
        )

        id3 = ID3(path)
        assert id3.version[1] == 3, f"expected v2.3, got v2.{id3.version[1]}"
        apics = id3.getall("APIC")
        assert len(apics) == 1, "exactly one APIC frame should be written"
        apic = apics[0]
        assert apic.mime == "image/jpeg"
        assert apic.type == 3  # Cover (front) per the v2.3 enum
        assert apic.desc == "Cover"
        assert len(apic.data) == len(cover)
        # v2.3 only defines encoding 0 (Latin-1) and 1 (UTF-16+BOM).
        # encoding 3 (UTF-8) is the v2.4-only value that the pre-2.0.8
        # code was writing and that older players reject.
        assert apic.encoding in (0, 1), f"encoding {apic.encoding} is not v2.3-legal"

    def test_unicode_text_frames_roundtrip(self, tmp_path):
        """Non-ASCII titles/artists must survive the v2.3 downgrade."""
        from mutagen.easyid3 import EasyID3

        from sunnify_engine import _write_metadata_mp3

        path = str(tmp_path / "unicode.mp3")
        self._minimal_mp3(path)
        _write_metadata_mp3(
            path,
            {
                "title": "MONTAGEM BAILÃO",
                "artists": "Tëst Ãrtist",
                "album": "Ålbüm",
                "releaseDate": "2025",
                "trackNumber": 7,
            },
            None,
        )

        audio = EasyID3(path)
        assert audio["title"][0] == "MONTAGEM BAILÃO"
        assert audio["artist"][0] == "Tëst Ãrtist"
        assert audio["album"][0] == "Ålbüm"
        assert audio["tracknumber"][0] == "7"

    def test_png_cover_writes_image_png_mime(self, tmp_path):
        """A PNG-magic cover must produce APIC mime=image/png, not jpeg."""
        from mutagen.id3 import ID3

        from sunnify_engine import _write_metadata_mp3

        path = str(tmp_path / "png.mp3")
        self._minimal_mp3(path)
        cover = b"\x89PNG\r\n\x1a\n" + b"\x00" * 200
        _write_metadata_mp3(
            path,
            {
                "title": "T",
                "artists": "A",
                "album": "Al",
                "releaseDate": "2025",
                "trackNumber": 1,
            },
            cover,
        )

        apic = ID3(path).getall("APIC")[0]
        assert apic.mime == "image/png"


class TestFlacMetadata:
    """FLAC cover embedding, with a focus on idempotency.

    mutagen's add_picture() appends, so re-tagging a FLAC that already has a
    cover would stack duplicate Picture blocks. The writer calls
    clear_pictures() first; these tests lock that in (mp3/m4a replace covers
    in place via frame HashKey / atom assignment, so only flac needed it).
    """

    @staticmethod
    def _minimal_flac(path):
        # 'fLaC' + a single STREAMINFO block (type 0, last-block flag set).
        # No audio frames; mutagen parses it for tag-write purposes. Built by
        # hand so the test has no ffmpeg dependency in CI.
        import struct

        si = bytearray(34)
        si[0:2] = struct.pack(">H", 4096)  # min blocksize
        si[2:4] = struct.pack(">H", 4096)  # max blocksize
        # sample_rate(20b)=44100 | channels-1(3b)=1 | bps-1(5b)=15 | total_samples(36b)=0
        si[10:18] = struct.pack(">Q", (44100 << 44) | (1 << 41) | (15 << 36) | 0)
        header = bytes([0x80]) + struct.pack(">I", 34)[1:]  # last-block, type 0, 24-bit len
        with open(path, "wb") as f:
            f.write(b"fLaC" + header + bytes(si))

    def test_single_write_embeds_one_cover_and_tags(self, tmp_path):
        from mutagen.flac import FLAC

        from sunnify_engine import _write_metadata_flac

        path = str(tmp_path / "one.flac")
        self._minimal_flac(path)
        cover = b"\xff\xd8\xff\xe0" + b"\x00" * 200
        _write_metadata_flac(
            path,
            {
                "title": "Sæson",
                "artists": "Sigur Rós",
                "album": "( )",
                "releaseDate": "2002",
                "trackNumber": 4,
            },
            cover,
        )

        audio = FLAC(path)
        assert audio["title"][0] == "Sæson"
        assert audio["artist"][0] == "Sigur Rós"
        assert audio["tracknumber"][0] == "4"
        assert len(audio.pictures) == 1
        assert audio.pictures[0].type == 3  # front cover
        assert audio.pictures[0].mime == "image/jpeg"

    def test_retag_stays_at_one_cover(self, tmp_path):
        from mutagen.flac import FLAC

        from sunnify_engine import _write_metadata_flac

        path = str(tmp_path / "twice.flac")
        self._minimal_flac(path)
        cover = b"\xff\xd8\xff\xe0" + b"\x00" * 200
        tags = {
            "title": "T",
            "artists": "A",
            "album": "Al",
            "releaseDate": "2025",
            "trackNumber": 1,
        }
        _write_metadata_flac(path, tags, cover)
        _write_metadata_flac(path, tags, cover)

        assert len(FLAC(path).pictures) == 1, "re-tag must not stack duplicate covers"

    def test_no_cover_writes_tags_without_picture(self, tmp_path):
        from mutagen.flac import FLAC

        from sunnify_engine import _write_metadata_flac

        path = str(tmp_path / "nocover.flac")
        self._minimal_flac(path)
        _write_metadata_flac(path, {"title": "T", "artists": "A"}, None)

        audio = FLAC(path)
        assert audio["title"][0] == "T"
        assert len(audio.pictures) == 0


class TestOpusAndWavMetadata:
    """Opus and wav used to be skipped by the tag thread, so two of the five
    formats landed with no title, artist or cover."""

    TAGS = {
        "title": "Désenchantée",
        "artists": "Mylène Farmer",
        "album": "L'autre...",
        "releaseDate": "1991-04-09",
        "trackNumber": 7,
        "lyrics": "first invented line\nsecond invented line",
    }
    JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64

    @staticmethod
    def _minimal_opus(path):
        # an id header, an empty comment header and one silent packet, paged by
        # mutagen so the checksums are right; no ffmpeg needed in CI
        # ref: RFC 7845 section 5.1 (OpusHead) and 5.2 (OpusTags)
        import struct

        from mutagen.ogg import OggPage

        head, tags, audio = OggPage(), OggPage(), OggPage()
        head.first, audio.last = True, True
        head.packets = [b"OpusHead" + struct.pack("<BBHIhB", 1, 2, 312, 48000, 0, 0)]
        tags.packets = [b"OpusTags" + struct.pack("<I", 4) + b"test" + struct.pack("<I", 0)]
        audio.packets = [b"\xf8\xff\xfe"]
        audio.position = 48000
        for sequence, page in enumerate((head, tags, audio)):
            page.serial, page.sequence = 1, sequence
        with open(path, "wb") as f:
            f.write(head.write() + tags.write() + audio.write())

    @staticmethod
    def _minimal_wav(path):
        import wave

        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(b"\x00\x00" * 800)

    def test_opus_gets_tags_cover_and_lyrics(self, tmp_path):
        import base64

        from mutagen.flac import Picture
        from mutagen.oggopus import OggOpus

        from sunnify_engine import _write_metadata_opus

        path = str(tmp_path / "t.opus")
        self._minimal_opus(path)
        _write_metadata_opus(path, self.TAGS, self.JPEG)
        audio = OggOpus(path)
        assert audio["title"] == ["Désenchantée"]
        assert audio["artist"] == ["Mylène Farmer"]
        assert audio["album"] == ["L'autre..."]
        assert audio["date"] == ["1991-04-09"]
        assert audio["tracknumber"] == ["7"]
        assert audio["lyrics"] == [self.TAGS["lyrics"]]
        # ref: https://wiki.xiph.org/VorbisComment#METADATA_BLOCK_PICTURE
        picture = Picture(base64.b64decode(audio["metadata_block_picture"][0]))
        assert (picture.type, picture.mime, picture.data) == (3, "image/jpeg", self.JPEG)

    def test_opus_retag_keeps_one_cover(self, tmp_path):
        from mutagen.oggopus import OggOpus

        from sunnify_engine import _write_metadata_opus

        path = str(tmp_path / "t.opus")
        self._minimal_opus(path)
        _write_metadata_opus(path, self.TAGS, self.JPEG)
        _write_metadata_opus(path, self.TAGS, self.JPEG)
        assert len(OggOpus(path)["metadata_block_picture"]) == 1

    def test_wav_gets_an_id3v23_chunk_and_still_reads_as_audio(self, tmp_path):
        import wave

        from mutagen.wave import WAVE

        from sunnify_engine import _write_metadata_wav

        path = str(tmp_path / "t.wav")
        self._minimal_wav(path)
        _write_metadata_wav(path, self.TAGS, self.JPEG)
        _write_metadata_wav(path, self.TAGS, self.JPEG)  # a re-tag replaces, never stacks
        id3 = WAVE(path).tags
        assert id3.version == (2, 3, 0)
        assert id3["TIT2"].text == ["Désenchantée"]
        assert id3["TPE1"].text == ["Mylène Farmer"]
        assert id3["TALB"].text == ["L'autre..."]
        assert id3["TRCK"].text == ["7"]
        assert len(id3.getall("APIC")) == 1 and id3.getall("APIC")[0].data == self.JPEG
        assert [frame.text for frame in id3.getall("USLT")] == [self.TAGS["lyrics"]]
        # the audio is untouched: python's own reader still sees every frame
        with wave.open(path, "rb") as w:
            assert (w.getnframes(), w.getframerate()) == (800, 8000)

    @pytest.mark.parametrize("ext", [".opus", ".wav"])
    def test_the_tag_writer_no_longer_skips_them(self, tmp_path, ext):
        from sunnify_engine import write_tags

        path = str(tmp_path / f"t{ext}")
        (self._minimal_opus if ext == ".opus" else self._minimal_wav)(path)
        assert write_tags({**self.TAGS, "cover": ""}, path) == "Tags added successfully"


class TestWriteTags:
    """Tests for write_tags and its synchronous cover fetch."""

    def test_meta_tags_written_to_file(self, tmp_path):
        """Verify ID3 tags are written correctly."""
        from sunnify_engine import write_tags

        # Create a minimal valid MP3 file for mutagen
        mp3_path = str(tmp_path / "test.mp3")
        # Write a minimal MP3 frame header so mutagen can parse it
        with open(mp3_path, "wb") as f:
            # Minimal MP3 frame: sync word + valid header + padding
            f.write(b"\xff\xfb\x90\x00" + b"\x00" * 417)

        tags = {
            "title": "Test Song",
            "artists": "Test Artist",
            "album": "Test Album",
            "releaseDate": "2024-01-01",
            "cover": "",
            "file": mp3_path,
        }

        with patch("sunnify_engine.EasyID3") as mock_easy:
            mock_audio = MagicMock()
            mock_easy.return_value = mock_audio
            assert write_tags(tags, mp3_path) == "Tags added successfully"
            mock_audio.__setitem__.assert_any_call("title", "Test Song")
            mock_audio.__setitem__.assert_any_call("artist", "Test Artist")
            mock_audio.__setitem__.assert_any_call("album", "Test Album")
            mock_audio.save.assert_called()

    def test_cover_art_fetched_synchronously(self):
        """Verify cover art is downloaded synchronously, not via nested QThread."""
        from sunnify_engine import write_tags

        tags = {
            "title": "Test",
            "artists": "Artist",
            "album": "Album",
            "releaseDate": "2024",
            "cover": "https://example.com/cover.jpg",
            "file": "/tmp/test.mp3",
        }

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.content = b"\x89PNG\r\n\x1a\n"  # Fake image data

        with (
            patch("sunnify_engine.EasyID3") as mock_easy,
            patch("sunnify_engine.ID3") as mock_id3,
            patch("sunnify_engine.requests.get", return_value=mock_response) as mock_get,
        ):
            mock_easy.return_value = MagicMock()
            mock_id3.return_value = MagicMock()
            assert write_tags(tags, "/tmp/test.mp3") == "Tags added successfully"

            # Verify synchronous requests.get was called (not DownloadCover QThread)
            mock_get.assert_called_once_with("https://example.com/cover.jpg", timeout=15)
            # Verify APIC frame was added via id3.add(APIC(...)) and the tag
            # was saved as v2.3 for max player compatibility (closes #46)
            mock_id3.return_value.add.assert_called_once()
            mock_id3.return_value.save.assert_called_with(v2_version=3)

    def test_cover_art_failure_does_not_crash(self):
        """Verify cover art failure is handled gracefully."""
        from sunnify_engine import write_tags

        tags = {
            "title": "Test",
            "artists": "Artist",
            "album": "",
            "releaseDate": "",
            "cover": "https://example.com/bad-cover.jpg",
            "file": "/tmp/test.mp3",
        }

        with (
            patch("sunnify_engine.EasyID3") as mock_easy,
            patch(
                "sunnify_engine.requests.get",
                side_effect=requests.RequestException("timeout"),
            ),
        ):
            mock_easy.return_value = MagicMock()
            # Should still report success (tags were written, just cover failed)
            assert write_tags(tags, "/tmp/test.mp3") == "Tags added successfully"


class TestAlbumArtist:
    """Guests change a song's artist, so without an album artist a player shows one
    album as several."""

    TAGS = {"title": "T", "artists": "JAY-Z, Kanye West", "album": "Al", "trackNumber": 1}

    @pytest.mark.parametrize(
        ("ext", "field"),
        [(".mp3", "TPE2"), (".wav", "TPE2"), (".flac", "albumartist"), (".opus", "albumartist")],
    )
    def test_each_format_gets_it_in_its_own_field(self, tmp_path, ext, field):
        import mutagen
        from mutagen.id3 import ID3

        from sunnify_engine import _METADATA_WRITERS

        def read():
            return ID3(path) if ext == ".mp3" else mutagen.File(path).tags

        path = str(tmp_path / f"t{ext}")
        {
            ".mp3": TestMp3MetadataIsV23()._minimal_mp3,
            ".wav": TestOpusAndWavMetadata._minimal_wav,
            ".flac": TestFlacMetadata._minimal_flac,
            ".opus": TestOpusAndWavMetadata._minimal_opus,
        }[ext](path)
        _METADATA_WRITERS[ext](path, {**self.TAGS, "albumArtist": ""}, None)
        assert field not in read()
        _METADATA_WRITERS[ext](path, {**self.TAGS, "albumArtist": "JAŸ-Z"}, None)
        assert list(read()[field]) == ["JAŸ-Z"]

    def test_m4a_gets_it_in_the_itunes_atom(self):
        from sunnify_engine import _write_metadata_m4a

        audio = MagicMock()
        with patch("mutagen.mp4.MP4", return_value=audio):
            _write_metadata_m4a("t.m4a", {**self.TAGS, "albumArtist": "JAŸ-Z"}, None)
        audio.__setitem__.assert_any_call("aART", "JAŸ-Z")

    @pytest.mark.parametrize("songs", [2, 3])  # one worker, then several
    @pytest.mark.parametrize(
        ("kind", "owner", "written"),
        [
            ("album", "JAŸ-Z,\u00a0Kanye West", "JAŸ-Z, Kanye West"),
            ("album", "Various Artists", "Various Artists"),
            ("album", None, ""),
            ("playlist", "Some Listener", ""),
        ],
    )
    def test_only_an_album_link_names_one(self, tmp_path, kind, owner, written, songs):
        """A playlist's owner is a listener, never the artist of its songs' albums."""
        from spotifydown_api import PlaylistInfo, TrackInfo
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        scraper.add_song_meta = MagicMock()
        scraper.download_track_audio = lambda _q, dest, **_k: open(dest, "wb").close() or dest
        api = MagicMock()
        api.get_playlist_metadata.return_value = PlaylistInfo("Al", owner, None, None)
        api.iter_playlist_tracks.return_value = [
            TrackInfo(f"id{i}", f"S{i}", f"Guest {i}", "Al", "2011", "x", None, None, {})
            for i in range(songs)
        ]
        scraper.ensure_spotifydown_api = lambda: api
        scraper.scrape_playlist(f"https://open.spotify.com/{kind}/abc", str(tmp_path))
        metas = [call.args[0] for call in scraper.add_song_meta.emit.call_args_list]
        assert [meta.get("albumArtist", "") for meta in metas] == [written] * songs


class TestStopButtonCooperative:
    """Tests for cooperative stop button behavior."""

    def test_cancel_event_stops_playlist_iteration(self):
        """Verify cancel event halts playlist download loop."""
        from sunnify_engine import MusicScraper

        cancel_event = threading.Event()
        scraper = MusicScraper(cancel_event=cancel_event)

        # Set cancel before scraping
        cancel_event.set()
        assert scraper.is_cancelled() is True


class TestParallelDownloads:
    """Tests for parallel track download behavior (issue #34)."""

    def _make_track(self, tid, title, artists="Artist"):
        """Build a minimal TrackInfo-like object for tests."""
        from spotifydown_api import TrackInfo

        return TrackInfo(
            id=tid,
            title=title,
            artists=artists,
            album=None,
            release_date=None,
            cover_url=None,
            duration_ms=None,
            preview_url=None,
            raw={},
        )

    def test_max_workers_default_is_four(self):
        """Default parallel worker count matches measured sweet spot."""
        from sunnify_engine import MusicScraper

        assert MusicScraper.MAX_WORKERS == 4

    def test_counter_increment_is_thread_safe(self):
        """Parallel increment_counter calls produce correct total with no races."""
        import concurrent.futures

        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        scraper.count_updated = MagicMock()

        iterations = 1000
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(lambda _: scraper.increment_counter(), range(iterations)))

        assert scraper.counter == iterations

    def test_failed_tracks_append_is_thread_safe(self):
        """Parallel appends to _failed_tracks don't lose entries."""
        import concurrent.futures

        from sunnify_engine import MusicScraper

        scraper = MusicScraper()

        def append_one(i):
            with scraper._failed_lock:
                scraper._failed_tracks.append(f"track_{i}")

        n = 500
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(append_one, range(n)))

        assert len(scraper._failed_tracks) == n

    def test_parallel_playlist_uses_max_workers_threads(self, tmp_path):
        """A playlist actually spawns MAX_WORKERS distinct threads."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        for sig in (
            "song_meta",
            "add_song_meta",
            "dlprogress_signal",
            "Resetprogress_signal",
            "PlaylistID",
            "song_Album",
            "PlaylistCompleted",
            "error_signal",
            "count_updated",
        ):
            setattr(scraper, sig, MagicMock())

        tracks = [self._make_track(f"id{i}", f"Song {i}") for i in range(8)]
        seen_workers: set[str] = set()
        barrier = threading.Barrier(MusicScraper.MAX_WORKERS, timeout=5)

        def fake_download(query, dest, **_kw):
            seen_workers.add(threading.current_thread().name)
            # Block until MAX_WORKERS threads have arrived concurrently. Proves
            # the pool really spawned that many threads in parallel.
            with contextlib.suppress(threading.BrokenBarrierError):
                barrier.wait()
            open(dest, "wb").close()
            return dest

        scraper.download_track_audio = fake_download
        mock_api = MagicMock()
        meta = MagicMock()
        meta.name = "T"
        meta.owner = "O"
        meta.cover_url = None
        meta.track_count = len(tracks)
        mock_api.get_playlist_metadata.return_value = meta
        mock_api.iter_playlist_tracks.return_value = iter(tracks)
        scraper.ensure_spotifydown_api = MagicMock(return_value=mock_api)
        scraper.format_playlist_name = lambda _m: "T"

        scraper.scrape_playlist("https://open.spotify.com/playlist/abc123", str(tmp_path))

        # With 8 tracks and MAX_WORKERS=4, exactly 4 unique worker threads ran
        assert len(seen_workers) == MusicScraper.MAX_WORKERS
        # Main test thread did not participate in downloads (pool ran them all)
        assert threading.current_thread().name not in seen_workers

    def test_exception_in_one_worker_does_not_abort_others(self, tmp_path):
        """A failure on one track must not prevent other tracks from finishing."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        for sig in (
            "song_meta",
            "add_song_meta",
            "dlprogress_signal",
            "Resetprogress_signal",
            "PlaylistID",
            "song_Album",
            "PlaylistCompleted",
            "error_signal",
            "count_updated",
        ):
            setattr(scraper, sig, MagicMock())

        tracks = [self._make_track(f"id{i}", f"Song {i}") for i in range(5)]
        completed = []

        def fake_download(query, dest, **_kw):
            if "Song 2" in query:
                raise RuntimeError("simulated yt-dlp failure")
            open(dest, "wb").close()
            completed.append(dest)
            return dest

        scraper.download_track_audio = fake_download
        mock_api = MagicMock()
        meta = MagicMock()
        meta.name = "T"
        meta.owner = "O"
        meta.cover_url = None
        meta.track_count = len(tracks)
        mock_api.get_playlist_metadata.return_value = meta
        mock_api.iter_playlist_tracks.return_value = iter(tracks)
        scraper.ensure_spotifydown_api = MagicMock(return_value=mock_api)
        scraper.format_playlist_name = lambda _m: "T"

        scraper.scrape_playlist("https://open.spotify.com/playlist/abc123", str(tmp_path))
        # 4 tracks downloaded, 1 failed
        assert len(completed) == 4
        assert "Song 2" in scraper._failed_tracks

    def test_the_list_is_read_on_one_thread(self, tmp_path):
        """A generator that two threads advance at once raises; the workers never touch it."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        for sig in (
            "song_meta",
            "add_song_meta",
            "dlprogress_signal",
            "Resetprogress_signal",
            "PlaylistID",
            "song_Album",
            "PlaylistCompleted",
            "error_signal",
            "count_updated",
        ):
            setattr(scraper, sig, MagicMock())

        main_thread_id = threading.get_ident()
        iter_threads = []

        def recording_generator():
            for i in range(4):
                iter_threads.append(threading.get_ident())
                yield self._make_track(f"id{i}", f"Song {i}")

        scraper.download_track_audio = lambda _q, d, **_kw: open(d, "wb").close() or d
        mock_api = MagicMock()
        meta = MagicMock()
        meta.name = "T"
        meta.owner = "O"
        meta.cover_url = None
        meta.track_count = 4
        mock_api.get_playlist_metadata.return_value = meta
        mock_api.iter_playlist_tracks.return_value = recording_generator()
        scraper.ensure_spotifydown_api = MagicMock(return_value=mock_api)
        scraper.format_playlist_name = lambda _m: "T"

        scraper.scrape_playlist("https://open.spotify.com/playlist/abc", str(tmp_path))
        assert all(tid == main_thread_id for tid in iter_threads)
        assert len(iter_threads) == 4

    def _listing_run(self, tmp_path, listing, cancel_event=None):
        """Run a playlist of 500 whose list is read slowly, by `listing`."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper(cancel_event=cancel_event)
        for sig in ("song_meta", "add_song_meta", "dlprogress_signal", "Resetprogress_signal"):
            setattr(scraper, sig, MagicMock())
        for sig in ("PlaylistID", "song_Album", "PlaylistCompleted", "error_signal"):
            setattr(scraper, sig, MagicMock())
        scraper.count_updated = scraper.status_signal = MagicMock()
        saved = threading.Event()

        def fake_download(_query, dest, **_kw):
            Path(dest).write_bytes(b"x")
            saved.set()
            return dest

        scraper.download_track_audio = fake_download
        api = MagicMock()
        api.get_playlist_metadata.return_value = SimpleNamespace(
            name="T", owner="O", cover_url=None, cover_sizes={}, track_count=500
        )
        api.iter_playlist_tracks.side_effect = lambda *_a, on_total, **_k: listing(
            saved, scraper, on_total
        )
        scraper.ensure_spotifydown_api = MagicMock(return_value=api)
        scraper.format_playlist_name = lambda _m: "T"
        scraper.scrape_playlist("https://open.spotify.com/playlist/abc", str(tmp_path))
        return scraper, sorted(p.name for p in (tmp_path / "T").glob("*.mp3"))

    def test_songs_are_saved_while_a_long_list_is_still_being_read(self, tmp_path):
        """Every song past 100 costs a request, so 500 songs took a minute to list."""
        waits, totals = [], []

        def listing(saved, scraper, on_total):
            for n in range(12):
                if n == 5:
                    waits.append(saved.wait(5))
                    totals.append(scraper._total_tracks)
                    on_total(480)
                if n == 6:
                    totals.append(scraper._total_tracks)
                yield self._make_track(f"id{n}", f"Song {n}")

        scraper, files = self._listing_run(tmp_path, listing)
        assert waits == [True]
        assert totals == [500, 480]  # an estimate, then Spotify's list, then what came of it
        assert scraper._total_tracks == len(files) == 12

    def test_a_long_list_is_read_as_fast_as_its_songs_are_saved(self, tmp_path):
        """Reading it all at once is what got long playlists throttled (#40)."""
        ahead = []

        def listing(_saved, scraper, _on_total):
            for n in range(160):
                ahead.append(n - scraper.counter)
                yield self._make_track(f"id{n}", f"Song {n}")

        _, files = self._listing_run(tmp_path, listing)
        assert len(files) == 160
        assert max(ahead[101:]) <= 20 + 4  # the queue, and the songs in progress

    def test_a_stop_while_the_list_is_read_keeps_what_is_saved(self, tmp_path):
        stop, closed = threading.Event(), []

        def listing(saved, _scraper, on_total):
            on_total(500)
            try:
                for n in range(500):
                    if n == 5:
                        saved.wait(5)
                        stop.set()
                    yield self._make_track(f"id{n}", f"Song {n}")
            finally:
                closed.append(n)

        scraper, files = self._listing_run(tmp_path, listing, cancel_event=stop)
        assert closed == [5]  # no request goes out after a stop
        assert 1 <= len(files) <= 5
        assert scraper._total_tracks == 500
        assert scraper.PlaylistCompleted.emit.call_args.args == ("Download cancelled",)

    def test_cancel_before_threading_exits_early(self, tmp_path):
        """Cancel set before worker pool starts prevents any downloads."""
        from sunnify_engine import MusicScraper

        cancel_event = threading.Event()
        scraper = MusicScraper(cancel_event=cancel_event)
        for sig in (
            "song_meta",
            "add_song_meta",
            "dlprogress_signal",
            "Resetprogress_signal",
            "PlaylistID",
            "song_Album",
            "PlaylistCompleted",
            "error_signal",
            "count_updated",
        ):
            setattr(scraper, sig, MagicMock())

        tracks = [self._make_track(f"id{i}", f"Song {i}") for i in range(10)]

        downloads = []
        scraper.download_track_audio = lambda _q, d, **_kw: (
            downloads.append(d),
            open(d, "wb").close(),
            d,
        )[2]
        mock_api = MagicMock()
        meta = MagicMock()
        meta.name = "T"
        meta.owner = "O"
        meta.cover_url = None
        meta.track_count = len(tracks)
        mock_api.get_playlist_metadata.return_value = meta

        def gen():
            yield from tracks

        mock_api.iter_playlist_tracks.return_value = gen()
        scraper.ensure_spotifydown_api = MagicMock(return_value=mock_api)
        scraper.format_playlist_name = lambda _m: "T"

        cancel_event.set()  # Cancel before call
        scraper.scrape_playlist("https://open.spotify.com/playlist/abc", str(tmp_path))
        # No downloads should have started
        assert len(downloads) == 0

    def test_existing_files_are_skipped_in_parallel_mode(self, tmp_path):
        """Already-downloaded tracks aren't re-downloaded when parallelism is on."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        for sig in (
            "song_meta",
            "add_song_meta",
            "dlprogress_signal",
            "Resetprogress_signal",
            "PlaylistID",
            "song_Album",
            "PlaylistCompleted",
            "error_signal",
            "count_updated",
        ):
            setattr(scraper, sig, MagicMock())

        playlist_folder = tmp_path / "T"
        playlist_folder.mkdir()

        tracks = [self._make_track(f"id{i}", f"Song {i}") for i in range(4)]
        # Pre-create files for tracks 0 and 2 (default include_track_number=False
        # keeps the historical `Title - Artist.mp3` shape)
        for i in (0, 2):
            (playlist_folder / f"Song {i} - Artist.mp3").touch()

        downloaded = []

        def fake_dl(q, d, **_kw):
            downloaded.append(d)
            open(d, "wb").close()
            return d

        scraper.download_track_audio = fake_dl
        mock_api = MagicMock()
        meta = MagicMock()
        meta.name = "T"
        meta.owner = "O"
        meta.cover_url = None
        meta.track_count = len(tracks)
        mock_api.get_playlist_metadata.return_value = meta
        mock_api.iter_playlist_tracks.return_value = iter(tracks)
        scraper.ensure_spotifydown_api = MagicMock(return_value=mock_api)
        scraper.format_playlist_name = lambda _m: "T"
        scraper.prepare_playlist_folder = lambda _base, _name: str(playlist_folder)

        scraper.scrape_playlist("https://open.spotify.com/playlist/abc", str(tmp_path))
        # Only tracks 1 and 3 should have triggered a download
        assert len(downloaded) == 2

    def test_state_resets_between_playlist_runs(self, tmp_path):
        """counter, _failed_tracks, and _in_flight_files clear on each scrape_playlist call.

        Audit fix H3: repeated use of the same MusicScraper must not carry
        stale counter or failure state.
        """
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        # Pre-populate with junk state as if a prior run left residue
        scraper.counter = 42
        scraper._failed_tracks = ["old_failure"]
        scraper._in_flight_files = {"/tmp/old_file.mp3"}

        for sig in (
            "song_meta",
            "add_song_meta",
            "dlprogress_signal",
            "Resetprogress_signal",
            "PlaylistID",
            "song_Album",
            "PlaylistCompleted",
            "error_signal",
            "count_updated",
        ):
            setattr(scraper, sig, MagicMock())

        tracks = [self._make_track("id1", "Song A")]
        scraper.download_track_audio = lambda _q, d, **_kw: open(d, "wb").close() or d
        mock_api = MagicMock()
        meta = MagicMock()
        meta.name = "T"
        meta.owner = "O"
        meta.cover_url = None
        meta.track_count = len(tracks)
        mock_api.get_playlist_metadata.return_value = meta
        mock_api.iter_playlist_tracks.return_value = iter(tracks)
        scraper.ensure_spotifydown_api = MagicMock(return_value=mock_api)
        scraper.format_playlist_name = lambda _m: "T"

        scraper.scrape_playlist("https://open.spotify.com/playlist/abc", str(tmp_path))

        # Stale state must be gone; counter reflects only this run
        assert scraper.counter == 1
        assert "old_failure" not in scraper._failed_tracks
        assert "/tmp/old_file.mp3" not in scraper._in_flight_files

    def test_filename_collision_produces_unique_files(self, tmp_path):
        """Two tracks that sanitize to the same filename get unique paths.

        Audit fix M1: parallel downloads can't TOCTOU-race into the same file.
        """
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        for sig in (
            "song_meta",
            "add_song_meta",
            "dlprogress_signal",
            "Resetprogress_signal",
            "PlaylistID",
            "song_Album",
            "PlaylistCompleted",
            "error_signal",
            "count_updated",
        ):
            setattr(scraper, sig, MagicMock())

        # Simulate concurrent claim: first worker holds the filename, second
        # must get a suffixed path.
        playlist_folder = tmp_path / "T"
        playlist_folder.mkdir()

        tracks = [
            self._make_track("id_a", "Song", "Artist"),
            self._make_track("id_b", "Song", "Artist"),
        ]

        claimed_paths = []

        def slow_download(query, dest, **_kw):
            # Both workers hit this. Record which path each one claimed, then
            # create the file.
            claimed_paths.append(dest)
            open(dest, "wb").close()
            return dest

        scraper.download_track_audio = slow_download
        mock_api = MagicMock()
        meta = MagicMock()
        meta.name = "T"
        meta.owner = "O"
        meta.cover_url = None
        meta.track_count = len(tracks)
        mock_api.get_playlist_metadata.return_value = meta
        mock_api.iter_playlist_tracks.return_value = iter(tracks)
        scraper.ensure_spotifydown_api = MagicMock(return_value=mock_api)
        scraper.format_playlist_name = lambda _m: "T"
        scraper.prepare_playlist_folder = lambda _base, _name: str(playlist_folder)

        scraper._total_tracks = 2

        # Pre-claim the filename as if worker A got there first.
        # Default include_track_number=False, so filenames keep the
        # historical `Title - Artist.mp3` shape.
        base_name = "Song - Artist.mp3"
        base_path = os.path.join(str(playlist_folder), base_name)
        with scraper._filename_lock:
            scraper._in_flight_files.add(base_path.casefold())

        # Worker B arrives - should get a suffixed filename
        scraper._download_one_track(tracks[1], str(playlist_folder), None)

        assert len(claimed_paths) == 1
        claimed = claimed_paths[0]
        assert claimed != base_path
        assert "[id_b]" in claimed

    def test_parallel_mode_emits_song_meta_per_track(self, tmp_path):
        """In parallel mode, song_meta IS emitted per track.

        Previously suppressed to avoid label flicker, but an empty Song
        Information panel looked like a bug. Now the label races between
        workers and shows whichever track most recently started, which is
        fine. add_song_meta still fires for ID3 tag writing.
        """
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        for sig in (
            "song_meta",
            "add_song_meta",
            "dlprogress_signal",
            "Resetprogress_signal",
            "PlaylistID",
            "song_Album",
            "PlaylistCompleted",
            "error_signal",
            "count_updated",
        ):
            setattr(scraper, sig, MagicMock())

        tracks = [self._make_track(f"id{i}", f"Song {i}") for i in range(4)]
        scraper.download_track_audio = lambda _q, d, **_kw: open(d, "wb").close() or d

        mock_api = MagicMock()
        meta = MagicMock()
        meta.name = "T"
        meta.owner = "O"
        meta.cover_url = None
        meta.track_count = len(tracks)
        mock_api.get_playlist_metadata.return_value = meta
        mock_api.iter_playlist_tracks.return_value = iter(tracks)
        scraper.ensure_spotifydown_api = MagicMock(return_value=mock_api)
        scraper.format_playlist_name = lambda _m: "T"

        scraper.scrape_playlist("https://open.spotify.com/playlist/abc", str(tmp_path))

        # 4 tracks >= 3 threshold, parallel mode. song_meta now emits per
        # track so the preview panel reflects active work. add_song_meta
        # still fires per track for ID3 tag writing.
        assert scraper.song_meta.emit.call_count == 4
        assert scraper.add_song_meta.emit.call_count == 4

    def test_parallel_mode_aggregate_progress_emits(self, tmp_path):
        """In parallel mode, dlprogress emits aggregate completion, not per-byte.

        Audit fix H1: progress bar can't jitter because we emit counter/total
        once per completion instead of per-worker per-byte.
        """
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        for sig in (
            "song_meta",
            "add_song_meta",
            "dlprogress_signal",
            "Resetprogress_signal",
            "PlaylistID",
            "song_Album",
            "PlaylistCompleted",
            "error_signal",
            "count_updated",
        ):
            setattr(scraper, sig, MagicMock())

        tracks = [self._make_track(f"id{i}", f"Song {i}") for i in range(4)]
        scraper.download_track_audio = lambda _q, d, **_kw: open(d, "wb").close() or d

        mock_api = MagicMock()
        meta = MagicMock()
        meta.name = "T"
        meta.owner = "O"
        meta.cover_url = None
        meta.track_count = len(tracks)
        mock_api.get_playlist_metadata.return_value = meta
        mock_api.iter_playlist_tracks.return_value = iter(tracks)
        scraper.ensure_spotifydown_api = MagicMock(return_value=mock_api)
        scraper.format_playlist_name = lambda _m: "T"

        scraper.scrape_playlist("https://open.spotify.com/playlist/abc", str(tmp_path))

        # Each completion should emit exactly one aggregate progress value.
        # Monotonically non-decreasing. Last value should be 100.
        emitted_values = [c.args[0] for c in scraper.dlprogress_signal.emit.call_args_list]
        assert len(emitted_values) == 4  # one per track
        assert emitted_values == sorted(emitted_values)  # monotonic
        assert emitted_values[-1] == 100


class TestCoverEnrichment:
    """Tests for per-track cover art enrichment (fixes #31).

    Playlist embed trackList does not include per-track cover urls; without
    enrichment every track would fall back to default_cover_url (the playlist
    cover) and end up with the same artwork. These tests lock in that the
    worker calls get_track when cover_url is missing, uses the enriched
    release_date too, and falls back gracefully on enrichment failure.
    """

    def _track(self, tid="id1", cover=None, release_date=None):
        from spotifydown_api import TrackInfo

        return TrackInfo(
            id=tid,
            title="Song",
            artists="Artist",
            album=None,
            release_date=release_date,
            cover_url=cover,
            duration_ms=None,
            preview_url=None,
            raw={},
        )

    def _stub_scraper_signals(self, scraper):
        for sig in (
            "song_meta",
            "add_song_meta",
            "dlprogress_signal",
            "Resetprogress_signal",
            "PlaylistID",
            "song_Album",
            "PlaylistCompleted",
            "error_signal",
            "count_updated",
        ):
            setattr(scraper, sig, MagicMock())

    def test_missing_cover_triggers_enrichment(self, tmp_path):
        """Track with cover_url=None causes a get_track call for the real cover."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        self._stub_scraper_signals(scraper)
        scraper.download_track_audio = lambda _q, d, **_kw: open(d, "wb").close() or d

        mock_api = MagicMock()
        enriched = self._track(cover="https://real/cover.jpg", release_date="2024-06-01")
        mock_api.get_track.return_value = enriched
        scraper.spotifydown_api = mock_api

        captured = []
        scraper.add_song_meta.emit.side_effect = lambda meta: captured.append(meta)

        scraper._download_one_track(
            self._track(cover=None), str(tmp_path), "fallback-playlist-cover"
        )
        assert captured[0]["cover"] == "https://real/cover.jpg"
        assert captured[0]["releaseDate"] == "2024-06-01"
        mock_api.get_track.assert_called_once_with("id1")

    def test_complete_track_skips_enrichment(self, tmp_path):
        """A track that already carries everything the tags need does not
        trigger a second network call. Cover alone is no longer enough: the
        playlist feeds also omit album, which is what #104 was."""
        from spotifydown_api import TrackInfo
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        self._stub_scraper_signals(scraper)
        scraper.download_track_audio = lambda _q, d, **_kw: open(d, "wb").close() or d

        mock_api = MagicMock()
        scraper.spotifydown_api = mock_api

        complete = TrackInfo(
            id="id1",
            title="Song",
            artists="Artist",
            album="Album",
            release_date="2024-06-01",
            cover_url="https://already/present.jpg",
            duration_ms=None,
            preview_url=None,
            raw={},
        )
        scraper._download_one_track(complete, str(tmp_path), "fallback")
        mock_api.get_track.assert_not_called()

    def test_missing_album_triggers_enrichment(self, tmp_path):
        """#104: playlist feeds return album=None for every track, so a cover
        on its own must not short-circuit the fetch that carries the album."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        self._stub_scraper_signals(scraper)
        scraper.download_track_audio = lambda _q, d, **_kw: open(d, "wb").close() or d

        mock_api = MagicMock()
        enriched = self._track(cover="https://real/cover.jpg", release_date="2024-06-01")
        enriched.album = "Real Album"
        mock_api.get_track.return_value = enriched
        scraper.spotifydown_api = mock_api

        captured = []
        scraper.add_song_meta.emit.side_effect = lambda meta: captured.append(meta)

        scraper._download_one_track(
            self._track(cover="https://already/present.jpg"), str(tmp_path), "fallback"
        )
        mock_api.get_track.assert_called_once_with("id1")
        assert captured[0]["album"] == "Real Album"

    def test_enrichment_failure_falls_back_to_playlist_cover(self, tmp_path):
        """If get_track raises, the worker silently falls back to default_cover_url."""
        from spotifydown_api import SpotifyDownAPIError
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        self._stub_scraper_signals(scraper)
        scraper.download_track_audio = lambda _q, d, **_kw: open(d, "wb").close() or d

        mock_api = MagicMock()
        mock_api.get_track.side_effect = SpotifyDownAPIError("offline")
        scraper.spotifydown_api = mock_api

        captured = []
        scraper.add_song_meta.emit.side_effect = lambda meta: captured.append(meta)

        scraper._download_one_track(
            self._track(cover=None), str(tmp_path), "playlist-cover-fallback"
        )
        assert captured[0]["cover"] == "playlist-cover-fallback"

    def test_no_enrichment_when_cancelled(self, tmp_path):
        """Cancel set before worker runs skips enrichment + download entirely."""
        from sunnify_engine import MusicScraper

        cancel = threading.Event()
        scraper = MusicScraper(cancel_event=cancel)
        self._stub_scraper_signals(scraper)
        scraper.download_track_audio = MagicMock()

        mock_api = MagicMock()
        scraper.spotifydown_api = mock_api

        cancel.set()
        result = scraper._download_one_track(self._track(cover=None), str(tmp_path), "fallback")
        assert result is None
        mock_api.get_track.assert_not_called()
        scraper.download_track_audio.assert_not_called()

    def test_enrichment_preserves_existing_release_date(self, tmp_path):
        """If the track already has release_date, enrichment shouldn't clobber it."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        self._stub_scraper_signals(scraper)
        scraper.download_track_audio = lambda _q, d, **_kw: open(d, "wb").close() or d

        mock_api = MagicMock()
        enriched = self._track(cover="https://real/cover.jpg", release_date="2020-01-01")
        mock_api.get_track.return_value = enriched
        scraper.spotifydown_api = mock_api

        captured = []
        scraper.add_song_meta.emit.side_effect = lambda meta: captured.append(meta)

        original = self._track(cover=None, release_date="2024-12-31")
        scraper._download_one_track(original, str(tmp_path), "fallback")
        assert captured[0]["releaseDate"] == "2024-12-31"


class TestTrackNumberMetadata:
    """Tests that track_num flows into song_meta and gets written to ID3."""

    def _track(self, tid="t1"):
        from spotifydown_api import TrackInfo

        return TrackInfo(
            id=tid,
            title="Title",
            artists="Artist",
            album="Album",
            release_date="2024-01-01",
            cover_url="https://x/y.jpg",
            duration_ms=None,
            preview_url=None,
            raw={},
        )

    def test_track_num_in_song_meta(self, tmp_path):
        """_download_one_track threads track_num into the emitted song_meta."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        for sig in (
            "song_meta",
            "add_song_meta",
            "dlprogress_signal",
            "Resetprogress_signal",
            "PlaylistID",
            "song_Album",
            "PlaylistCompleted",
            "error_signal",
            "count_updated",
        ):
            setattr(scraper, sig, MagicMock())
        scraper.download_track_audio = lambda _q, d, **_kw: open(d, "wb").close() or d

        captured = []
        scraper.add_song_meta.emit.side_effect = lambda meta: captured.append(meta)

        scraper._download_one_track(self._track(), str(tmp_path), "", track_num=7)
        assert captured[0]["trackNumber"] == 7

    def test_write_tags_writes_tracknumber(self, tmp_path, mocker):
        """write_tags writes trackNumber to ID3 when present."""
        from sunnify_engine import write_tags

        # Mock EasyID3/ID3 so we can inspect what was written without a real mp3
        mock_easy = mocker.MagicMock()
        mocker.patch("sunnify_engine.EasyID3", return_value=mock_easy)
        mocker.patch(
            "sunnify_engine.requests.get",
            return_value=mocker.MagicMock(status_code=200, content=b""),
        )

        tags = {
            "title": "T",
            "artists": "A",
            "album": "Al",
            "releaseDate": "2024-05-01",
            "trackNumber": 5,
            "cover": "",
        }
        assert write_tags(tags, str(tmp_path / "fake.mp3")) == "Tags added successfully"
        mock_easy.__setitem__.assert_any_call("tracknumber", "5")

    def test_write_tags_skips_tracknumber_when_zero(self, tmp_path, mocker):
        """trackNumber=0 (unset) should not write a tag."""
        from sunnify_engine import write_tags

        mock_easy = mocker.MagicMock()
        mocker.patch("sunnify_engine.EasyID3", return_value=mock_easy)
        mocker.patch(
            "sunnify_engine.requests.get",
            return_value=mocker.MagicMock(status_code=200, content=b""),
        )

        tags = {
            "title": "T",
            "artists": "A",
            "album": "",
            "releaseDate": "",
            "trackNumber": 0,
            "cover": "",
        }
        assert write_tags(tags, str(tmp_path / "fake.mp3")) == "Tags added successfully"
        # Confirm tracknumber was NOT written
        calls = [c for c in mock_easy.__setitem__.call_args_list if c.args[0] == "tracknumber"]
        assert len(calls) == 0


class TestTrackNumberInFilename:
    """Tests for the include_track_number filename-prefix option.

    Filename order must match playlist order in file managers (which sort
    alphabetically). Zero-padding (`01.` not `1.`) is what makes that work
    past nine tracks, so both the primary and the collision-guard paths
    pad consistently.
    """

    def _track(self, tid="t1"):
        from spotifydown_api import TrackInfo

        return TrackInfo(
            id=tid,
            title="Title",
            artists="Artist",
            album="Album",
            release_date="2024-01-01",
            cover_url=None,
            duration_ms=None,
            preview_url=None,
            raw={},
        )

    def _stub(self, scraper):
        for sig in (
            "song_meta",
            "add_song_meta",
            "dlprogress_signal",
            "Resetprogress_signal",
            "PlaylistID",
            "song_Album",
            "PlaylistCompleted",
            "error_signal",
            "count_updated",
        ):
            setattr(scraper, sig, MagicMock())

    def test_default_off_keeps_legacy_filename(self, tmp_path):
        """Default is opt-out: `Title - Artist.mp3`, same as before this feature."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        assert scraper.include_track_number is False
        self._stub(scraper)
        captured = []
        scraper.download_track_audio = lambda _q, d, **_kw: (
            (
                captured.append(d),
                open(d, "wb").close(),
            )
            and d
        )

        scraper._download_one_track(self._track(), str(tmp_path), "", track_num=3)
        assert captured[0].endswith("Title - Artist.mp3")
        assert "03." not in os.path.basename(captured[0])

    def test_enabled_writes_padded_prefix(self, tmp_path):
        """When the user opts in, filenames get the zero-padded `NN. ` prefix."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper(include_track_number=True)
        self._stub(scraper)
        captured = []
        scraper.download_track_audio = lambda _q, d, **_kw: (
            (
                captured.append(d),
                open(d, "wb").close(),
            )
            and d
        )

        scraper._download_one_track(self._track(), str(tmp_path), "", track_num=3)
        assert captured[0].endswith("03. Title - Artist.mp3")

    def test_uses_track_position_over_enumerate_idx(self, tmp_path):
        """Regression for #51 - the scrape_playlist loop must use
        track.position (the canonical playlist position) over enumerate
        idx (the yield order). On >100-track playlists those diverge
        because spclient yields in HTTP-completion order; the bug was
        that filenames numbered 101+ matched yield-order not playlist
        order, so a file named '113. ON FIRE.mp3' was actually playlist
        position 112.
        """
        from spotifydown_api import TrackInfo
        from sunnify_engine import MusicScraper

        # Simulate a 4-track yield where positions don't match enumerate
        # idx: yield-1 has position 4, yield-2 has position 1, etc.
        def trk(tid, position):
            return TrackInfo(
                id=tid,
                title=f"T{tid}",
                artists="A",
                album=None,
                release_date=None,
                cover_url=None,
                duration_ms=None,
                preview_url=None,
                raw={},
                position=position,
            )

        # Yield order != playlist order (the bug shape on >100 tracks).
        yielded_tracks = [
            trk("d", 4),
            trk("a", 1),
            trk("c", 3),
            trk("b", 2),
        ]

        scraper = MusicScraper(include_track_number=True)
        self._stub(scraper)
        captured = []
        scraper.download_track_audio = lambda _q, d, **_kw: (
            (
                captured.append(d),
                open(d, "wb").close(),
            )
            and d
        )

        mock_api = MagicMock()
        meta = MagicMock()
        meta.name = "PL"
        meta.owner = "O"
        meta.cover_url = None
        meta.track_count = 4
        mock_api.get_playlist_metadata.return_value = meta
        mock_api.iter_playlist_tracks.return_value = iter(yielded_tracks)
        scraper.ensure_spotifydown_api = MagicMock(return_value=mock_api)
        scraper.format_playlist_name = lambda _m: "PL"
        scraper.MAX_WORKERS = 1  # keeps the calls in listing order
        scraper.prepare_playlist_folder = lambda _b, _n: str(tmp_path)

        scraper.scrape_playlist("https://open.spotify.com/playlist/abc", str(tmp_path))

        names = sorted(os.path.basename(p) for p in captured)
        # Each file's NN prefix must equal its track's *position*, not its
        # yield index. So track 'a' (yielded second, position 1) -> 01.;
        # track 'b' (yielded fourth, position 2) -> 02.; etc.
        assert names == [
            "01. Ta - A.mp3",
            "02. Tb - A.mp3",
            "03. Tc - A.mp3",
            "04. Td - A.mp3",
        ]

    def test_falls_back_to_enumerate_when_position_is_none(self, tmp_path):
        """If a track has no position (e.g. albums, very small playlists
        where TrackInfo wasn't stamped), the loop falls back to enumerate
        idx so we don't regress the existing behaviour for those cases."""
        from spotifydown_api import TrackInfo
        from sunnify_engine import MusicScraper

        def trk(tid):
            return TrackInfo(
                id=tid,
                title=f"T{tid}",
                artists="A",
                album=None,
                release_date=None,
                cover_url=None,
                duration_ms=None,
                preview_url=None,
                raw={},
                # position deliberately left as None
            )

        yielded = [trk("x"), trk("y"), trk("z")]

        scraper = MusicScraper(include_track_number=True)
        self._stub(scraper)
        captured = []
        scraper.download_track_audio = lambda _q, d, **_kw: (
            (
                captured.append(d),
                open(d, "wb").close(),
            )
            and d
        )

        mock_api = MagicMock()
        meta = MagicMock()
        meta.name = "PL"
        meta.owner = "O"
        meta.cover_url = None
        meta.track_count = 3
        mock_api.get_playlist_metadata.return_value = meta
        mock_api.iter_playlist_tracks.return_value = iter(yielded)
        scraper.ensure_spotifydown_api = MagicMock(return_value=mock_api)
        scraper.format_playlist_name = lambda _m: "PL"
        scraper.MAX_WORKERS = 1
        scraper.prepare_playlist_folder = lambda _b, _n: str(tmp_path)

        scraper.scrape_playlist("https://open.spotify.com/playlist/abc", str(tmp_path))

        names = sorted(os.path.basename(p) for p in captured)
        # No track.position -> filename prefix equals enumerate idx.
        assert names == ["01. Tx - A.mp3", "02. Ty - A.mp3", "03. Tz - A.mp3"]

    def test_collision_path_pads_consistently(self, tmp_path):
        """When a name collides, the `[id]` suffix variant must also be `NN. `-padded.

        Without this, the same playlist mixes `03. Foo - Bar.mp3` with
        `3. Foo - Bar [id].mp3`, which sorts wrong and looks broken.
        """
        from sunnify_engine import MusicScraper

        scraper = MusicScraper(include_track_number=True)
        self._stub(scraper)
        # Pretend the primary name is already claimed by a sibling worker
        primary = str(tmp_path / "03. Title - Artist.mp3")
        scraper._in_flight_files.add(primary.casefold())
        captured = []
        scraper.download_track_audio = lambda _q, d, **_kw: (
            (
                captured.append(d),
                open(d, "wb").close(),
            )
            and d
        )

        scraper._download_one_track(self._track(tid="abc"), str(tmp_path), "", track_num=3)
        assert captured[0].endswith("03. Title - Artist [abc].mp3")

    def test_non_bool_config_falls_back_to_default(self):
        """Bool validation in load_config must reject non-bool values (defensive)."""
        from sunnify_engine import load_config

        # We can't easily exercise the file path here, but the validation
        # branch itself is small enough to exercise via construction:
        scraper_cls_args = ["yes", "no", 1, 0, "true", None]
        from sunnify_engine import MusicScraper

        for v in scraper_cls_args:
            s = MusicScraper(include_track_number=v)
            assert isinstance(s.include_track_number, bool)
        # And load_config returns a defaults dict; sanity-check the bool key
        cfg = load_config()
        assert isinstance(cfg["include_track_number"], bool)


class TestArtistFirstInFilename:
    """Tests for the artist_first filename-order option (#77).

    The order swap happens AFTER sanitize_filename on both components, so
    the cross-platform filename guarantees (Windows reserved chars/device
    names, POSIX rules, NFC - see sanitize_filename's doc refs) hold for
    either order by construction. These tests pin the composed shapes.
    """

    def _track(self, tid="t1"):
        from spotifydown_api import TrackInfo

        return TrackInfo(
            id=tid,
            title="Title",
            artists="Artist",
            album="Album",
            release_date="2024-01-01",
            cover_url=None,
            duration_ms=None,
            preview_url=None,
            raw={},
        )

    def _stub(self, scraper):
        for sig in (
            "song_meta",
            "add_song_meta",
            "dlprogress_signal",
            "Resetprogress_signal",
            "PlaylistID",
            "song_Album",
            "PlaylistCompleted",
            "error_signal",
            "count_updated",
        ):
            setattr(scraper, sig, MagicMock())

    def _run(self, scraper, tmp_path, track_num=3):
        self._stub(scraper)
        captured = []
        scraper.download_track_audio = lambda _q, d, **_kw: (
            (
                captured.append(d),
                open(d, "wb").close(),
            )
            and d
        )
        scraper._download_one_track(self._track(), str(tmp_path), "", track_num=track_num)
        return captured

    def test_default_off_keeps_legacy_order(self, tmp_path):
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        assert scraper.artist_first is False
        captured = self._run(scraper, tmp_path)
        assert captured[0].endswith("Title - Artist.mp3")

    def test_enabled_swaps_order(self, tmp_path):
        from sunnify_engine import MusicScraper

        captured = self._run(MusicScraper(artist_first=True), tmp_path)
        assert captured[0].endswith("Artist - Title.mp3")

    def test_composes_with_track_number(self, tmp_path):
        """Both toggles on: the padded prefix stays first, then the swapped
        pair - '03. Artist - Title.mp3'."""
        from sunnify_engine import MusicScraper

        captured = self._run(MusicScraper(artist_first=True, include_track_number=True), tmp_path)
        assert os.path.basename(captured[0]) == "03. Artist - Title.mp3"

    def test_collision_suffix_keeps_swapped_order(self, tmp_path):
        """The collision-guard variant (same sanitized name in flight) must
        use the same order as the primary path."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper(artist_first=True)
        self._stub(scraper)
        captured = []
        scraper.download_track_audio = lambda _q, d, **_kw: (
            (
                captured.append(d),
                open(d, "wb").close(),
            )
            and d
        )
        # pre-claim the primary filename so the second call takes the
        # collision branch and suffixes the track id (claims are casefolded)
        scraper._in_flight_files.add(os.path.join(str(tmp_path), "Artist - Title.mp3").casefold())
        scraper._download_one_track(self._track(tid="xyz"), str(tmp_path), "", track_num=1)
        assert os.path.basename(captured[0]) == "Artist - Title [xyz].mp3"

    def test_cyrillic_title_survives_both_orders(self, tmp_path):
        """i18n + order swap together: non-Latin characters pass through
        sanitize_filename untouched in either position (#77)."""
        from spotifydown_api import TrackInfo
        from sunnify_engine import MusicScraper

        track = TrackInfo(
            id="k1",
            title="Группа крови",
            artists="Кино",
            album=None,
            release_date=None,
            cover_url=None,
            duration_ms=None,
            preview_url=None,
            raw={},
        )
        scraper = MusicScraper(artist_first=True)
        self._stub(scraper)
        captured = []
        scraper.download_track_audio = lambda _q, d, **_kw: (
            (
                captured.append(d),
                open(d, "wb").close(),
            )
            and d
        )
        scraper._download_one_track(track, str(tmp_path), "", track_num=1)
        assert os.path.basename(captured[0]) == "Кино - Группа крови.mp3"


class TestKeepAwake:
    """Windows 11 sleeps after 5 minutes without input, in the middle of a long playlist."""

    def test_windows_is_told_and_told_again_when_the_run_ends(self, monkeypatch):
        import ctypes

        import sunnify_engine as engine

        windll = MagicMock()
        monkeypatch.setattr(ctypes, "windll", windll, raising=False)
        monkeypatch.setattr(engine.sys, "platform", "win32")
        asked = windll.kernel32.SetThreadExecutionState
        with pytest.raises(RuntimeError), engine.keep_awake():
            asked.assert_called_once_with(0x80000001)
            raise RuntimeError("the run failed")
        asked.assert_called_with(0x80000000)

    def test_macos_holds_a_helper_for_as_long_as_the_run(self, monkeypatch):
        import sunnify_engine as engine

        helper = MagicMock()
        monkeypatch.setattr(engine.sys, "platform", "darwin")
        monkeypatch.setattr(engine.subprocess, "Popen", MagicMock(return_value=helper))
        with engine.keep_awake():
            helper.terminate.assert_not_called()
        helper.terminate.assert_called_once()

    @pytest.mark.parametrize("platform", ["darwin", "linux"])
    def test_a_run_does_not_depend_on_it(self, monkeypatch, platform):
        import sunnify_engine as engine

        monkeypatch.setattr(engine.sys, "platform", platform)
        monkeypatch.setattr(engine.subprocess, "Popen", MagicMock(side_effect=OSError("missing")))
        with engine.keep_awake():
            pass


class TestSampleRateOption:
    """Tests for the sample_rate setting (#80).

    The value rides yt-dlp's postprocessor_args under the "extractaudio"
    key (the "ffmpegextractaudio" spelling is silently ignored - verified
    empirically before wiring). opus never gets -ar because libopus
    outputs 48 kHz regardless.
    """

    def _captured_opts(self, scraper):
        """Drive download_track_audio far enough to capture the YoutubeDL
        ctor opts, then bail (no file is ever produced)."""
        import contextlib
        from unittest.mock import MagicMock, patch

        captured = []
        with (
            patch("sunnify_engine.get_ffmpeg_path", return_value="/usr/bin/true"),
            patch("sunnify_engine.YoutubeDL") as ydl,
        ):
            ydl.side_effect = lambda opts: (
                captured.append(opts)
                or MagicMock(
                    __enter__=MagicMock(return_value=MagicMock()),
                    __exit__=MagicMock(return_value=False),
                )
            )
            scraper._select_youtube_match = lambda *_a, **_k: "https://www.youtube.com/watch?v=x"
            with contextlib.suppress(RuntimeError):
                scraper.download_track_audio("ytsearch1:x", "/tmp/never-written.mp3")
        return captured

    # with ffmpeg's default output the reason of a failed conversion is "Conversion failed!"
    ERRORS_ONLY = ["-loglevel", "error"]

    @pytest.mark.parametrize(
        ("fmt", "rate", "args"),
        [
            ("mp3", "auto", []),
            ("wav", "44100", ["-ar", "44100"]),
            ("flac", "auto", ["-sample_fmt", "s16"]),  # ffmpeg picks 24 bit by itself
            ("flac", "44100", ["-sample_fmt", "s16", "-ar", "44100"]),
        ],
    )
    def test_converter_arguments_ride_the_extractaudio_key(self, fmt, rate, args):
        from sunnify_engine import MusicScraper

        opts = self._captured_opts(MusicScraper(audio_format=fmt, sample_rate=rate))
        assert opts[0]["postprocessor_args"] == {"extractaudio": self.ERRORS_ONLY + args}

    def test_opus_and_m4a_never_get_ar(self):
        """opus: libopus is 48 kHz-only. m4a: yt-dlp stream-copies aac
        sources and ffmpeg drops -ar under copy, so the option would only
        sometimes work - it's excluded instead."""
        from sunnify_engine import MusicScraper

        for fmt in ("opus", "m4a"):
            opts = self._captured_opts(MusicScraper(audio_format=fmt, sample_rate="44100"))
            assert opts[0]["postprocessor_args"] == {"extractaudio": self.ERRORS_ONLY}, fmt

    def test_invalid_rate_coerces_to_auto(self):
        from sunnify_engine import MusicScraper

        assert MusicScraper(sample_rate="22050").sample_rate == "auto"
        assert MusicScraper(sample_rate=None).sample_rate == "auto"


class TestTitleOnlyFilename:
    """Tests for the title_only filename option (#91): title-alone stems,
    interplay with the other naming settings, and the collision guards that
    keep same-title tracks safe (in-flight claims, sequential same-run
    collisions, cross-run collisions via manifest ownership, and
    case-folding filesystems)."""

    def _track(self, tid="t1", title="Title", artists="Artist"):
        from spotifydown_api import TrackInfo

        return TrackInfo(
            id=tid,
            title=title,
            artists=artists,
            album="Album",
            release_date="2024-01-01",
            cover_url=None,
            duration_ms=None,
            preview_url=None,
            raw={},
        )

    def _stub(self, scraper):
        for sig in (
            "song_meta",
            "add_song_meta",
            "dlprogress_signal",
            "Resetprogress_signal",
            "PlaylistID",
            "song_Album",
            "PlaylistCompleted",
            "error_signal",
            "count_updated",
        ):
            setattr(scraper, sig, MagicMock())

    def _run(self, scraper, tmp_path, track=None, track_num=3):
        self._stub(scraper)
        captured = []
        scraper.download_track_audio = lambda _q, d, **_kw: (
            (
                captured.append(d),
                open(d, "wb").close(),
            )
            and d
        )
        scraper._download_one_track(track or self._track(), str(tmp_path), "", track_num=track_num)
        return captured

    def test_title_alone(self, tmp_path):
        from sunnify_engine import MusicScraper

        captured = self._run(MusicScraper(title_only=True), tmp_path)
        assert os.path.basename(captured[0]) == "Title.mp3"

    def test_composes_with_track_number(self, tmp_path):
        from sunnify_engine import MusicScraper

        captured = self._run(MusicScraper(title_only=True, include_track_number=True), tmp_path)
        assert os.path.basename(captured[0]) == "03. Title.mp3"

    def test_overrides_artist_first(self, tmp_path):
        """Both on: title_only wins (the GUI greys artist_first out, but the
        config file can still hold both)."""
        from sunnify_engine import MusicScraper

        captured = self._run(MusicScraper(title_only=True, artist_first=True), tmp_path)
        assert os.path.basename(captured[0]) == "Title.mp3"

    def test_single_track_shape(self):
        from sunnify_engine import MusicScraper

        scraper = MusicScraper(title_only=True)
        assert scraper._compose_filename("Title", "Artist") == "Title.mp3"

    def test_empty_title_falls_back(self):
        """A title that sanitizes to nothing must not yield '.mp3'."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper(title_only=True)
        assert scraper._compose_filename("", "Artist") == "Artist.mp3"
        assert scraper._compose_filename("", "") == "track.mp3"

    def test_unicode_title_survives(self):
        from sunnify_engine import MusicScraper

        scraper = MusicScraper(title_only=True)
        assert scraper._compose_filename("Группа крови", "Кино") == "Группа крови.mp3"

    def test_inflight_collision_suffixes(self, tmp_path):
        from sunnify_engine import MusicScraper

        scraper = MusicScraper(title_only=True)
        scraper._in_flight_files.add(os.path.join(str(tmp_path), "Title.mp3").casefold())
        captured = self._run(scraper, tmp_path, track=self._track("t2"))
        assert os.path.basename(captured[0]) == "Title [t2].mp3"

    def test_the_id_survives_a_title_too_long_for_a_file_name(self):
        from sunnify_engine import MusicScraper, cap_filename

        name = MusicScraper()._compose_filename("夜" * 100, "Artist", disambig="i" * 22)
        assert cap_filename(name) == name
        assert name.endswith(f" [{'i' * 22}].mp3")

    def test_inflight_collision_is_case_insensitive(self, tmp_path):
        """'Home' and 'home' are distinct strings but the same file on
        macOS/Windows filesystems; the claim must fold case."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper(title_only=True)
        scraper._in_flight_files.add(os.path.join(str(tmp_path), "home.mp3").casefold())
        captured = self._run(scraper, tmp_path, track=self._track("t2", title="Home"))
        assert os.path.basename(captured[0]) == "Home [t2].mp3"

    def test_sequential_same_run_collision(self, tmp_path):
        """Track A finishes before same-titled track B starts (sequential, not
        parallel): B must suffix, not mistake A's file for its own resume hit."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper(title_only=True)
        scraper._load_manifest(str(tmp_path))
        first = self._run(scraper, tmp_path, track=self._track("tA", "Home", "ArtistA"))
        assert os.path.basename(first[0]) == "Home.mp3"
        second = self._run(scraper, tmp_path, track=self._track("tB", "Home", "ArtistB"))
        assert os.path.basename(second[0]) == "Home [tB].mp3"

    def test_cross_run_collision_via_manifest(self, tmp_path):
        """A later run downloading a different same-titled track must suffix
        instead of skipping against the first track's file."""
        from sunnify_engine import MusicScraper

        run1 = MusicScraper(title_only=True)
        run1._load_manifest(str(tmp_path))
        self._run(run1, tmp_path, track=self._track("tA", "Home", "ArtistA"))

        run2 = MusicScraper(title_only=True)
        done = run2._load_manifest(str(tmp_path))
        assert "tA" in done
        captured = self._run(run2, tmp_path, track=self._track("tB", "Home", "ArtistB"))
        assert os.path.basename(captured[0]) == "Home [tB].mp3"

    def test_a_single_song_does_not_pass_for_another_with_its_title(self, tmp_path):
        """It read "Track already exists!" and wrote its tags over the other song's."""
        from sunnify_engine import MusicScraper

        saved = []

        def single(tid, artist):
            scraper = MusicScraper(title_only=True)
            api = MagicMock()
            api.get_track.return_value = self._track(tid, "Home", artist)
            scraper.ensure_spotifydown_api = lambda: api

            def download(_query, dest, **_k):
                Path(dest).write_bytes(artist.encode())
                saved.append(os.path.basename(dest))
                return dest

            scraper.download_track_audio = download
            scraper.scrape_track(f"https://open.spotify.com/track/{tid}", str(tmp_path))

        one, two = "a" * 22, "b" * 22
        for tid, artist in ((one, "ArtistA"), (two, "ArtistB"), (one, "ArtistA"), (two, "ArtistB")):
            single(tid, artist)
        assert saved == ["Home.mp3", f"Home [{two}].mp3"]
        assert (tmp_path / "Home.mp3").read_bytes() == b"ArtistA"

        (tmp_path / ".sunnify-manifest.jsonl").unlink()  # saved before single songs were recorded
        for tid, artist in ((one, "ArtistA"), (two, "ArtistB")):
            single(tid, artist)
        assert (tmp_path / "Home.mp3").read_bytes() == b"ArtistA"
        assert len(saved) == 2

    def test_cross_run_resume_hit_still_skips(self, tmp_path):
        """The same track re-downloaded is a resume hit, never a collision."""
        from sunnify_engine import MusicScraper

        run1 = MusicScraper(title_only=True)
        run1._load_manifest(str(tmp_path))
        self._run(run1, tmp_path, track=self._track("tA", "Home", "ArtistA"))

        run2 = MusicScraper(title_only=True)
        run2._load_manifest(str(tmp_path))
        captured = self._run(run2, tmp_path, track=self._track("tA", "Home", "ArtistA"))
        assert captured == []
        assert run2.add_song_meta.emit.called

    def test_crash_recovery_unmapped_file_still_skips(self, tmp_path):
        """File present but manifest lost (hard kill): stays a resume hit so
        recovery keeps skipping instead of re-downloading."""
        from sunnify_engine import MusicScraper

        scraper = MusicScraper(title_only=True)
        scraper._load_manifest(str(tmp_path))
        open(os.path.join(str(tmp_path), "Home.mp3"), "wb").close()
        captured = self._run(scraper, tmp_path, track=self._track("tX", "Home", "ArtistX"))
        assert captured == []


class TestRetryPlayerClients:
    """The retry client set and its staleness guard (v2.4.1).

    yt-dlp's own default client is refused on some videos from some networks, and
    this set is what saves those tracks. What must never happen is the set
    shrinking in silence, by a retired name or by names that all need something
    the app doesn't have.
    """

    def test_every_retry_client_is_one_ytdlp_still_ships(self):
        from yt_dlp.extractor.youtube._base import INNERTUBE_CLIENTS

        from sunnify_engine import _RETRY_CLIENTS, _retry_player_clients

        live = _retry_player_clients()
        assert live, "retry set must not be empty"
        assert set(live) == set(_RETRY_CLIENTS), "a retry client has been retired by yt-dlp"
        for name in live:
            assert name in INNERTUBE_CLIENTS

    def test_one_retry_client_needs_no_js_runtime_and_no_token(self):
        """Without cookies the app has neither. Every name in the set was still shipped
        while each of them needed one or the other, and the retry saved 1 video in 9."""
        from yt_dlp.extractor.youtube._base import INNERTUBE_CLIENTS

        from sunnify_engine import _retry_player_clients

        def unaided(client):
            tokens = client["GVS_PO_TOKEN_POLICY"].values()
            return not client["REQUIRE_JS_PLAYER"] and not any(t.required for t in tokens)

        assert any(unaided(INNERTUBE_CLIENTS[name]) for name in _retry_player_clients())

    def test_retired_clients_are_dropped_not_passed_through(self, monkeypatch):
        """Naming a client yt-dlp dropped is a hard extractor error, so a
        retired name must be filtered out rather than sent to yt-dlp."""
        import sunnify_engine as engine

        monkeypatch.setattr(engine, "_RETRY_CLIENTS", ("android", "definitely_retired_client"))
        live = engine._retry_player_clients()
        assert live == ("android",)

    def test_unreadable_client_table_keeps_the_known_names(self, monkeypatch):
        """If yt-dlp moves the table we cannot validate, but the names are
        still the best guess available - fall through rather than lose the
        retry path entirely."""
        import builtins

        import sunnify_engine as engine

        real_import = builtins.__import__

        def boom(name, *args, **kwargs):
            if name == "yt_dlp.extractor.youtube._base":
                raise ImportError("moved")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", boom)
        assert engine._retry_player_clients() == engine._RETRY_CLIENTS

    def test_empty_retry_set_falls_back_to_ytdlp_defaults(self, monkeypatch):
        """Everything retired means no client override at all, so yt-dlp
        uses its own maintained defaults instead of erroring."""
        import sunnify_engine as engine

        monkeypatch.setattr(engine, "_retry_player_clients", lambda: ())
        scraper = engine.MusicScraper()
        captured = []

        class FakeYDL:
            def __init__(self, opts):
                captured.append(opts)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def extract_info(self, *a, **k):
                return None

        monkeypatch.setattr(engine, "YoutubeDL", FakeYDL)
        monkeypatch.setattr(scraper, "_select_youtube_match", lambda *_a, **_k: "https://y/x")
        monkeypatch.setattr(engine, "get_ffmpeg_path", lambda: "/usr/bin/ffmpeg")
        with contextlib.suppress(Exception):
            scraper.download_track_audio("q", "/tmp/never-written.mp3")
        assert captured, "expected at least one yt-dlp invocation"
        assert not any("extractor_args" in o for o in captured)

    def test_retry_attempt_passes_the_client_set_through(self, monkeypatch):
        import sunnify_engine as engine

        scraper = engine.MusicScraper()
        captured = []

        class FakeYDL:
            def __init__(self, opts):
                captured.append(opts)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def extract_info(self, *a, **k):
                return None

        monkeypatch.setattr(engine, "YoutubeDL", FakeYDL)
        monkeypatch.setattr(scraper, "_select_youtube_match", lambda *_a, **_k: "https://y/x")
        monkeypatch.setattr(engine, "get_ffmpeg_path", lambda: "/usr/bin/ffmpeg")
        with contextlib.suppress(Exception):
            scraper.download_track_audio("q", "/tmp/never-written.mp3")
        retry = [o for o in captured if "extractor_args" in o]
        assert retry, "expected a retry attempt carrying the client set"
        assert retry[0]["extractor_args"]["youtube"]["player_client"] == list(
            engine._retry_player_clients()
        )


class TestSingleTrackFailureAccounting:
    """A failed single-track download has to count as a failure (v2.4.1).

    scrape_track reported the error to the UI but never recorded it, so the
    CLI's run_summary said "failed: 0" and exited 0 with no audio on disk -
    the same class of untrue machine-readable output fixed for playlists in
    2.2.1, still live on the single-track path.
    """

    def _scraper(self):
        from sunnify_engine import MusicScraper

        s = MusicScraper()
        for sig in (
            "song_meta",
            "add_song_meta",
            "dlprogress_signal",
            "Resetprogress_signal",
            "PlaylistID",
            "song_Album",
            "PlaylistCompleted",
            "error_signal",
            "count_updated",
        ):
            setattr(s, sig, MagicMock())
        from spotifydown_api import TrackInfo

        api = MagicMock()
        api.get_track.return_value = TrackInfo(
            id="t1",
            title="T",
            artists="A",
            album="Al",
            release_date="2024-01-01",
            cover_url=None,
            duration_ms=1000,
            preview_url=None,
            raw={},
        )
        s.ensure_spotifydown_api = lambda: api
        s.spotifydown_api = api
        return s

    URL = "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC"

    def test_raising_download_is_recorded(self, tmp_path):
        s = self._scraper()

        def boom(*_a, **_k):
            raise RuntimeError("no playable audio source found on YouTube for this track")

        s.download_track_audio = boom
        s.scrape_track(self.URL, str(tmp_path))
        assert s._failed_tracks == ["T"]
        # the cli prints this; it named the song and never said why
        s.error_signal.emit.assert_called_once_with("'T' not found on YouTube")

    def test_silent_no_file_is_recorded(self, tmp_path):
        """yt-dlp can report success and write nothing; that is still a
        failure, not a success with no file."""
        s = self._scraper()
        s.download_track_audio = lambda *_a, **_k: None
        s.scrape_track(self.URL, str(tmp_path))
        assert s._failed_tracks == ["T"]

    def test_single_track_goes_through_the_title_and_artist_gate(self, tmp_path):
        """Without these the selector takes its legacy path, YouTube's top hit
        whatever it is titled, which playlist tracks left behind for #52."""
        s = self._scraper()
        seen = {}

        def capture(*_a, **kwargs):
            seen.update(kwargs)

        s.download_track_audio = capture
        s.scrape_track(self.URL, str(tmp_path))
        assert seen["expected_title"] == "T"
        assert seen["expected_artists"] == "A"

    def test_successful_download_records_nothing(self, tmp_path):
        s = self._scraper()
        landed = tmp_path / "T - A.mp3"

        def ok(*_a, **_k):
            landed.write_bytes(b"audio")
            return str(landed)

        s.download_track_audio = ok
        s.scrape_track(self.URL, str(tmp_path))
        assert s._failed_tracks == []


class TestNetworkBlockNotice:
    """YouTube's bot gate hits every track at once, so it gets said once,
    in words, instead of N generic per-track failures (v2.4.1)."""

    def _scraper(self):
        from sunnify_engine import MusicScraper

        s = MusicScraper()
        s.error_signal = MagicMock()
        return s

    # verbatim from the log attached to issue #95
    BLOCKED = (
        "ERROR: [youtube] k-OpYrXrfAY: Sign in to confirm you’re not a bot. "
        "Use --cookies-from-browser or --cookies for the authentication."
    )

    def test_notice_fires_once_however_many_tracks_fail(self):
        s = self._scraper()
        for _ in range(25):
            s._note_if_network_blocked(self.BLOCKED)
        assert s.error_signal.emit.call_count == 1
        assert "isn't a bot" in s.error_signal.emit.call_args[0][0]

    def test_unrelated_failures_do_not_trip_it(self):
        s = self._scraper()
        s._note_if_network_blocked(
            "ERROR: unable to download video data: HTTP Error 403: Forbidden"
        )
        s._note_if_network_blocked("ERROR: Video unavailable")
        s._note_if_network_blocked("")
        assert s.error_signal.emit.call_count == 0
        assert s._network_blocked is False

    def test_per_track_message_names_the_cause(self):
        s = self._scraper()
        msg = s._get_user_friendly_error(RuntimeError(self.BLOCKED), "Drugs")
        assert "YouTube blocked this network" in msg and "Drugs" in msg

    AGE_GATE = (
        "ERROR: [youtube] k-OpYrXrfAY: Sign in to confirm your age. "
        "This video may be inappropriate for some users."
    )

    def _download(self, tmp_path, attempts):
        """Drive download_track_audio over one upload: each attempt reports its
        reason from `attempts`, or saves the file where that is None."""
        s = self._scraper()
        destination = tmp_path / "Drugs - Artist.mp3"
        script = iter(attempts)

        @contextlib.contextmanager
        def youtube(opts):
            ydl = MagicMock()

            def extract(_url, download=False):
                reason = next(script)
                if reason is None:
                    return _finish(opts)
                opts["logger"].error(reason)

            ydl.extract_info.side_effect = extract
            yield ydl

        s._youtube = youtube
        s._select_youtube_match = lambda *_a, exclude=(), **_k: (
            None if exclude else "https://www.youtube.com/watch?v=k-OpYrXrfAY"
        )
        with patch("sunnify_engine.get_ffmpeg_path", return_value="/usr/bin"):
            try:
                return s, s.download_track_audio("ytsearch1:Drugs Artist audio", str(destination))
            except RuntimeError as exc:
                return s, s._get_user_friendly_error(exc, "Drugs")

    def test_a_track_the_bot_check_refused_says_so(self, tmp_path):
        """The download loop raised one generic error for every cause, so the
        failed list read "not found on YouTube" for a track YouTube had refused."""
        s, said = self._download(tmp_path, [self.BLOCKED] * 4)
        assert said == "YouTube blocked this network - 'Drugs' skipped"
        assert s._network_blocked is True
        assert s.error_signal.emit.call_count == 1

    def test_a_bot_check_the_retry_clients_pass_is_not_announced(self, tmp_path):
        """The notice says downloads are being refused; a track that the second
        client set saved was not."""
        s, saved = self._download(tmp_path, [self.BLOCKED, None])
        assert saved.endswith("Drugs - Artist.mp3")
        assert s._network_blocked is False
        assert s.error_signal.emit.call_count == 0

    def test_an_age_gate_is_one_upload_not_the_network(self, tmp_path):
        s, said = self._download(tmp_path, [self.AGE_GATE] * 2)
        assert said == "'Drugs' is on YouTube but not saved: Sign in to confirm your age"
        assert s._network_blocked is False
        assert s.error_signal.emit.call_count == 0
        assert s._is_bot_check(self.BLOCKED) and not s._is_bot_check(self.AGE_GATE)

    # yt-dlp's sentence behind the reason YouTube sends with its captcha screen
    CAPTCHA = (
        "ERROR: [youtube] k-OpYrXrfAY: Video unavailable. YouTube is requiring a captcha "
        "challenge before playback"
    )

    def test_a_captcha_is_the_network_not_a_removed_upload(self, tmp_path):
        """It opens with "Video unavailable", so every song asked for three uploads and
        was called unavailable."""
        s, said = self._download(tmp_path, [self.CAPTCHA] * 2)
        assert said == "YouTube blocked this network - 'Drugs' skipped"
        assert s.error_signal.emit.call_count == 1
        assert not s._upload_is_gone(self.CAPTCHA)
        assert s._upload_is_gone("ERROR: [youtube] x: Video unavailable")

    @pytest.mark.parametrize(
        "reason, why",
        [
            (
                "ERROR: unable to download video data: HTTP Error 403: Forbidden",
                "unable to download video data: HTTP Error 403: Forbidden",
            ),
            (
                "ERROR: [youtube] k-OpYrXrfAY: Requested format is not available. "
                "Use --list-formats for a list of available formats",
                "Requested format is not available",
            ),
            (
                "ERROR: [youtube] k-OpYrXrfAY: Failed to extract any player response; please "
                "report this issue on  https://github.com/yt-dlp/yt-dlp/issues?q= ",
                "Failed to extract any player response",
            ),
            (
                "ERROR: \r[download] Got error: 200000 bytes read, 3800000 more expected",
                "Got error: 200000 bytes read, 3800000 more expected",
            ),
            (
                "ERROR: audio conversion failed: [out#0/wav @ 0x7f9a1c004b00] Error closing file: "
                "No space left on device",
                "audio conversion failed: Error closing file: No space left on device",
            ),
            (  # stopped before it said anything, so only its banner is left
                "ERROR: audio conversion failed:   libswresample   6.  1.100 /  6.  1.100",
                "audio conversion failed",
            ),
        ],
    )
    def test_a_match_that_was_not_saved_says_why(self, tmp_path, reason, why):
        """All of these read "not found on YouTube", for a song that had been found."""
        _s, said = self._download(tmp_path, [reason] * 6)
        assert said == f"'Drugs' is on YouTube but not saved: {why}"

    @pytest.mark.parametrize(
        "error, said",
        [
            (
                "ERROR: query page 1: Unable to download API page",
                "YouTube did not answer - 'Drugs' ",
            ),
            (None, "'Drugs' not found on YouTube"),
        ],
    )
    def test_a_search_without_an_answer_is_not_a_missing_song(self, error, said):
        """Offline, or where a school or an office blocks YouTube, every song read as missing."""
        s = self._scraper()

        @contextlib.contextmanager
        def youtube(opts):
            if error:
                opts["logger"].error(error)
            yield MagicMock(extract_info=lambda *_a, **_k: None)

        s._youtube = youtube
        with (
            patch("sunnify_engine.get_ffmpeg_path", return_value="/usr/bin"),
            pytest.raises(RuntimeError) as raised,
        ):
            s.download_track_audio("ytsearch1:Drugs Artist audio", "/tmp/never-written.mp3")
        assert s._get_user_friendly_error(raised.value, "Drugs").startswith(said)

    # the sentence yt-dlp builds around YouTube's "try again later"
    RATE_LIMITED = (
        "ERROR: [youtube] k-OpYrXrfAY: This content isn't available, try again later. The "
        "current session has been rate-limited by YouTube for up to an hour. It is recommended "
        "to use `-t sleep` to add a delay between video requests to avoid exceeding the rate "
        "limit."
    )

    def test_a_rate_limited_track_says_so_and_the_limit_is_said_once(self, tmp_path):
        """It read "not found on YouTube" for every track after the limit was reached."""
        s, said = self._download(tmp_path, [self.RATE_LIMITED] * 2)
        assert said == "YouTube rate limit - 'Drugs' skipped"
        assert s.error_signal.emit.call_count == 1
        notice = s.error_signal.emit.call_args[0][0]
        assert "rate-limited this session" in notice and "same folder" in notice
        s._note_rate_limited()
        assert s.error_signal.emit.call_count == 1

    def test_a_rate_limit_on_an_account_names_the_account(self, tmp_path):
        s = self._scraper()
        s.cookies_file = str(tmp_path / "cookies.txt")
        s._note_rate_limited()
        assert "the account your cookies belong to" in s.error_signal.emit.call_args[0][0]

    def test_a_rate_limit_the_retry_clients_pass_is_not_announced(self, tmp_path):
        s, saved = self._download(tmp_path, [self.RATE_LIMITED, None])
        assert saved.endswith("Drugs - Artist.mp3")
        assert s.error_signal.emit.call_count == 0

    @pytest.mark.parametrize(
        ("reason", "limited"),
        [
            (RATE_LIMITED, True),
            ("ERROR: [youtube] x: This content isn\u2019t available, try again later.", True),
            ("ERROR: [youtube] x: Your account has been rate-limited by YouTube", True),
            ("ERROR: [youtube] x: This content isn\u2019t available.", False),
            ("ERROR: [youtube] x: Video unavailable", False),
            (BLOCKED, False),
            ("", False),
        ],
    )
    def test_only_the_limit_reads_as_a_limit(self, reason, limited):
        s = self._scraper()
        assert s._is_rate_limit(reason) is limited
        # a limit is the session's, so it never sends the loop to another upload
        assert not (limited and s._upload_is_gone(reason))

    def test_the_engine_still_words_the_limit_and_the_captcha_this_way(self):
        """The markers are YouTube's sentence and yt-dlp's; this fails when the engine rewords."""
        import inspect

        from yt_dlp.extractor.youtube import _video

        source = inspect.getsource(_video)
        assert "This content isn't available, try again later" in source
        assert "rate-limited by YouTube" in source
        assert "requiring a captcha challenge before playback" in source

    def test_unavailable_content_message_passes_through(self):
        from spotifydown_api import ContentUnavailableError

        s = self._scraper()
        msg = s._get_user_friendly_error(ContentUnavailableError("region-locked or removed"), "x")
        assert msg == "region-locked or removed"


GOOD_COOKIES = (
    "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t2147483647\tPREF\ttz=UTC\n"
)


class TestYoutubeCookies:
    """Opt-in youtube cookies (#112): the user's file is only ever read, and
    the anonymous path stays exactly as it was."""

    def _capture_ydl(self, scraper, opts=None):
        seen = {}

        class FakeYDL:
            def __init__(self, params):
                seen["params"] = dict(params)
                path = params.get("cookiefile")
                if path:
                    with open(path, encoding="utf-8") as f:
                        seen["copy_text"] = f.read()

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        with (
            patch("sunnify_engine.YoutubeDL", FakeYDL),
            scraper._youtube(opts or {"quiet": True}),
        ):
            pass
        return seen

    def test_without_cookies_no_js_runtime_is_enabled(self):
        from sunnify_engine import MusicScraper

        seen = self._capture_ydl(MusicScraper())
        assert seen["params"]["js_runtimes"] == {}
        assert "cookiefile" not in seen["params"]

    @pytest.mark.parametrize("with_cookies", [False, True])
    def test_errors_are_plain_text_in_a_terminal(self, tmp_path, monkeypatch, with_cookies):
        """The reason of a failed song goes on screen and in the failed list, and yt-dlp
        put colour codes in it. Checked against the real YoutubeDL."""
        import io

        import sunnify_engine as engine

        terminal = io.StringIO()
        terminal.isatty = lambda: True
        monkeypatch.setattr(sys, "stderr", terminal)
        monkeypatch.delenv("NO_COLOR", raising=False)
        monkeypatch.setenv("TERM", "xterm-256color")
        user_file = tmp_path / "cookies.txt"
        user_file.write_text(GOOD_COOKIES, encoding="utf-8")
        scraper = engine.MusicScraper(cookies_file=str(user_file) if with_cookies else None)
        ytlog = engine._YtdlpLog()
        opts = {"quiet": True, "no_warnings": True, "ignoreerrors": True, "logger": ytlog}
        with scraper._youtube(opts) as ydl:
            ydl.report_error("[youtube] x: Video unavailable")
        assert ytlog.last_error == "ERROR: [youtube] x: Video unavailable"

    def test_cookies_go_through_a_private_copy_that_is_removed(self, tmp_path):
        from sunnify_engine import MusicScraper

        user_file = tmp_path / "cookies.txt"
        user_file.write_text(GOOD_COOKIES, encoding="utf-8")
        before = user_file.read_bytes()
        deno = str(tmp_path / "deno")
        with patch("sunnify_engine.find_js_runtime", return_value=("deno", deno)):
            seen = self._capture_ydl(MusicScraper(cookies_file=str(user_file)))
        copy = seen["params"]["cookiefile"]
        assert os.path.abspath(copy) != os.path.abspath(str(user_file))
        assert "PREF" in seen["copy_text"]
        assert seen["params"]["js_runtimes"] == {"deno": {"path": deno}}
        assert not os.path.exists(copy)
        assert user_file.read_bytes() == before

    def test_malformed_lines_are_dropped_and_never_echoed(self, tmp_path, capfd):
        from sunnify_engine import MusicScraper, cookies_problem

        user_file = tmp_path / "cookies.txt"
        user_file.write_text(GOOD_COOKIES + "broken line SECRET\n", encoding="utf-8")
        with patch("sunnify_engine.find_js_runtime", return_value=("deno", "deno")):
            assert cookies_problem(str(user_file)) is None
            scraper = MusicScraper(cookies_file=str(user_file))
        assert "SECRET" not in scraper._cookies_text
        assert "SECRET" not in capfd.readouterr().err

    def test_unreadable_file_turns_cookies_off(self, tmp_path):
        from sunnify_engine import MusicScraper

        bad = tmp_path / "cookies.txt"
        bad.write_text("not a cookie file\n", encoding="utf-8")
        assert MusicScraper(cookies_file=str(bad)).cookies_file is None

    @pytest.mark.parametrize(
        ("content", "runtime", "expected"),
        [
            (None, ("deno", "deno"), "cookies_unusable"),
            ("not a cookie file\n", ("deno", "deno"), "cookies_unusable"),
            (
                "# Netscape HTTP Cookie File\n.example.com\tTRUE\t/\tTRUE\t2147483647\tx\ty\n",
                ("deno", "deno"),
                "cookies_unusable",
            ),
            (
                "# Netscape HTTP Cookie File\n.notyoutube.com\tTRUE\t/\tTRUE\t2147483647\tx\ty\n",
                ("deno", "deno"),
                "cookies_unusable",
            ),
            (GOOD_COOKIES, None, "deno_missing"),
            (GOOD_COOKIES, ("deno", "deno"), None),
            (GOOD_COOKIES, ("node", "node"), None),
        ],
    )
    def test_cookies_problem(self, tmp_path, content, runtime, expected):
        from sunnify_engine import cookies_problem

        path = tmp_path / "cookies.txt"
        if content is not None:
            path.write_text(content, encoding="utf-8")
        with patch("sunnify_engine.find_js_runtime", return_value=runtime):
            problem = cookies_problem(str(path))
        assert (problem[0] if problem else None) == expected

    def test_deno_default_install_spot_is_a_candidate(self, tmp_path):
        import sunnify_engine as engine

        name = "deno.exe" if sys.platform == "win32" else "deno"
        target = tmp_path / ".deno" / "bin" / name
        target.parent.mkdir(parents=True)
        target.write_text("", encoding="utf-8")
        with (
            patch("sunnify_engine.shutil.which", return_value=None),
            patch("sunnify_engine.os.path.expanduser", return_value=str(tmp_path)),
            # the fixed /opt/homebrew and /usr/local spots must not see the host's real deno
            patch("sunnify_engine.os.path.isfile", side_effect=lambda p: p == str(target)),
        ):
            assert engine._js_runtime_candidates("deno") == [str(target)]

    def test_ytdlp_runtime_registry_still_has_deno_and_node(self):
        """find_js_runtime defers version rules to this registry; a yt-dlp bump
        that moves it must fail here, not silently turn cookies off."""
        from yt_dlp.globals import supported_js_runtimes

        assert {"deno", "node"} <= set(supported_js_runtimes.value)

    @pytest.mark.parametrize(
        ("supported", "expected"),
        [
            ({"deno": True, "node": True}, "deno"),
            ({"deno": False, "node": True}, "node"),
            ({"deno": False, "node": False}, None),
        ],
    )
    def test_find_js_runtime_takes_the_first_supported(self, supported, expected):
        import sunnify_engine as engine

        class Fake:
            def __init__(self, name):
                self.name = name

            def __call__(self, path=None):
                info = MagicMock(supported=supported[self.name], path=path)
                return MagicMock(info=info)

        registry = MagicMock(value={"deno": Fake("deno"), "node": Fake("node")})
        with (
            patch("yt_dlp.globals.supported_js_runtimes", registry),
            patch("sunnify_engine._js_runtime_candidates", lambda n: [f"/bin/{n}"]),
        ):
            found = engine.find_js_runtime()
        assert (found[0] if found else None) == expected

    @pytest.mark.skipif(sys.platform == "win32", reason="the stand-in program is a shell script")
    def test_quickjs_is_the_last_resort_and_its_program_is_called_qjs(self, monkeypatch, tmp_path):
        """Real detection by yt-dlp, which asks the program for its version."""
        import sunnify_engine as engine

        monkeypatch.setenv("PATH", str(tmp_path))
        inside, isfile = str(tmp_path), os.path.isfile
        monkeypatch.setattr(os.path, "isfile", lambda p: str(p).startswith(inside) and isfile(p))
        answers = {
            "qjs": "echo 'QuickJS-ng version 0.12.1'; exit 1",
            "node": "echo v22.11.0",
            "deno": "echo deno 2.6.0",
        }
        assert engine.find_js_runtime() is None
        for program, name in (("qjs", "quickjs"), ("node", "node"), ("deno", "deno")):
            (tmp_path / program).write_text(f"#!/bin/sh\n{answers[program]}\n")
            (tmp_path / program).chmod(0o755)
            assert engine.find_js_runtime() == (name, str(tmp_path / program))

    def test_gate_notice_with_cookies_points_at_stale_cookies(self, tmp_path):
        from sunnify_engine import MusicScraper

        user_file = tmp_path / "cookies.txt"
        user_file.write_text(GOOD_COOKIES, encoding="utf-8")
        s = MusicScraper(cookies_file=str(user_file))
        s.error_signal = MagicMock()
        s._note_if_network_blocked("Sign in to confirm you're not a bot")
        assert "expired" in s.error_signal.emit.call_args[0][0]


class TestFolderLock:
    """One writer per playlist folder across every app window and terminal."""

    def test_held_while_inside_and_removed_after(self, tmp_path):
        import sunnify_engine as engine

        with engine.folder_lock(str(tmp_path)):
            assert engine.read_lock_pid(str(tmp_path)) == os.getpid()
        assert not (tmp_path / engine.LOCK_FILENAME).exists()

    def test_live_holder_refuses_a_second_writer(self, tmp_path):
        import sunnify_engine as engine

        (tmp_path / engine.LOCK_FILENAME).write_text(str(os.getppid()), encoding="utf-8")
        with (
            pytest.raises(engine.FolderLockedError, match=str(os.getppid())),
            engine.folder_lock(str(tmp_path)),
        ):
            pass
        assert (tmp_path / engine.LOCK_FILENAME).read_text(encoding="utf-8") == str(os.getppid())

    @pytest.mark.parametrize("stale", ["999999999", "not a pid", ""])
    def test_lock_left_by_a_dead_process_is_claimed(self, tmp_path, stale):
        import sunnify_engine as engine

        lock = tmp_path / engine.LOCK_FILENAME
        lock.write_text(stale, encoding="utf-8")
        old = time.time() - 60
        os.utime(lock, (old, old))
        with engine.folder_lock(str(tmp_path)):
            assert engine.read_lock_pid(str(tmp_path)) == os.getpid()
        assert not lock.exists()

    def test_a_dead_pid_is_claimed_even_when_the_lock_is_new(self, tmp_path):
        import sunnify_engine as engine

        (tmp_path / engine.LOCK_FILENAME).write_text("999999999", encoding="utf-8")
        with engine.folder_lock(str(tmp_path)):
            assert engine.read_lock_pid(str(tmp_path)) == os.getpid()

    @pytest.mark.parametrize("content", ["", "partial"])
    def test_a_new_lock_without_a_pid_is_another_process_mid_claim(self, tmp_path, content):
        import sunnify_engine as engine

        (tmp_path / engine.LOCK_FILENAME).write_text(content, encoding="utf-8")
        with pytest.raises(engine.FolderLockedError), engine.folder_lock(str(tmp_path)):
            pass
        assert (tmp_path / engine.LOCK_FILENAME).exists()

    def test_does_not_remove_a_lock_another_process_took_over(self, tmp_path):
        import sunnify_engine as engine

        with engine.folder_lock(str(tmp_path)):
            (tmp_path / engine.LOCK_FILENAME).write_text(str(os.getppid()), encoding="utf-8")
        assert (tmp_path / engine.LOCK_FILENAME).exists()

    def _scraper(self):
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        for sig in (
            "song_meta",
            "add_song_meta",
            "dlprogress_signal",
            "Resetprogress_signal",
            "PlaylistID",
            "song_Album",
            "PlaylistCompleted",
            "error_signal",
            "count_updated",
            "resume_skipped",
        ):
            setattr(scraper, sig, MagicMock())
        meta = MagicMock()
        meta.name, meta.owner, meta.cover_url, meta.track_count = "T", "O", None, 1
        api = MagicMock()
        api.get_playlist_metadata.return_value = meta
        from spotifydown_api import TrackInfo

        api.iter_playlist_tracks.return_value = iter(
            [TrackInfo("id1", "Song", "Artist", None, None, None, None, None, {})]
        )
        scraper.ensure_spotifydown_api = MagicMock(return_value=api)
        scraper.format_playlist_name = lambda _m: "T"
        return scraper

    def test_playlist_run_holds_the_playlist_folder_not_the_root(self, tmp_path):
        import sunnify_engine as engine

        scraper = self._scraper()
        seen = {}

        def fake_download(query, dest, **_kw):
            seen["playlist"] = engine.read_lock_pid(os.path.dirname(dest))
            seen["root"] = engine.read_lock_pid(str(tmp_path))
            open(dest, "wb").close()
            return dest

        scraper.download_track_audio = fake_download
        scraper.scrape_playlist("https://open.spotify.com/playlist/abc123", str(tmp_path))
        assert seen == {"playlist": os.getpid(), "root": None}
        assert not (tmp_path / "T" / engine.LOCK_FILENAME).exists()

    def test_playlist_run_refuses_a_folder_another_process_holds(self, tmp_path):
        import sunnify_engine as engine

        (tmp_path / "T").mkdir()
        (tmp_path / "T" / engine.LOCK_FILENAME).write_text(str(os.getppid()), encoding="utf-8")
        scraper = self._scraper()
        scraper.download_track_audio = MagicMock()
        with pytest.raises(engine.FolderLockedError):
            scraper.scrape_playlist("https://open.spotify.com/playlist/abc123", str(tmp_path))
        scraper.download_track_audio.assert_not_called()


class TestLogging:
    """Tests for the per-user logging setup."""

    def test_log_dir_macos(self, tmp_path):
        from sunnify_engine import _log_dir

        with (
            patch("sys.platform", "darwin"),
            patch("os.path.expanduser", return_value=str(tmp_path)),
        ):
            assert _log_dir() == os.path.join(str(tmp_path), "Library", "Logs", "Sunnify")

    def test_log_dir_windows(self, tmp_path):
        from sunnify_engine import _log_dir

        with (
            patch("sys.platform", "win32"),
            patch.dict(os.environ, {"LOCALAPPDATA": str(tmp_path)}),
        ):
            assert _log_dir() == os.path.join(str(tmp_path), "Sunnify", "logs")

    def test_log_dir_linux_xdg(self, tmp_path):
        from sunnify_engine import _log_dir

        with (
            patch("sys.platform", "linux"),
            patch.dict(os.environ, {"XDG_STATE_HOME": str(tmp_path)}),
        ):
            assert _log_dir() == os.path.join(str(tmp_path), "sunnify", "logs")

    def test_setup_logging_writes_session_header_and_is_idempotent(self, tmp_path):
        import sunnify_engine as engine

        log_path = str(tmp_path / "sunnify.log")
        with patch.object(engine, "log_file_path", return_value=log_path):
            try:
                p1 = engine.setup_logging()
                p2 = engine.setup_logging()  # second call must not double-attach
                assert p1 == p2 == log_path
                handlers = [h for h in engine.log.handlers if getattr(h, "_sunnify", False)]
                assert len(handlers) == 1
                engine.log.info("probe-line")
                for h in handlers:
                    h.flush()
                content = (tmp_path / "sunnify.log").read_text(encoding="utf-8")
                assert "sunnify session start" in content
                assert "probe-line" in content
            finally:
                # don't leak the file handler into other tests
                for h in [h for h in engine.log.handlers if getattr(h, "_sunnify", False)]:
                    h.close()
                    engine.log.removeHandler(h)

    @staticmethod
    def _teardown_logging(engine, prev_hook=None, prev_thook=None):
        if prev_hook is not None:
            sys.excepthook = prev_hook
        if prev_thook is not None:
            threading.excepthook = prev_thook
        for h in [h for h in engine.log.handlers if getattr(h, "_sunnify", False)]:
            h.close()
            engine.log.removeHandler(h)

    def test_crash_handlers_are_installed(self, tmp_path):
        import faulthandler

        import sunnify_engine as engine

        prev_hook, prev_thook = sys.excepthook, threading.excepthook
        with patch.object(engine, "log_file_path", return_value=str(tmp_path / "sunnify.log")):
            try:
                engine.setup_logging()
                assert sys.excepthook is engine._log_excepthook
                assert threading.excepthook is engine._thread_excepthook
                assert faulthandler.is_enabled()
                assert (tmp_path / "crash.log").exists()  # sibling of sunnify.log
            finally:
                self._teardown_logging(engine, prev_hook, prev_thook)

    def test_uncaught_exception_is_logged(self, tmp_path):
        import sunnify_engine as engine

        prev_hook, prev_thook = sys.excepthook, threading.excepthook
        with patch.object(engine, "log_file_path", return_value=str(tmp_path / "sunnify.log")):
            try:
                engine.setup_logging()
                try:
                    raise RuntimeError("kaboom-test")
                except RuntimeError:
                    with patch("sys.stderr", None):  # skip the noisy default hook
                        sys.excepthook(*sys.exc_info())
                for h in [h for h in engine.log.handlers if getattr(h, "_sunnify", False)]:
                    h.flush()
                content = (tmp_path / "sunnify.log").read_text(encoding="utf-8")
                assert "CRITICAL" in content
                assert "uncaught exception" in content
                assert "kaboom-test" in content
                assert "Traceback" in content
            finally:
                self._teardown_logging(engine, prev_hook, prev_thook)

    @pytest.mark.parametrize(
        ("home", "text", "logged"),
        [
            ("/home/jane", "/home/jane/Music, not /home/janet", "~/Music, not /home/janet"),
            (r"C:\Users\Jane D", r"C:\Users\Jane D\a 'C:\\Users\\Jane D\\a'", r"~\a '~\\a'"),
            (r"C:\Users\Jane D", r"C:/Users/Jane D/Music\a", r"~/Music\a"),
            (r"C:\Users\Jane.Doe", r"C:\Users\JANE~1.DOE\a 'C:\\Users\\JANE~1'", r"~\a '~'"),
            (r"C:\Users\Jane D", r"C:\Users\Public\MUSIC~1\a", r"C:\Users\Public\MUSIC~1\a"),
            ("/", "/usr/bin", "/usr/bin"),
            ("C:\\", r"C:\Music", r"C:\Music"),
            ("", "/usr/bin", "/usr/bin"),
        ],
    )
    def test_the_log_never_spells_out_the_home_folder(self, tmp_path, home, text, logged):
        """Its path holds the account name, and the bug form asks for this file in public."""
        import sunnify_engine as engine

        prev_hook, prev_thook = sys.excepthook, threading.excepthook
        with (
            patch.object(engine, "log_file_path", return_value=str(tmp_path / "sunnify.log")),
            patch("os.path.expanduser", return_value=home),
        ):
            try:
                engine.setup_logging()
                try:
                    raise OSError(text)
                except OSError:
                    engine.log.exception("writing tags: %s", text)
                for h in [h for h in engine.log.handlers if getattr(h, "_sunnify", False)]:
                    h.flush()
                content = (tmp_path / "sunnify.log").read_text(encoding="utf-8")
                assert f"writing tags: {logged}\n" in content
                assert content.endswith(f"OSError: {logged}\n")
            finally:
                self._teardown_logging(engine, prev_hook, prev_thook)

    def test_track_download_failure_is_logged(self, tmp_path):
        from types import SimpleNamespace

        import sunnify_engine as engine

        with patch.object(engine, "log_file_path", return_value=str(tmp_path / "sunnify.log")):
            try:
                engine.setup_logging()
                scraper = engine.MusicScraper()
                track = SimpleNamespace(
                    title="Some Song",
                    artists="Some Artist",
                    id="xyz",
                    cover_url="",
                    release_date="",
                    duration_ms=200000,
                    album="Alb",
                )
                with patch.object(
                    scraper, "download_track_audio", side_effect=Exception("yt failed")
                ):
                    ret = scraper._download_one_track(track, str(tmp_path), "http://c", track_num=1)
                assert ret == "Some Song"  # failed track surfaced to caller
                for h in [h for h in engine.log.handlers if getattr(h, "_sunnify", False)]:
                    h.flush()
                content = (tmp_path / "sunnify.log").read_text(encoding="utf-8")
                assert "WARNING" in content
                assert "track failed" in content
                assert "Some Song" in content
                assert "yt failed" in content  # the real underlying error, surfaced
            finally:
                self._teardown_logging(engine)

    def test_silent_download_failure_logs_real_reason(self, tmp_path):
        """The ignoreerrors blind spot: a download that produces no file WITHOUT
        raising must still record yt-dlp's real reason, not a generic message."""
        import sunnify_engine as engine

        class FakeYDL:
            def __init__(self, opts):
                self.opts = opts

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def extract_info(self, url, download=False):
                if not download:  # the search
                    return {"entries": [{"id": "v1", "title": "Song X Artist Y", "duration": 100}]}
                # the download: report to yt-dlp's logger, produce no file, don't raise
                lg = self.opts.get("logger")
                if lg:
                    lg.error("ERROR: [youtube] v1: Sign in to confirm you're not a bot")
                return None

        scraper = engine.MusicScraper()
        with (
            patch.object(engine, "log_file_path", return_value=str(tmp_path / "sunnify.log")),
            patch.object(engine, "get_ffmpeg_path", return_value=str(tmp_path)),
        ):
            try:
                engine.setup_logging()
                with patch.object(engine, "YoutubeDL", FakeYDL), pytest.raises(RuntimeError):
                    scraper.download_track_audio(
                        "Song X Artist Y",
                        str(tmp_path / "out.mp3"),
                        expected_duration_s=100,
                        expected_title="Song X",
                        expected_artists="Artist Y",
                    )
                for h in [h for h in engine.log.handlers if getattr(h, "_sunnify", False)]:
                    h.flush()
                content = (tmp_path / "sunnify.log").read_text(encoding="utf-8")
                assert "produced no file" in content
                # the REAL cause is captured, not hidden by ignoreerrors
                assert "Sign in to confirm you're not a bot" in content
            finally:
                self._teardown_logging(engine)

    def test_systemexit_is_not_logged_as_crash(self):
        """The main-thread excepthook must treat SystemExit as a clean exit, not
        a crash - mirrors the thread excepthook and prevents the false-crash log."""
        import io
        import logging

        import sunnify_engine as engine

        buf = io.StringIO()
        h = logging.StreamHandler(buf)
        h.setLevel(logging.CRITICAL)
        engine.log.addHandler(h)
        try:
            engine._log_excepthook(SystemExit, SystemExit(0), None)
        finally:
            engine.log.removeHandler(h)
        assert "uncaught exception" not in buf.getvalue()


class TestUpdateCheck:
    """Version comparison + the GitHub release check that drives the update toast."""

    def test_parse_version_variants(self):
        from sunnify_engine import _parse_version

        assert _parse_version("2.0.13") == (2, 0, 13)
        assert _parse_version("v2.0.13") == (2, 0, 13)
        assert _parse_version("2.0.13-beta") == (2, 0, 13)
        assert _parse_version("garbage") == ()
        assert _parse_version("") == ()

    @pytest.mark.parametrize(
        "latest,current,expected",
        [
            ("2.0.13", "2.0.12", True),  # normal upgrade
            ("v2.0.13", "2.0.12", True),  # v-prefixed tag
            ("2.0.12", "2.0.12", False),  # same -> no toast
            ("2.0.12", "2.0.13", False),  # dev ahead of release
            ("2.1.0", "2.0.99", True),  # minor bump
            ("2.0.2", "2.0.10", False),  # numeric, not lexical (2 < 10)
            ("2.0.10", "2.0.2", True),
            ("garbage", "2.0.12", False),  # malformed tag -> no crash, no toast
            ("", "2.0.12", False),
        ],
    )
    def test_is_newer_version(self, latest, current, expected):
        from sunnify_engine import _is_newer_version

        assert _is_newer_version(latest, current) is expected

    def test_check_for_update_returns_tuple_when_newer(self):
        from sunnify_engine import _check_for_update

        resp = MagicMock(status_code=200)
        release = "https://github.com/sunnypatell/sunnify-spotify-downloader/releases/tag/v2.0.13"
        resp.json.return_value = {"tag_name": "v2.0.13", "html_url": release}
        with patch("sunnify_engine.requests.get", return_value=resp):
            assert _check_for_update("2.0.12") == ("2.0.13", release)

    @pytest.mark.parametrize(
        "html_url",
        [
            "https://github.com/someone-else/sunnify/releases/tag/v9.9.9",
            "https://github.com.evil.example/sunnypatell/sunnify-spotify-downloader/",
            "http://github.com/sunnypatell/sunnify-spotify-downloader/releases/tag/v9.9.9",
            "file:///Applications/Calculator.app",
            "javascript:alert(1)",
            "",
            None,
            5,
        ],
    )
    def test_the_toast_only_ever_opens_a_page_of_this_repository(self, html_url):
        """The url goes straight to the system's url opener, so anything that
        is not an https page of this repo falls back to the releases page."""
        from sunnify_engine import _RELEASES_PAGE, _check_for_update

        resp = MagicMock(status_code=200)
        resp.json.return_value = {"tag_name": "v9.9.9", "html_url": html_url}
        with patch("sunnify_engine.requests.get", return_value=resp):
            assert _check_for_update("2.0.12") == ("9.9.9", _RELEASES_PAGE)

    def test_check_for_update_none_when_same(self):
        from sunnify_engine import _check_for_update

        resp = MagicMock(status_code=200)
        resp.json.return_value = {"tag_name": "v2.0.12", "html_url": "u"}
        with patch("sunnify_engine.requests.get", return_value=resp):
            assert _check_for_update("2.0.12") is None

    def test_check_for_update_none_on_non_200(self):
        from sunnify_engine import _check_for_update

        resp = MagicMock(status_code=403)
        with patch("sunnify_engine.requests.get", return_value=resp):
            assert _check_for_update("2.0.12") is None

    def test_check_for_update_fail_silent_on_exception(self):
        from sunnify_engine import _check_for_update

        with patch("sunnify_engine.requests.get", side_effect=requests.ConnectionError("offline")):
            assert _check_for_update("2.0.12") is None  # no raise

    def test_check_for_update_falls_back_to_releases_page_url(self):
        from sunnify_engine import _RELEASES_PAGE, _check_for_update

        resp = MagicMock(status_code=200)
        resp.json.return_value = {"tag_name": "v9.9.9"}  # no html_url
        with patch("sunnify_engine.requests.get", return_value=resp):
            result = _check_for_update("2.0.12")
        assert result == ("9.9.9", _RELEASES_PAGE)

    @pytest.mark.parametrize(
        "name,address,counts",
        [
            ("Sunnify-Android.apk", "releases/download/v9.9.9/Sunnify-Android.apk", True),
            ("Sunnify-Linux", "releases/download/v9.9.9/Sunnify-Linux", False),
            ("Sunnify-Android.apk", "https://evil.example/Sunnify-Android.apk", False),
            ("Sunnify-Android.apk", None, False),
        ],
    )
    def test_a_release_counts_only_with_the_file_that_was_asked_for(self, name, address, counts):
        from sunnify_engine import _check_for_update

        repo = "https://github.com/sunnypatell/sunnify-spotify-downloader/"
        page = f"{repo}releases/tag/v9.9.9"
        if address and address.startswith("releases/"):
            address = repo + address
        files = [{"name": "Sunnify.zip"}, {"name": name, "browser_download_url": address}]
        resp = MagicMock(status_code=200)
        resp.json.return_value = {"tag_name": "v9.9.9", "html_url": page, "assets": files}
        with patch("sunnify_engine.requests.get", return_value=resp):
            found = _check_for_update("2.0.12", asset="Sunnify-Android.apk")
            assert found == (("9.9.9", page, address) if counts else None)
            assert _check_for_update("9.9.9", asset="Sunnify-Android.apk") is None
            assert _check_for_update("2.0.12") == ("9.9.9", page)  # the desktop asks for none

    @staticmethod
    @contextlib.contextmanager
    def _capture_sunnify_logs():
        """Capture the 'sunnify' logger directly (it sets propagate=False after
        setup_logging, so pytest's root-attached caplog can't see it)."""
        import io
        import logging

        buf = io.StringIO()
        handler = logging.StreamHandler(buf)
        handler.setLevel(logging.DEBUG)
        logger = logging.getLogger("sunnify")
        prev_level = logger.level
        logger.addHandler(handler)
        logger.setLevel(logging.DEBUG)
        try:
            yield buf
        finally:
            logger.removeHandler(handler)
            logger.setLevel(prev_level)

    def test_logs_when_on_latest(self):
        from sunnify_engine import _check_for_update

        resp = MagicMock(status_code=200)
        resp.json.return_value = {"tag_name": "v2.0.12", "html_url": "u"}
        with (
            self._capture_sunnify_logs() as buf,
            patch("sunnify_engine.requests.get", return_value=resp),
        ):
            _check_for_update("2.0.12")
        assert "on latest" in buf.getvalue()

    def test_logs_github_non_200(self):
        from sunnify_engine import _check_for_update

        resp = MagicMock(status_code=403)
        with (
            self._capture_sunnify_logs() as buf,
            patch("sunnify_engine.requests.get", return_value=resp),
        ):
            _check_for_update("2.0.12")
        assert "403" in buf.getvalue()

    def test_logs_skipped_on_network_error(self):
        from sunnify_engine import _check_for_update

        with (
            self._capture_sunnify_logs() as buf,
            patch("sunnify_engine.requests.get", side_effect=requests.ConnectionError("x")),
        ):
            _check_for_update("2.0.12")
        assert "update check skipped" in buf.getvalue()


class TestCoverSizeAndFailedList:
    """The cover size older players need (#142), and the list of what a run could
    not save, written next to the songs (#141)."""

    SIZES = {64: "https://i.invalid/64", 300: "https://i.invalid/300", 640: "https://i.invalid/640"}

    @staticmethod
    def _track(tid, title, cover=None, sizes=None):
        from spotifydown_api import TrackInfo

        return TrackInfo(
            id=tid,
            title=title,
            artists="Artist",
            album="Album",
            release_date="2020",
            cover_url=cover,
            duration_ms=None,
            preview_url=None,
            raw={},
            cover_sizes=dict(sizes or {}),
        )

    def _scraper(self, **kwargs):
        from sunnify_engine import MusicScraper

        scraper = MusicScraper(**kwargs)
        for sig in (
            "song_meta",
            "add_song_meta",
            "dlprogress_signal",
            "Resetprogress_signal",
            "PlaylistID",
            "song_Album",
            "PlaylistCompleted",
            "error_signal",
            "count_updated",
            "resume_skipped",
        ):
            setattr(scraper, sig, MagicMock())
        return scraper

    def _run(self, scraper, tmp_path, tracks, fail=(), api=None, download=None):
        from spotifydown_api import PlaylistInfo

        def fake_download(_query, dest, expected_title=None, **_kw):
            if expected_title in fail:
                raise RuntimeError("no playable audio source found on YouTube for this track")
            with open(dest, "wb") as handle:
                handle.write(b"x")
            return dest

        scraper.download_track_audio = download or fake_download
        api = api or MagicMock()
        api.get_playlist_metadata.return_value = PlaylistInfo(
            name="Mix", owner="O", description=None, cover_url=None, cover_sizes={}
        )
        api.iter_playlist_tracks.side_effect = lambda *_a, skip_ids=(), **_k: (
            t for t in tracks if t.id not in skip_ids
        )
        scraper.ensure_spotifydown_api = MagicMock(return_value=api)
        scraper.spotifydown_api = api
        scraper.format_playlist_name = lambda _m: "Mix"
        scraper.scrape_playlist("https://open.spotify.com/playlist/abc", str(tmp_path))
        return tmp_path / "Mix"

    @staticmethod
    def _covers_tagged(scraper):
        return [call.args[0]["cover"] for call in scraper.add_song_meta.emit.call_args_list]

    @pytest.mark.parametrize(
        ("size", "wanted"), [("640", "https://i.invalid/640"), ("300", "https://i.invalid/300")]
    )
    def test_the_chosen_size_is_what_gets_embedded(self, tmp_path, size, wanted):
        scraper = self._scraper(cover_size=size)
        tracks = [self._track("a", "A", "https://i.invalid/640", self.SIZES)]
        self._run(scraper, tmp_path, tracks)
        assert self._covers_tagged(scraper) == [wanted]

    def test_the_size_also_applies_to_art_fetched_per_track(self, tmp_path):
        """Playlist pages carry no per-track art; it comes from each track's own page."""
        scraper = self._scraper(cover_size="300")
        api = MagicMock()
        api.get_track.return_value = self._track("a", "A", "https://i.invalid/640", self.SIZES)
        self._run(scraper, tmp_path, [self._track("a", "A")], api=api)
        assert self._covers_tagged(scraper) == ["https://i.invalid/300"]

    def test_without_a_size_list_the_widest_is_kept(self):
        scraper = self._scraper(cover_size="300")
        assert scraper._cover_for({}, "https://i.invalid/w") == "https://i.invalid/w"
        assert scraper._cover_for(MagicMock(), "https://i.invalid/w") == "https://i.invalid/w"
        assert scraper._cover_for({640: "https://i.invalid/640"}, None) == "https://i.invalid/640"

    def test_an_unknown_size_falls_back_to_640(self):
        assert self._scraper(cover_size="9000").cover_size == "640"

    def test_a_failed_run_lists_what_failed_next_to_the_songs(self, tmp_path):
        scraper = self._scraper()
        tracks = [self._track("a", "Kept"), self._track("b", "Lost"), self._track("c", "Also kept")]
        folder = self._run(scraper, tmp_path, tracks, fail={"Lost"})
        listing = (folder / "Failed downloads.txt").read_text(encoding="utf-8")
        assert 'could not download 1 of 3 tracks from "Mix"' in listing
        assert "Lost - Artist" in listing
        assert "not found on YouTube" in listing
        assert "https://open.spotify.com/track/b" in listing
        assert "Kept" not in listing
        assert "--loose-match" in listing
        assert scraper.failed_list_path == str(folder / "Failed downloads.txt")
        done = scraper.PlaylistCompleted.emit.call_args.args[0]
        assert done.startswith("Done! 1 track failed")
        assert "Failed downloads.txt" in done

    @pytest.mark.parametrize(
        "block, said",
        [
            (TestNetworkBlockNotice.BLOCKED, "YouTube is asking this network"),
            (TestNetworkBlockNotice.RATE_LIMITED, "YouTube has rate-limited this session"),
        ],
    )
    def test_why_youtube_refused_stays_on_the_closing_line(self, tmp_path, block, said):
        """In the window the next track's message replaced it at once."""
        scraper = self._scraper()

        def refused(*_a, **_k):
            scraper._note_if_network_blocked(block)
            if scraper._is_rate_limit(block):
                scraper._note_rate_limited()
            raise RuntimeError(block)

        tracks = [self._track("a", "A"), self._track("b", "B")]
        self._run(scraper, tmp_path, tracks, download=refused)
        done = scraper.PlaylistCompleted.emit.call_args.args[0]
        assert done.startswith(f"Done! 2 tracks failed. {said}")

        single = self._scraper()
        single.download_track_audio = refused
        scraper = single
        single.ensure_spotifydown_api = MagicMock()
        single.ensure_spotifydown_api.return_value.get_track.return_value = tracks[0]
        single.scrape_track("https://open.spotify.com/track/a", str(tmp_path))
        assert single.PlaylistCompleted.emit.call_args.args[0].startswith(said)

    @pytest.mark.parametrize(
        "refused, said", [(1, ', listed in "Failed'), (2, ". YouTube is asking this network")]
    )
    def test_a_block_that_cost_few_songs_does_not_explain_the_run(self, tmp_path, refused, said):
        """YouTube flags some networks now and then, and running the link again is enough."""
        scraper = self._scraper()

        def download(_query, dest, expected_title=None, **_k):
            if int(expected_title) < refused:
                scraper._note_if_network_blocked(TestNetworkBlockNotice.BLOCKED)
                raise RuntimeError(TestNetworkBlockNotice.BLOCKED)
            Path(dest).write_bytes(b"x")
            return dest

        tracks = [self._track(f"id{n}", str(n)) for n in range(20)]
        self._run(scraper, tmp_path, tracks, download=download)
        done = scraper.PlaylistCompleted.emit.call_args.args[0]
        assert done.startswith(f"Done! {refused} track{'s' * (refused > 1)} failed{said}")

    def test_a_song_that_is_in_the_playlist_twice_is_saved_once(self, tmp_path):
        """Next to each other the second one got its own file, with the id in its name."""
        tracks = [self._track("a", "A"), self._track("a", "A"), self._track("b", "B")]
        scraper = self._scraper()
        folder = self._run(scraper, tmp_path / "plain", tracks)
        assert sorted(f.name for f in folder.glob("*.mp3")) == ["A - Artist.mp3", "B - Artist.mp3"]
        assert (scraper.counter, scraper._total_tracks) == (2, 2)
        for position, track in enumerate(tracks, 1):
            track.position = position
        numbered = self._run(self._scraper(include_track_number=True), tmp_path / "no", tracks)
        assert len(list(numbered.glob("*.mp3"))) == 3

    def test_a_worker_that_crashes_is_a_failed_song(self, tmp_path):
        """It was counted as saved, and the run said "Download Complete!"."""
        scraper = self._scraper()
        scraper.song_meta.emit.side_effect = lambda meta: 1 / (meta["title"] != "Odd")
        folder = self._run(scraper, tmp_path, [self._track("a", "Fine"), self._track("b", "Odd")])
        assert "Odd - Artist" in (folder / "Failed downloads.txt").read_text(encoding="utf-8")
        assert scraper.counter == 2
        assert scraper.PlaylistCompleted.emit.call_args.args[0].startswith("Done! 1 track failed")

    def test_details_spotify_garbles_do_not_cost_the_song(self, tmp_path):
        api = MagicMock()
        api.get_track.side_effect = TypeError("'NoneType' object is not subscriptable")
        folder = self._run(self._scraper(), tmp_path, [self._track("a", "A")], api=api)
        assert [f.name for f in folder.glob("*.mp3")] == ["A - Artist.mp3"]

    def test_a_playlist_without_songs_is_not_a_complete_download(self, tmp_path):
        """A playlist can hold only podcast episodes or local files."""
        scraper = self._scraper()
        self._run(scraper, tmp_path, [])
        assert scraper.PlaylistCompleted.emit.call_args.args[0] == "No songs found in this playlist"

    def test_another_format_is_not_what_the_folder_holds(self, tmp_path):
        """Resume goes by song, so a folder of mp3 stays one when flac is asked for."""
        tracks = [self._track("a", "A"), self._track("b", "B")]
        self._run(self._scraper(), tmp_path, tracks[:1])
        note = "The songs saved here are not flac: use another folder for flac"
        flac = self._scraper(audio_format="flac")
        flac.status_signal = MagicMock()
        self._run(flac, tmp_path, tracks[:1])
        assert flac.PlaylistCompleted.emit.call_args.args[0] == f"Download Complete! {note}"
        assert flac.status_signal.emit.call_args.args[0].endswith(f"track(s). {note}")
        same = self._scraper()
        self._run(same, tmp_path, tracks)
        assert same.PlaylistCompleted.emit.call_args.args[0] == "Download Complete!"

    def test_a_later_clean_run_removes_the_list(self, tmp_path):
        scraper = self._scraper()
        tracks = [self._track("a", "Kept"), self._track("b", "Lost")]
        folder = self._run(scraper, tmp_path, tracks, fail={"Lost"})
        assert (folder / "Failed downloads.txt").exists()
        retry = self._scraper()
        self._run(retry, tmp_path, tracks)
        assert not (folder / "Failed downloads.txt").exists()
        assert retry.failed_list_path is None
        assert retry.PlaylistCompleted.emit.call_args.args[0] == "Download Complete!"

    def test_a_retry_that_still_fails_rewrites_the_list(self, tmp_path):
        scraper = self._scraper()
        tracks = [self._track("a", "Kept"), self._track("b", "Lost")]
        folder = self._run(scraper, tmp_path, tracks, fail={"Lost"})
        retry = self._scraper()
        self._run(retry, tmp_path, tracks, fail={"Lost"})
        listing = (folder / "Failed downloads.txt").read_text(encoding="utf-8")
        assert "could not download 1 track from" in listing  # the saved one was skipped
        assert "Lost - Artist" in listing

    def test_a_stopped_run_leaves_the_previous_list_alone(self, tmp_path):
        scraper = self._scraper()
        tracks = [self._track("a", "Kept"), self._track("b", "Lost")]
        folder = self._run(scraper, tmp_path, tracks, fail={"Lost"})
        before = (folder / "Failed downloads.txt").read_text(encoding="utf-8")
        stopped = self._scraper()
        stopped.is_cancelled = lambda: True
        self._run(stopped, tmp_path, tracks)
        assert (folder / "Failed downloads.txt").read_text(encoding="utf-8") == before

    def _unnamed(self, tid, position):
        """What the listing yields for a song whose Spotify page failed."""
        track = self._track(tid, f"Track {tid}")
        track.artists, track.position, track.stand_in = "Unknown Artist", position, True
        return track

    def test_a_song_the_listing_could_not_name_is_asked_for_again(self, tmp_path):
        """It was searched as "Track <id> Unknown Artist", though the same run got its name."""
        api = MagicMock()
        api.get_track.return_value = self._track("late", "Real", "https://i.invalid/640")
        api.get_track.return_value.album = "Another pressing"
        scraper = self._scraper(include_track_number=True)
        folder = self._run(scraper, tmp_path, [self._unnamed("late", 104)], api=api)
        assert [f.name for f in folder.glob("*.mp3")] == ["104. Real - Artist.mp3"]
        tags = scraper.add_song_meta.emit.call_args.args[0]
        assert (tags["title"], tags["artists"], tags["trackNumber"]) == ("Real", "Artist", 104)
        assert tags["album"] == "Album"  # the album being downloaded, when there is one
        api.get_track.assert_called_once_with("late")

    def test_a_song_spotify_never_names_is_not_blamed_on_youtube(self, tmp_path):
        from spotifydown_api import RateLimitError

        api = MagicMock()
        api.get_track.side_effect = RateLimitError("Rate limited by Spotify")
        scraper = self._scraper()
        tracks = [self._track("a", "Kept", "https://i.invalid/640"), self._unnamed("late", 104)]
        folder = self._run(scraper, tmp_path, tracks, api=api)
        assert [f.name for f in folder.glob("*.mp3")] == ["Kept - Artist.mp3"]
        listing = (folder / "Failed downloads.txt").read_text(encoding="utf-8")
        assert "could not download 1 of 2 tracks" in listing
        assert "details for this song: Rate limited by Spotify\n" in listing
        assert "https://open.spotify.com/track/late" in listing
        assert "YouTube" not in listing

    CUT = "Spotify listed only the first 2 tracks of this playlist."

    def _cut_short(self, scraper, tmp_path, tracks, fail=()):
        """A run whose listing ends the way the client ends one Spotify cut."""
        from spotifydown_api import ShortListingError

        def listing():
            yield from tracks
            raise ShortListingError(self.CUT)

        return self._run(scraper, tmp_path, listing(), fail=fail)

    def test_a_listing_spotify_cut_is_downloaded_and_said(self, tmp_path):
        """The first 100 of a longer playlist read as "Download Complete!"."""
        scraper = self._scraper()
        tracks = [self._track("a", "One"), self._track("b", "Two")]
        folder = self._cut_short(scraper, tmp_path, tracks)
        assert len(list(folder.glob("*.mp3"))) == 2
        assert scraper.PlaylistCompleted.emit.call_args.args[0] == f"Done! {self.CUT}"
        assert scraper.short_listing == self.CUT
        self._run(scraper, tmp_path, tracks)
        assert scraper.short_listing == ""  # the next run starts clean
        assert scraper.PlaylistCompleted.emit.call_args.args[0] == "Download Complete!"

    def test_a_cut_listing_with_failures_says_both(self, tmp_path):
        scraper = self._scraper()
        tracks = [self._track("a", "One"), self._track("b", "Lost")]
        self._cut_short(scraper, tmp_path, tracks, fail={"Lost"})
        assert scraper.PlaylistCompleted.emit.call_args.args[0] == (
            f'Done! 1 track failed, listed in "Failed downloads.txt" in the playlist folder. {self.CUT}'
        )

    def test_a_cut_listing_keeps_the_list_of_songs_it_never_tried(self, tmp_path):
        tracks = [self._track("a", "One"), self._track("late", "Lost")]
        folder = self._run(self._scraper(), tmp_path, tracks, fail={"Lost"})
        self._cut_short(self._scraper(), tmp_path, [])
        assert "Lost" in (folder / "Failed downloads.txt").read_text(encoding="utf-8")

    def test_a_block_and_a_cut_listing_are_two_sentences(self, tmp_path):
        scraper = self._scraper()
        scraper.song_meta.emit.side_effect = lambda _meta: scraper._note_rate_limited()
        self._cut_short(scraper, tmp_path, [self._track("a", "Lost")], fail={"Lost"})
        done = scraper.PlaylistCompleted.emit.call_args.args[0]
        assert done.endswith(f"are skipped. {self.CUT}")

    def test_a_list_that_cannot_be_written_does_not_end_the_run(self, tmp_path, monkeypatch):
        import sunnify_engine as engine

        scraper = self._scraper()
        real_open = open

        def refusing_open(path, *args, **kwargs):
            if str(path).endswith(".tmp"):
                raise PermissionError("read-only folder")
            return real_open(path, *args, **kwargs)

        monkeypatch.setattr("builtins.open", refusing_open)
        self._run(scraper, tmp_path, [self._track("a", "Lost")] * 1, fail={"Lost"})
        assert scraper.failed_list_path is None
        assert scraper.PlaylistCompleted.emit.call_args.args[0] == (
            "Done! 1 track failed. 'Lost' not found on YouTube"  # no list to point to
        )
        assert engine.FAILED_LIST_FILENAME == "Failed downloads.txt"


class TestClosestResultsList:
    """A song saved from a closest result is one to check by ear, so the folder
    lists them (#145). The list is the manifest's, not a single run's."""

    _track = staticmethod(TestCoverSizeAndFailedList._track)
    _scraper = TestCoverSizeAndFailedList._scraper

    UPLOAD = {"url": "https://www.youtube.com/watch?v=up1", "upload": "Tenu Leke", "duration": 203}

    def _run(self, scraper, tmp_path, tracks, closest=(), fail=(), hold=0):
        """Run a playlist where download_track_audio saves every track not in `fail`,
        settling the ones in `closest` the way a closest-result pick does."""
        from spotifydown_api import PlaylistInfo

        def fake_download(_query, dest, expected_title=None, **_kw):
            if expected_title in fail:
                raise RuntimeError("no playable audio source found on YouTube for this track")
            scraper._pick.closest = dict(self.UPLOAD) if expected_title in closest else None
            time.sleep(hold)  # a real download leaves the other workers time to pick
            with open(dest, "wb") as handle:
                handle.write(b"x")
            return dest

        scraper.download_track_audio = fake_download
        api = MagicMock()
        api.get_playlist_metadata.return_value = PlaylistInfo(
            name="Mix", owner="O", description=None, cover_url=None, cover_sizes={}
        )
        api.iter_playlist_tracks.side_effect = lambda *_a, skip_ids=(), **_k: iter(
            [t for t in tracks if t.id not in skip_ids]
        )
        scraper.ensure_spotifydown_api = MagicMock(return_value=api)
        scraper.spotifydown_api = api
        scraper.format_playlist_name = lambda _m: "Mix"
        scraper.scrape_playlist("https://open.spotify.com/playlist/abc", str(tmp_path))
        return tmp_path / "Mix"

    @staticmethod
    def _done(scraper):
        return scraper.PlaylistCompleted.emit.call_args.args[0]

    def test_a_list_the_disk_has_no_room_for_leaves_nothing_behind(self, tmp_path, monkeypatch):
        real = os.replace

        def full(src, dst):
            if str(dst).endswith(".txt"):
                raise OSError(errno.ENOSPC, "No space left on device", src)
            real(src, dst)

        monkeypatch.setattr(os, "replace", full)
        scraper = self._scraper(loose_match=True)
        tracks = [self._track("a", "Guess"), self._track("b", "Lost")]
        folder = self._run(scraper, tmp_path, tracks, closest={"Guess"}, fail={"Lost"})
        assert (scraper.closest_list_path, scraper.failed_list_path) == (None, None)
        assert sorted(os.listdir(folder)) == [".sunnify-manifest.jsonl", "Guess - Artist.mp3"]

    def test_a_closest_result_is_listed_next_to_the_songs(self, tmp_path):
        import dataclasses

        scraper = self._scraper(loose_match=True)
        guess = dataclasses.replace(self._track("b", "Tainu Leke"), duration_ms=200_000)
        folder = self._run(scraper, tmp_path, [self._track("a", "Sure"), guess], {"Tainu Leke"})
        listing = (folder / "Closest results.txt").read_text(encoding="utf-8")
        assert 'saved 1 track in "Mix" from the closest result by length' in listing
        assert "Tainu Leke - Artist" in listing
        assert f"    Tainu Leke - Artist.mp3 (saved {time.strftime('%Y-%m-%d')})" in listing
        assert "    from: Tenu Leke (3 s longer than Spotify's)" in listing
        assert "    https://www.youtube.com/watch?v=up1" in listing
        assert "    https://open.spotify.com/track/b" in listing
        assert "Sure" not in listing
        assert scraper.closest_list_path == str(folder / "Closest results.txt")
        assert scraper._closest_titles == ["Tainu Leke"]
        assert self._done(scraper) == (
            'Download Complete! 1 closest result to check, listed in "Closest results.txt" '
            "in the playlist folder"
        )

    def test_a_run_of_confident_matches_writes_no_list(self, tmp_path):
        scraper = self._scraper(loose_match=True)
        folder = self._run(scraper, tmp_path, [self._track("a", "Sure")])
        assert not (folder / "Closest results.txt").exists()
        assert scraper.closest_list_path is None
        assert scraper._closest_titles == []
        assert self._done(scraper) == "Download Complete!"

    def test_failures_and_closest_results_share_the_status_line(self, tmp_path):
        scraper = self._scraper(loose_match=True)
        tracks = [self._track("a", "Lost"), self._track("b", "Guess"), self._track("c", "Guess 2")]
        self._run(scraper, tmp_path, tracks, {"Guess", "Guess 2"}, fail={"Lost"})
        assert self._done(scraper) == (
            'Done! 1 track failed and 2 closest results to check, listed in "Failed downloads.txt" '
            'and "Closest results.txt" in the playlist folder'
        )

    def test_a_later_run_keeps_the_list_and_drops_a_deleted_song(self, tmp_path):
        tracks = [self._track("a", "Guess"), self._track("b", "Guess 2")]
        folder = self._run(self._scraper(), tmp_path, tracks, {"Guess", "Guess 2"})
        again = self._scraper()
        self._run(again, tmp_path, tracks)  # both are on disk, so nothing is downloaded
        listing = (folder / "Closest results.txt").read_text(encoding="utf-8")
        assert "saved 2 tracks" in listing
        assert self._done(again) == "Download Complete!"  # nothing new to check
        assert again.closest_list_path == str(folder / "Closest results.txt")

        (folder / "Guess - Artist.mp3").unlink()
        self._run(self._scraper(), tmp_path, tracks)  # re-downloaded, confidently this time
        listing = (folder / "Closest results.txt").read_text(encoding="utf-8")
        assert "saved 1 track in" in listing
        assert "Guess 2 - Artist" in listing
        assert "Guess - Artist" not in listing

        self._run(self._scraper(), tmp_path, tracks)  # the file's latest record decides
        listing = (folder / "Closest results.txt").read_text(encoding="utf-8")
        assert "saved 1 track in" in listing

    def test_the_list_goes_once_no_closest_result_is_left(self, tmp_path):
        tracks = [self._track("a", "Guess")]
        folder = self._run(self._scraper(), tmp_path, tracks, {"Guess"})
        (folder / "Guess - Artist.mp3").unlink()
        last = self._scraper()
        self._run(last, tmp_path, tracks)
        assert not (folder / "Closest results.txt").exists()
        assert last.closest_list_path is None

    def test_a_deleted_list_only_returns_when_a_run_adds_to_it(self, tmp_path):
        """Deleting the list is how a user says the songs were checked."""
        tracks = [self._track("a", "Guess")]
        folder = self._run(self._scraper(), tmp_path, tracks, {"Guess"})
        (folder / "Closest results.txt").unlink()
        quiet = self._scraper()
        self._run(quiet, tmp_path, tracks)
        assert not (folder / "Closest results.txt").exists()
        assert quiet.closest_list_path is None

        tracks.append(self._track("b", "Guess 2"))
        self._run(self._scraper(), tmp_path, tracks, {"Guess 2"})
        listing = (folder / "Closest results.txt").read_text(encoding="utf-8")
        assert "saved 2 tracks" in listing  # the earlier one is still a closest result

    def test_the_newest_come_first_and_an_older_manifest_still_loads(self, tmp_path):
        import json

        import sunnify_engine as engine

        folder = tmp_path / "Mix"
        folder.mkdir()
        lines = [{"id": "old", "file": "Plain - Artist.mp3"}]  # a record from before the list
        for tid, day in (("jan", "2026-01-05"), ("jun", "2026-06-05")):
            note = {"title": tid, "artists": "Artist", "saved": day, "upload": "u", "url": "x"}
            lines.append({"id": tid, "file": f"{tid} - Artist.mp3", "closest": note})
        lines.append({"id": "gone", "file": "gone.mp3", "closest": {"title": "gone"}})
        lines.append({"id": "odd", "file": "odd - Artist.mp3", "closest": "not a record"})
        (folder / engine.MANIFEST_FILENAME).write_text(
            "".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8"
        )
        for name in (
            "Plain - Artist.mp3",
            "jan - Artist.mp3",
            "jun - Artist.mp3",
            "odd - Artist.mp3",
        ):
            (folder / name).write_bytes(b"x")
        self._run(self._scraper(), tmp_path, [self._track("new", "Fresh")], {"Fresh"})
        listing = (folder / "Closest results.txt").read_text(encoding="utf-8")
        assert "saved 3 tracks" in listing
        order = [listing.index(name) for name in ("Fresh - Artist", "jun - Artist", "jan - Artist")]
        assert order == sorted(order)
        assert "gone" not in listing and "odd" not in listing and "Plain" not in listing

    def test_a_stopped_run_leaves_the_list_alone(self, tmp_path):
        tracks = [self._track("a", "Guess")]
        folder = self._run(self._scraper(), tmp_path, tracks, {"Guess"})
        before = (folder / "Closest results.txt").read_text(encoding="utf-8")
        (folder / "Guess - Artist.mp3").unlink()
        stopped = self._scraper()
        stopped.is_cancelled = lambda: True
        self._run(stopped, tmp_path, tracks)
        assert (folder / "Closest results.txt").read_text(encoding="utf-8") == before

    def test_a_run_stopped_after_a_closest_result_still_lists_it(self, tmp_path):
        """The next run skips the song as saved, so nothing would ever list it."""
        scraper = self._scraper()
        scraper.is_cancelled = lambda: bool(scraper._closest_titles)
        tracks = [self._track("a", "Guess"), self._track("b", "Never reached")]
        folder = self._run(scraper, tmp_path, tracks, {"Guess"})
        assert self._done(scraper) == "Download cancelled"
        assert "Guess - Artist" in (folder / "Closest results.txt").read_text(encoding="utf-8")

    def test_a_list_that_cannot_be_written_does_not_end_the_run(self, tmp_path, monkeypatch):
        scraper = self._scraper()
        real_open = open

        def refusing_open(path, *args, **kwargs):
            if str(path).endswith(".tmp"):
                raise PermissionError("read-only folder")
            return real_open(path, *args, **kwargs)

        monkeypatch.setattr("builtins.open", refusing_open)
        self._run(scraper, tmp_path, [self._track("a", "Guess")], {"Guess"})
        assert scraper.closest_list_path is None
        assert self._done(scraper) == "Download Complete! 1 closest result to check"

    def test_a_track_without_an_id_is_listed_and_does_not_count_as_resumed(self, tmp_path):
        """Local files in a playlist have no Spotify id; resume skips by id."""
        import json

        import sunnify_engine as engine

        scraper = self._scraper()
        folder = self._run(scraper, tmp_path, [self._track("", "Local")], {"Local"})
        listing = (folder / "Closest results.txt").read_text(encoding="utf-8")
        assert "Local - Artist" in listing
        assert "open.spotify.com" not in listing
        record = json.loads((folder / engine.MANIFEST_FILENAME).read_text(encoding="utf-8"))
        assert record["id"] == ""
        assert self._scraper()._load_manifest(str(folder)) == set()

    def test_an_upload_title_cannot_break_the_list_into_lines(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            self, "UPLOAD", {"url": "https://y/1", "upload": "Line one\n    Fake entry\r\nx"}
        )
        folder = self._run(self._scraper(), tmp_path, [self._track("a", "Guess")], {"Guess"})
        listing = (folder / "Closest results.txt").read_text(encoding="utf-8")
        assert "    from: Line one Fake entry x\n" in listing

    def test_parallel_workers_each_keep_their_own_pick(self, tmp_path):
        """Four workers share one scraper; a pick must not land on a neighbour's track."""
        tracks = [self._track(str(n), f"Song {n}") for n in range(40)]
        guesses = {f"Song {n}" for n in range(0, 40, 3)}
        scraper = self._scraper()
        folder = self._run(scraper, tmp_path, tracks, guesses, hold=0.005)
        assert sorted(scraper._closest_titles) == sorted(guesses)
        listing = (folder / "Closest results.txt").read_text(encoding="utf-8")
        listed = {
            line.split(" - Artist")[0]
            for line in listing.splitlines()
            if " - Artist" in line and not line.startswith(" ")
        }
        assert listed == guesses

    def test_a_single_track_says_so_on_the_status_line(self, tmp_path):
        scraper = self._scraper(loose_match=True)
        api = MagicMock()
        api.get_track.return_value = self._track("a", "Guess")
        scraper.ensure_spotifydown_api = MagicMock(return_value=api)

        def fake_download(_query, dest, **_kw):
            scraper._pick.closest = dict(self.UPLOAD)
            with open(dest, "wb") as handle:
                handle.write(b"x")
            return dest

        scraper.download_track_audio = fake_download
        scraper.scrape_track("https://open.spotify.com/track/a", str(tmp_path))
        assert self._done(scraper).startswith("Download Complete! Saved from the closest result")
        assert scraper._closest_titles == ["Guess"]

    def test_the_pick_follows_the_upload_that_was_saved(self, tmp_path):
        """Through the real download loop: a closest pick that turns out to be
        removed is replaced by the next one, and that is the one recorded."""
        scraper = self._scraper(loose_match=True)
        destination = tmp_path / "Song - Artist.mp3"
        entries = [
            {"id": "removed", "duration": 200, "title": "Другая песня"},
            {"id": "kept", "duration": 210, "title": "Ещё одна"},
        ]

        @contextlib.contextmanager
        def youtube(opts):
            ydl = MagicMock()

            def extract(target, download=False):
                if not download:
                    return {"entries": entries}
                if target.endswith("=kept"):
                    return _finish(opts)
                opts["logger"].error("ERROR: [youtube] removed: Video unavailable")

            ydl.extract_info.side_effect = extract
            yield ydl

        scraper._youtube = youtube
        with patch("sunnify_engine.get_ffmpeg_path", return_value="/usr/bin"):
            scraper.download_track_audio(
                "ytsearch1:Song Artist audio",
                str(destination),
                expected_duration_s=200,
                expected_title="Song",
                expected_artists="Artist",
            )
        note = scraper._take_closest_pick(self._track("a", "Song"), 200)
        assert note["url"] == "https://www.youtube.com/watch?v=kept"
        assert note["off_s"] == 10
        assert scraper._pick.closest is None


class TestAudioFormatExtension:
    """_compose_filename hardcoded .mp3 while the file landed with its real
    extension, so the exists-check and the manifest ownership map both looked
    for a path that never existed on flac/m4a/opus/wav (#100).

    That silently disabled the same-title collision guard for those formats:
    two different songs called "Home" overwrote each other. Reported by
    @urgorri; the collision guard it broke was added in 2.3.0.
    """

    def _scraper(self, fmt, **kw):
        from sunnify_engine import MusicScraper

        s = MusicScraper(audio_format=fmt, **kw)
        for sig in (
            "song_meta",
            "add_song_meta",
            "dlprogress_signal",
            "Resetprogress_signal",
            "PlaylistID",
            "song_Album",
            "PlaylistCompleted",
            "error_signal",
            "count_updated",
        ):
            setattr(s, sig, MagicMock())

        def fake_download(_query, destination, **_kw):
            landed = os.path.splitext(destination)[0] + "." + fmt
            with open(landed, "wb") as fh:
                fh.write(b"audio")
            return landed

        s.download_track_audio = fake_download
        return s

    def _track(self, tid, title, artists):
        from spotifydown_api import TrackInfo

        return TrackInfo(
            id=tid,
            title=title,
            artists=artists,
            album="Album",
            release_date="2024-01-01",
            cover_url=None,
            duration_ms=1000,
            preview_url=None,
            raw={},
        )

    @pytest.mark.parametrize("fmt", ["mp3", "m4a", "opus", "flac", "wav"])
    def test_filename_uses_the_configured_extension(self, fmt):
        from sunnify_engine import SUPPORTED_FORMATS

        name = self._scraper(fmt)._compose_filename("Song", "Artist")
        assert name.endswith("." + SUPPORTED_FORMATS[fmt]["ext"])

    @pytest.mark.parametrize("fmt", ["mp3", "flac", "m4a", "opus"])
    def test_same_title_tracks_do_not_overwrite_each_other(self, fmt, tmp_path):
        """The data-loss case: title_only naming, two distinct songs, one title."""
        scraper = self._scraper(fmt, title_only=True)
        scraper._load_manifest(str(tmp_path))
        scraper._download_one_track(self._track("tA", "Home", "ArtistA"), str(tmp_path), "", 1)
        scraper._download_one_track(self._track("tB", "Home", "ArtistB"), str(tmp_path), "", 2)
        audio = [f for f in os.listdir(tmp_path) if not f.startswith(".")]
        assert len(audio) == 2, f"{fmt}: second track overwrote the first ({audio})"

    @pytest.mark.parametrize("fmt", ["mp3", "flac"])
    def test_crash_recovery_does_not_redownload(self, fmt, tmp_path):
        """Audio present, manifest lost: the exists-check has to see the file."""
        first = self._scraper(fmt)
        first._load_manifest(str(tmp_path))
        first._download_one_track(self._track("tA", "Song", "Artist"), str(tmp_path), "", 1)
        os.remove(tmp_path / ".sunnify-manifest.jsonl")

        second = self._scraper(fmt)
        second._load_manifest(str(tmp_path))
        attempted = []
        real = second.download_track_audio
        second.download_track_audio = lambda q, d, **k: (attempted.append(d), real(q, d, **k))[1]
        second._download_one_track(self._track("tA", "Song", "Artist"), str(tmp_path), "", 1)
        assert attempted == [], f"{fmt}: re-downloaded a track already on disk"


class TestFfmpegPreflight:
    """Missing FFmpeg used to surface only as a failed download; it is now
    caught before the run with per-OS install guidance (#100)."""

    def test_engine_error_names_the_platform_installer(self, monkeypatch):
        from sunnify_engine import MusicScraper

        monkeypatch.setattr("sunnify_engine.get_ffmpeg_path", lambda: None)
        expected = {"win32": "winget", "darwin": "brew", "linux": "apt"}
        for platform, needle in expected.items():
            monkeypatch.setattr(sys, "platform", platform)
            with pytest.raises(RuntimeError, match=needle):
                MusicScraper().download_track_audio("ytsearch1:x", "/tmp/none.mp3")


class TestSignal:
    """How the engine tells its news without knowing who listens."""

    def test_every_listener_hears_it_in_order_on_the_emitting_thread(self):
        from sunnify_engine import Signal

        heard, signal = [], Signal()
        signal.emit("before anyone listens")
        signal.connect(lambda *a: heard.append(("first", a, threading.current_thread())))
        signal.connect(lambda *a: heard.append(("second", a, threading.current_thread())))
        worker = threading.Thread(target=signal.emit, args=("a", 1))
        worker.start()
        worker.join()
        assert heard == [("first", ("a", 1), worker), ("second", ("a", 1), worker)]

    def test_a_listener_that_fails_is_reported_and_costs_nothing(self, monkeypatch):
        """The reader of `sunnify download | head` goes away while songs are still landing."""
        from sunnify_engine import Signal

        heard, reported, signal = [], [], Signal()
        monkeypatch.setattr(sys, "excepthook", lambda *exc: reported.append(exc[1]))
        broken = BrokenPipeError("gone")
        signal.connect(MagicMock(side_effect=broken))
        signal.connect(heard.append)
        signal.emit("landed")
        assert (heard, reported) == (["landed"], [broken])


class TestSettingsForm:
    """One description of the settings screen, for the window and the phone alike."""

    def test_every_setting_has_one_row_with_words(self):
        """A setting added to SETTINGS shows up by itself; this fails when it has no words yet."""
        from sunnify_engine import SETTINGS, settings_form

        rows = settings_form()
        keys = [row["key"] for row in rows]
        joined = {"artist_first", "title_only"}  # one choice of three to a person
        assert sorted(keys) == sorted({s.key for s in SETTINGS} - joined | {"filename_style"})
        for row in rows:
            assert row["label"] and row["hint"], row["key"]
            assert not row["label"].endswith(":")
            assert row["kind"] in ("path", "choice", "bool")
            assert bool(row["choices"]) is (row["kind"] == "choice")

    def test_the_choices_are_the_ones_the_engine_takes(self):
        from sunnify_engine import SETTINGS, SUPPORTED_FORMATS, settings_form

        rows = {row["key"]: row for row in settings_form()}
        for setting in SETTINGS:
            if setting.kind == "choice":
                assert [value for value, _label in rows[setting.key]["choices"]] == [
                    *setting.choices
                ]
        assert rows["quality"]["choices"][1] == ["192", "192 kbps"]
        assert rows["sample_rate"]["choices"][0] == ["auto", "auto (keep source)"]
        lossy = [name for name, spec in SUPPORTED_FORMATS.items() if spec["lossy"]]
        assert rows["quality"]["formats"] == lossy
        assert rows["sample_rate"]["formats"] == ["mp3", "flac", "wav"]
        assert rows["format"]["formats"] == []

    def test_a_new_setting_goes_last_instead_of_missing(self, monkeypatch):
        import sunnify_engine as engine

        new = engine._Setting("fade", False, "bool", label="Fade", hint="Fades.")
        monkeypatch.setattr(engine, "SETTINGS", (new, *engine.SETTINGS))
        assert engine.settings_form()[-1]["key"] == "fade"
        assert engine.form_values({})["fade"] is False
        assert engine.apply_form_value({}, "fade", True) == {"fade": True}

    def test_what_a_row_is_set_to_is_what_it_shows_next(self):
        from sunnify_engine import apply_form_value, form_values, settings_form

        for row in settings_form():
            values = [value for value, _label in row["choices"]] or [True, False]
            if row["kind"] == "path":
                values = [os.path.abspath("music"), None, ""]
            for value in values:
                config = {}
                assert apply_form_value(config, row["key"], value) is config
                assert form_values(config)[row["key"]] == value, row["key"]

    def test_the_three_name_shapes_are_two_settings_underneath(self):
        from sunnify_engine import apply_form_value, form_values

        def saved(config, style):
            apply_form_value(config, "filename_style", style)
            return config["artist_first"], config["title_only"]

        config = {}
        assert saved(config, "song") == (False, True)
        assert saved(config, "artist_song") == (True, False)
        assert saved(config, "song") == (True, True)  # the order is remembered for later
        assert form_values(config)["filename_style"] == "song"
        assert "artist_first" not in form_values(config)
        assert saved(config, "song_artist") == (False, False)

    def test_a_value_no_row_offers_becomes_the_default(self):
        from sunnify_engine import apply_form_value, form_values

        assert form_values({"format": "wma", "lyrics": "yes"})["format"] == "mp3"
        assert apply_form_value({}, "cover_size", "12") == {"cover_size": "640"}
        with pytest.raises(KeyError):
            apply_form_value({}, "volume", 11)


class TestProblemBeforeRun:
    """What stops a download before it starts, by the same codes for every front end."""

    LINK = "https://open.spotify.com/track/0VjIjW4GlUZAMYd2vXMi3b"

    @pytest.mark.parametrize(
        ("link", "found"),
        [
            (LINK, ("track", "0VjIjW4GlUZAMYd2vXMi3b")),
            (
                "https://open.spotify.com/intl-de/album/1ATL5GLyefJaxhQzSPVrLX?si=x",
                ("album", "1ATL5GLyefJaxhQzSPVrLX"),
            ),
            ("spotify:playlist:abc", ("playlist", "abc")),
            ("https://open.spotify.com/artist/abc", None),
            ("https://example.com", None),
            ("", None),
        ],
    )
    def test_a_link_is_read_or_it_is_none(self, link, found):
        from sunnify_engine import read_link

        assert read_link(link) == found

    def test_nothing_in_the_way(self, monkeypatch, tmp_path):
        import sunnify_engine as engine

        monkeypatch.setattr(engine, "get_ffmpeg_path", lambda: "/bin")
        folder = tmp_path / "new" / "folder"
        assert engine.problem_before_run(self.LINK, str(folder), {}) is None
        assert folder.is_dir()

    def test_each_thing_in_the_way_has_its_code(self, monkeypatch, tmp_path):
        import sunnify_engine as engine

        def code(link=self.LINK, folder=tmp_path, **settings):
            return engine.problem_before_run(link, str(folder), settings)[0]

        monkeypatch.setattr(engine, "get_ffmpeg_path", lambda: None)
        (tmp_path / "file").touch()
        cookies = tmp_path / "cookies.txt"
        cookies.write_text(GOOD_COOKIES, encoding="utf-8")
        assert code(link="nonsense") == "invalid_url"
        assert code(folder=tmp_path / "file" / "music") == "out_dir_unusable"
        with patch("sunnify_engine.os.access", return_value=False):
            assert code() == "out_dir_unusable"
        assert code() == "ffmpeg_missing"
        monkeypatch.setattr(engine, "get_ffmpeg_path", lambda: "/bin")
        assert code(cookies_file=str(tmp_path / "gone.txt")) == "cookies_unusable"
        monkeypatch.setattr(engine, "find_js_runtime", lambda: None)
        assert code(cookies_file=str(cookies)) == "deno_missing"


class TestDownload:
    """One link told as events, the way the command line and the phone see it."""

    LINK = "https://open.spotify.com/playlist/abc"

    def _run(self, tmp_path, tracks, settings=None, fail=(), wrote=None):
        """Download these tracks with the network stood in, and return every event."""
        import sunnify_engine as engine

        told, wrote = [], [] if wrote is None else wrote
        run = engine.Download(
            self.LINK, str(tmp_path), settings or {}, lambda *event: told.append(event)
        )
        run.scraper.MAX_WORKERS = 1
        helper = TestCoverSizeAndFailedList()

        def scrape(*_a):
            helper._run(run.scraper, tmp_path, tracks, fail=fail)

        def write(_meta, path):
            wrote.append(os.path.basename(path))

        with (
            patch.object(run.scraper, "scrape", scrape),
            patch("sunnify_engine.write_tags", write),
            patch("sunnify_engine.keep_awake", contextlib.nullcontext),
        ):
            summary = run.run()
        assert told[-1] == ("run_summary", summary)
        return told

    @staticmethod
    def _tracks(*names):
        make = TestCoverSizeAndFailedList._track
        return [make(name.lower(), name, "https://i.invalid/640") for name in names]

    def test_a_run_from_start_to_finish(self, tmp_path):
        mix = tmp_path / "Mix"
        mix.mkdir()
        (mix / "Here - Artist.mp3").write_bytes(b"x")
        wrote = []
        told = self._run(tmp_path, self._tracks("Here", "New", "Lost"), fail=("Lost",), wrote=wrote)
        assert [name for name, _ in told] == [
            "run_started",
            "collection",
            "counted",
            "track_started",
            "track_skipped",
            "counted",
            "track_started",
            "track_done",
            "counted",
            "track_started",
            "warning",
            "counted",
            "finished",
            "run_summary",
        ]
        events = dict(told)
        assert events["run_started"]["type"] == "playlist"
        assert events["collection"] == {"name": "Mix"}
        assert events["track_started"] == {
            "title": "Lost",
            "artists": "Artist",
            "album": "Album",
            "release_date": "2020",
            "cover": "https://i.invalid/640",
            "file": str(mix / "Lost - Artist.mp3"),
        }
        assert events["track_done"] == {
            "title": "New",
            "artists": "Artist",
            "file": str(mix / "New - Artist.mp3"),
            "bytes": 1,
        }
        assert events["track_skipped"] == {"title": "Here", "file": str(mix / "Here - Artist.mp3")}
        assert events["counted"] == {"done": 3, "total": 3, "failed": 1}
        assert events["finished"]["message"].startswith("Done! 1 track failed")
        summary = events["run_summary"]
        counts = [summary[key] for key in ("landed", "skipped", "failed", "exit_code")]
        assert (counts, summary["failed_titles"]) == ([1, 1, 1, 1], ["Lost"])
        assert wrote == ["New - Artist.mp3"]  # a file that can't be read is left as it is

    @pytest.mark.parametrize(
        ("kind", "told"), [("track", []), ("album", ["collection"]), ("playlist", ["collection"])]
    )
    def test_only_a_playlist_or_an_album_is_a_collection(self, tmp_path, kind, told):
        """A single song tells its album the same way."""
        import sunnify_engine as engine

        heard = []
        link = f"spotify:{kind}:x"
        run = engine.Download(link, str(tmp_path), {}, lambda name, _: heard.append(name))
        run.scraper.song_Album.emit("Name")
        assert heard == told

    def test_the_tags_setting_decides_who_gets_any(self, tmp_path):
        """The command line always writes them; the phone has the window's box as a row."""
        for on in (True, False):
            wrote = []
            folder = tmp_path / str(on)
            self._run(folder, self._tracks("A"), {"add_meta_tags": on}, wrote=wrote)
            assert wrote == (["A - Artist.mp3"] if on else [])

    def test_songs_from_an_earlier_run_count_as_skipped(self, tmp_path):
        self._run(tmp_path, self._tracks("A", "B"))
        events = dict(self._run(tmp_path, self._tracks("A", "B", "C")))
        summary = events["run_summary"]
        assert (summary["landed"], summary["skipped"], summary["exit_code"]) == (1, 2, 0)
        assert events["progress"]["message"].startswith("Resuming: skipping 2")

    def test_a_link_that_is_no_link_ends_like_any_other_run(self, tmp_path):
        import sunnify_engine as engine

        told = []
        run = engine.Download("nonsense", str(tmp_path), {}, lambda *event: told.append(event))
        assert run.run()["exit_code"] == 3
        assert [name for name, _ in told] == ["run_started", "error", "run_summary"]
        assert told[0][1]["type"] == "unknown"
        assert told[1][1]["code"] == "run_failed"

    def test_cancel_stops_it_and_the_event_can_be_the_callers(self, tmp_path):
        import sunnify_engine as engine

        own = threading.Event()
        for event in (None, own):
            told = []
            run = engine.Download(
                self.LINK, str(tmp_path), {}, lambda *news, told=told: told.append(news), event
            )
            run.cancel()
            summary = run.run()
            assert (summary["stopped"], summary["exit_code"]) == (True, 1)
            assert ("finished", {"message": "Download cancelled"}) in told
        assert own.is_set()

    def test_only_a_song_without_tags_gets_them_when_it_was_there(self, tmp_path):
        """An interrupted run can leave a song bare, and a rerun counts it as skipped."""
        import wave

        from mutagen.wave import WAVE

        import sunnify_engine as engine

        told = []
        run = engine.Download(self.LINK, str(tmp_path), {}, lambda name, _: told.append(name))
        for name in ("bare", "tagged"):
            path = str(tmp_path / f"{name}.wav")
            with wave.open(path, "wb") as song:
                song.setparams((1, 2, 8000, 800, "NONE", "not compressed"))
                song.writeframes(b"\x00\x00" * 800)
            if name == "tagged":
                engine.write_tags({"title": "Mine"}, path)
            meta = {"title": "Theirs", "artists": "A", "file": path}
            meta |= {"album": "", "releaseDate": "", "cover": ""}
            run.scraper.song_meta.emit(meta)
            run.scraper.add_song_meta.emit(meta)
        titles = {p.stem: str(WAVE(p).tags["TIT2"]) for p in tmp_path.iterdir()}
        assert titles == {"bare": "Theirs", "tagged": "Mine"}
        assert told == ["track_started", "track_skipped"] * 2

    def test_scrape_goes_by_what_the_link_names(self):
        from sunnify_engine import MusicScraper

        scraper = MusicScraper()
        scraper.scrape_track, scraper.scrape_playlist = MagicMock(), MagicMock()
        for kind, called in (
            ("track", scraper.scrape_track),
            ("album", scraper.scrape_playlist),
            ("playlist", scraper.scrape_playlist),
        ):
            scraper.scrape(f"spotify:{kind}:x", "/music")
            called.assert_called_once_with(f"spotify:{kind}:x", "/music")
            called.reset_mock()
        with pytest.raises(ValueError):
            scraper.scrape("nonsense", "/music")
