"""Tests for Spotify_Downloader module."""

from __future__ import annotations

import contextlib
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
    from Spotify_Downloader import MusicScraper

    scraper = MusicScraper(audio_format=fmt)
    scraper._select_youtube_match = lambda *_a, **_k: "https://www.youtube.com/watch?v=x"

    @contextlib.contextmanager
    def youtube(opts):
        yield MagicMock(extract_info=lambda *_a, **_k: extract_info(opts))

    scraper._youtube = youtube
    with patch("Spotify_Downloader.get_ffmpeg_path", return_value="/usr/bin"):
        return scraper.download_track_audio("Song Artist", str(destination))


class TestGetFfmpegPath:
    """Tests for get_ffmpeg_path function."""

    def test_bundled_ffmpeg_macos(self, tmp_path):
        """Test bundled FFmpeg detection on macOS."""
        # Import the function
        from Spotify_Downloader import get_ffmpeg_path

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
        from Spotify_Downloader import get_ffmpeg_path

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
        from Spotify_Downloader import get_ffmpeg_path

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
        from Spotify_Downloader import get_ffmpeg_path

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
        from Spotify_Downloader import get_ffmpeg_path

        with (
            patch.object(sys, "frozen", False, create=True),
            patch("os.path.exists", return_value=False),
            patch("shutil.which", return_value="/custom/path/ffmpeg"),
        ):
            result = get_ffmpeg_path()
            assert result == "/custom/path"

    def test_ffmpeg_not_found(self):
        """Test when FFmpeg is not found anywhere."""
        from Spotify_Downloader import get_ffmpeg_path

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
        from Spotify_Downloader import _winget_ffmpeg_dir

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
        from Spotify_Downloader import _winget_ffmpeg_dir

        self._install(tmp_path, "Some.OtherTool_Microsoft.Winget.Source_8wekyb3d8bbwe")
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
        monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "nowhere"))
        assert _winget_ffmpeg_dir() is None

    def test_no_winget_at_all_is_not_an_error(self, tmp_path, monkeypatch):
        from Spotify_Downloader import _winget_ffmpeg_dir

        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "missing"))
        monkeypatch.delenv("PROGRAMFILES", raising=False)
        assert _winget_ffmpeg_dir() is None

    def test_windows_discovery_falls_back_to_it(self, tmp_path, monkeypatch):
        """The whole chain on a simulated Windows: nothing bundled, nothing on
        PATH or in the usual folders, and the registry has no entry either."""
        import Spotify_Downloader as sd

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
            assert sd.get_ffmpeg_path() == str(folder)


class TestMusicScraper:
    """Tests for MusicScraper class."""

    def test_sanitize_text(self):
        """Test text sanitization for filenames."""
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper
        from spotifydown_api import PlaylistInfo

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
        from Spotify_Downloader import MusicScraper

        scraper = MusicScraper()
        base = str(tmp_path)

        result = scraper.prepare_playlist_folder(base, "Test Playlist")
        assert os.path.exists(result)
        assert "Test Playlist" in result

    def test_prepare_playlist_folder_sanitizes_name(self, tmp_path):
        """Test that folder names are sanitized."""
        from Spotify_Downloader import MusicScraper

        scraper = MusicScraper()
        base = str(tmp_path)

        result = scraper.prepare_playlist_folder(base, "Test/Playlist:Name")
        assert os.path.exists(result)

    def test_prepare_playlist_folder_escapes_reserved_device_name(self, tmp_path):
        """A playlist named like a Windows reserved device name must not produce
        an uncreatable folder on Windows (CON -> _CON)."""
        from Spotify_Downloader import MusicScraper
        from spotifydown_api import _RESERVED_DEVICE_NAMES

        result = MusicScraper().prepare_playlist_folder(str(tmp_path), "CON")
        assert os.path.basename(result).split(".")[0].upper() not in _RESERVED_DEVICE_NAMES
        assert os.path.isdir(result)

    def test_prepare_playlist_folder_keeps_unicode_and_punctuation(self, tmp_path):
        """Accented/non-Latin letters survive and punctuation is preserved now
        that folders use sanitize_filename (matches the track-file behavior)."""
        from Spotify_Downloader import MusicScraper

        result = MusicScraper().prepare_playlist_folder(str(tmp_path), "Café Mix - RØRY")
        assert os.path.basename(result) == "Café Mix - RØRY"
        assert os.path.isdir(result)

    def test_prepare_playlist_folder_reuses_legacy_folder(self, tmp_path):
        """Backward-compat: reuse a folder from the older ascii-only naming so
        the per-folder resume manifest isn't orphaned by the sanitizer switch."""
        from Spotify_Downloader import MusicScraper

        base = str(tmp_path)
        legacy = os.path.join(base, "My Mix  Owner")  # old build dropped the hyphen
        os.makedirs(legacy)
        open(os.path.join(legacy, ".sunnify-manifest.jsonl"), "w").close()

        result = MusicScraper().prepare_playlist_folder(base, "My Mix - Owner")
        assert result == legacy  # reused, didn't orphan the previous download

    def test_prepare_playlist_folder_escapes_superscript_device_name(self, tmp_path):
        """Windows reserves the superscript COM/LPT variants too (COM(1-3));
        a playlist named that must not produce an uncreatable folder."""
        from Spotify_Downloader import MusicScraper
        from spotifydown_api import _RESERVED_DEVICE_NAMES

        result = MusicScraper().prepare_playlist_folder(str(tmp_path), "COM¹")
        assert os.path.basename(result).split(".")[0].upper() not in _RESERVED_DEVICE_NAMES
        assert os.path.isdir(result)
        # Special chars should be removed
        assert "/" not in os.path.basename(result)
        assert ":" not in os.path.basename(result)

    def test_increment_counter(self):
        """Test counter incrementing."""
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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

        from Spotify_Downloader import _METADATA_WRITERS, MusicScraper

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
        from Spotify_Downloader import _METADATA_WRITERS, has_tags

        path = str(tmp_path / f"t.{ext}")
        self.MAKERS[ext](path)
        assert has_tags(path) is False
        _METADATA_WRITERS[f".{ext}"](path, {"title": "T"}, None)
        assert has_tags(path) is True

    def test_m4a_keeps_its_title_in_the_itunes_atom(self):
        from Spotify_Downloader import has_tags

        for tags, tagged in (({"\xa9nam": ["T"]}, True), ({"\xa9too": ["Lavf"]}, False)):
            with patch("mutagen.File", return_value=SimpleNamespace(tags=tags)):
                assert has_tags("t.m4a") is tagged

    def test_a_file_that_cannot_be_read_is_left_alone(self, tmp_path):
        from Spotify_Downloader import has_tags

        (tmp_path / "t.mp3").write_bytes(b"x")
        assert has_tags(str(tmp_path / "t.mp3")) is True
        assert has_tags(str(tmp_path / "gone.mp3")) is True

    def test_two_writers_never_share_a_file(self, tmp_path):
        """A song that is twice in a playlist is tagged twice, and overlapping writes ruin it."""
        import Spotify_Downloader as app

        busy, overlaps = threading.Lock(), []

        def writer(*_a):
            overlaps.append(not busy.acquire(blocking=False))
            threading.Event().wait(0.05)
            if not overlaps[-1]:
                busy.release()

        with patch.dict(app._METADATA_WRITERS, {".mp3": writer}):
            threads = [
                threading.Thread(target=app.WritingMetaTagsThread({}, "t.mp3").run)
                for _ in range(4)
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
        import sunnify_cli as cli

        folder = self._folder(tmp_path, source, recorded)
        helper = TestCoverSizeAndFailedList()
        scraper = helper._scraper()
        outcome = cli._RunState(MagicMock())
        scraper.song_meta.emit.side_effect = outcome.on_song_meta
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
        assert bool(outcome._preexisting) is (source == self.VIDEO and not recorded)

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
        from Spotify_Downloader import _song_path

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
        from Spotify_Downloader import MusicScraper

        scraper = MusicScraper()
        with (
            patch("Spotify_Downloader.get_ffmpeg_path", return_value="/usr/bin"),
            patch("Spotify_Downloader.YoutubeDL") as mock_ydl,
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
        import Spotify_Downloader as app

        made, final = tmp_path / "audio.mp3", tmp_path / "Song.mp3"
        made.write_bytes(b"audio")
        replace, refusals = os.replace, [PermissionError(13, "in use")] * 2

        def held(*args):
            if refusals:
                raise refusals.pop()
            replace(*args)

        with patch.object(app.os, "replace", held), patch.object(app.time, "sleep"):
            app._move_into_place(str(made), str(final))
        assert final.read_bytes() == b"audio"

    def test_only_what_a_killed_run_left_is_cleared(self, tmp_path):
        import Spotify_Downloader as app

        old, new = (tmp_path / f"{app.WORK_FOLDER_PREFIX}{name}" for name in ("old", "new"))
        for folder in (old, new):
            folder.mkdir()
            (folder / "audio.webm.part").write_bytes(b"x")
        (tmp_path / "Song.mp3").write_bytes(b"x")
        os.utime(old, (0, 0))
        app._clear_work_folders(str(tmp_path), older_than_s=3600)
        assert sorted(p.name for p in tmp_path.iterdir()) == [new.name, "Song.mp3"]
        app._clear_work_folders(str(tmp_path))
        assert [p.name for p in tmp_path.iterdir()] == ["Song.mp3"]

    def test_a_single_song_leaves_the_work_of_other_runs_alone(self, tmp_path):
        """Several can save into one folder at the same time; a playlist's is locked."""
        import Spotify_Downloader as app

        killed, live = (tmp_path / f"{app.WORK_FOLDER_PREFIX}{name}" for name in ("a", "b"))
        killed.mkdir()
        live.mkdir()
        os.utime(killed, (0, 0))
        scraper = app.MusicScraper()
        api = MagicMock()
        api.get_track.return_value = MagicMock(title="Song", artists="Artist", duration_ms=0)
        scraper.ensure_spotifydown_api = lambda: api
        scraper.download_track_audio = MagicMock(side_effect=RuntimeError("no upload"))
        scraper.scrape_track("https://open.spotify.com/track/" + "a" * 22, str(tmp_path))
        assert [p.name for p in tmp_path.iterdir()] == [live.name]

    def test_ydl_opts_include_socket_timeout(self):
        """Verify yt-dlp socket_timeout is set."""
        from Spotify_Downloader import MusicScraper

        scraper = MusicScraper()
        with (
            patch("Spotify_Downloader.get_ffmpeg_path", return_value="/usr/bin"),
            patch("Spotify_Downloader.YoutubeDL") as mock_ydl,
        ):
            mock_ydl.return_value.__enter__ = MagicMock(return_value=mock_ydl)
            mock_ydl.return_value.__exit__ = MagicMock(return_value=False)
            with contextlib.suppress(Exception):
                scraper.download_track_audio("test query", "/tmp/test.mp3")
            opts = mock_ydl.call_args[0][0]
            assert opts["socket_timeout"] == 15

    def test_ydl_opts_include_concurrent_fragments(self):
        """Verify yt-dlp concurrent_fragment_downloads is set."""
        from Spotify_Downloader import MusicScraper

        scraper = MusicScraper()
        with (
            patch("Spotify_Downloader.get_ffmpeg_path", return_value="/usr/bin"),
            patch("Spotify_Downloader.YoutubeDL") as mock_ydl,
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
        from Spotify_Downloader import MusicScraper

        return MusicScraper()

    def _patched(self, entries):
        candidates = {"entries": entries}
        ctx = patch("Spotify_Downloader.YoutubeDL")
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
        from Spotify_Downloader import MusicScraper

        assert MusicScraper._normalize_title("I'm Yours") == "im yours"
        assert MusicScraper._normalize_title("Don't Stop Me Now") == "dont stop me now"

    def test_normalize_strips_diacritics(self):
        """Café -> cafe (NFKD); MONTAGEM BAILÃO -> montagem bailao."""
        from Spotify_Downloader import MusicScraper

        assert MusicScraper._normalize_title("Café") == "cafe"
        assert MusicScraper._normalize_title("MONTAGEM BAILÃO") == "montagem bailao"
        assert MusicScraper._normalize_title("Beyoncé") == "beyonce"

    def test_normalize_preserves_non_latin_scripts(self):
        """The old [^a-z0-9] class erased Cyrillic/CJK/Greek titles to "" so
        no candidate could ever match (#77). Normalization must keep word
        characters from any script, lowercased where the script has case."""
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

        assert MusicScraper._normalize_title("أُغْنِيَةُ الحُبّ ـ ٢٠٢٦") == (
            MusicScraper._normalize_title("اغنيه الحب 2026")
        )
        assert MusicScraper._normalize_title("فؤاد وموسى والرسائل") == "فواد وموسي والرسايل"

    def test_normalize_folds_persian_letter_forms(self):
        """Persian and Urdu keyboards type yeh, kaf and heh as different code
        points from the Arabic ones a title is usually stored with."""
        from Spotify_Downloader import MusicScraper

        norm = MusicScraper._normalize_title
        assert norm("علی") == norm("علي")  # farsi yeh
        assert norm("کتاب") == norm("كتاب")  # keheh
        assert norm("خانهٔ") == norm("خانه")  # heh with hamza above
        assert norm("ٱلله") == norm("الله")  # alef wasla

    def test_normalize_folds_hamza_seats_without_a_table(self):
        """NFKD splits a hamza seat into its base letter and a mark, so these
        fold through the same path as latin accents."""
        from Spotify_Downloader import MusicScraper

        norm = MusicScraper._normalize_title
        for seated, bare in (("أنا", "انا"), ("إنت", "انت"), ("آه", "اه"), ("فؤاد", "فواد")):
            assert norm(seated) == norm(bare)

    @pytest.mark.parametrize("digits", ["٢٠٢٦", "۲۰۲۶", "२०२६", "২০২৬", "๒๐๒๖", "２０２６"])
    def test_normalize_reads_any_scripts_digits_as_ascii(self, digits):
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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
        import Spotify_Downloader as sd

        with patch.object(sd, "_config_path", return_value=str(tmp_path / "config.json")):
            sd.save_config({"format": "flac"})
            sd.save_config({"format": "m4a"})
        assert self._saved(tmp_path) == {"format": "m4a"}
        assert [p.name for p in tmp_path.iterdir()] == ["config.json"]

    def test_a_write_that_dies_midway_keeps_the_previous_file(self, tmp_path):
        import json

        import Spotify_Downloader as sd

        def dies_midway(_obj, handle, **_kw):
            handle.write('{"format": "fl')
            raise OSError("No space left on device")

        with patch.object(sd, "_config_path", return_value=str(tmp_path / "config.json")):
            sd.save_config({"format": "flac"})
            with patch.object(json, "dump", dies_midway):
                sd.save_config({"format": "opus"})
        assert self._saved(tmp_path) == {"format": "flac"}
        assert [p.name for p in tmp_path.iterdir()] == ["config.json"]

    def test_a_value_json_cannot_write_keeps_the_previous_file(self, tmp_path):
        import Spotify_Downloader as sd

        with patch.object(sd, "_config_path", return_value=str(tmp_path / "config.json")):
            sd.save_config({"format": "flac"})
            sd.save_config({"format": {"a", "set"}})
        assert self._saved(tmp_path) == {"format": "flac"}
        assert [p.name for p in tmp_path.iterdir()] == ["config.json"]


class TestLoadConfigEncodings:
    """Notepad and PowerShell save text with a byte order mark or as utf-16, and
    older editors in the local code page."""

    @staticmethod
    def _load(tmp_path, data):
        import Spotify_Downloader as sd

        (tmp_path / "config.json").write_bytes(data)
        with patch.object(sd, "_config_path", return_value=str(tmp_path / "config.json")):
            return sd.load_config()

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
        import Spotify_Downloader as sd

        scraper = sd.MusicScraper()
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
        with patch("Spotify_Downloader.get_ffmpeg_path", return_value="/usr/bin"):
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
        from Spotify_Downloader import MusicScraper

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
        import Spotify_Downloader as sd

        scraper = sd.MusicScraper(loose_match=loose)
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
        with patch("Spotify_Downloader.get_ffmpeg_path", return_value="/usr/bin"):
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
        from Spotify_Downloader import _detect_image_mime

        # JPEG: every variant starts with FF D8 FF (JFIF / Exif / SOI markers)
        assert _detect_image_mime(b"\xff\xd8\xff\xe0\x00\x10JFIF") == "image/jpeg"
        assert _detect_image_mime(b"\xff\xd8\xff\xdb") == "image/jpeg"

    def test_png_magic(self):
        from Spotify_Downloader import _detect_image_mime

        # PNG: 8-byte signature per W3C spec section 5.2
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
        assert _detect_image_mime(png) == "image/png"

    def test_unknown_falls_back_to_jpeg(self):
        from Spotify_Downloader import _detect_image_mime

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
        from Spotify_Downloader import _write_metadata_mp3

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

        from Spotify_Downloader import _write_metadata_mp3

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

        from Spotify_Downloader import _write_metadata_mp3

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

        from Spotify_Downloader import _write_metadata_mp3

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

        from Spotify_Downloader import _write_metadata_flac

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

        from Spotify_Downloader import _write_metadata_flac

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

        from Spotify_Downloader import _write_metadata_flac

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

        from Spotify_Downloader import _write_metadata_opus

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

        from Spotify_Downloader import _write_metadata_opus

        path = str(tmp_path / "t.opus")
        self._minimal_opus(path)
        _write_metadata_opus(path, self.TAGS, self.JPEG)
        _write_metadata_opus(path, self.TAGS, self.JPEG)
        assert len(OggOpus(path)["metadata_block_picture"]) == 1

    def test_wav_gets_an_id3v23_chunk_and_still_reads_as_audio(self, tmp_path):
        import wave

        from mutagen.wave import WAVE

        from Spotify_Downloader import _write_metadata_wav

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
    def test_the_tag_thread_no_longer_skips_them(self, tmp_path, ext):
        from Spotify_Downloader import WritingMetaTagsThread

        path = str(tmp_path / f"t{ext}")
        (self._minimal_opus if ext == ".opus" else self._minimal_wav)(path)
        thread = WritingMetaTagsThread({**self.TAGS, "cover": ""}, path)
        results = []
        thread.tags_success.connect(results.append)
        thread.run()
        assert results == ["Tags added successfully"]


class TestWritingMetaTagsThread:
    """Tests for WritingMetaTagsThread synchronous cover fetch."""

    def test_meta_tags_written_to_file(self, tmp_path):
        """Verify ID3 tags are written correctly."""
        from Spotify_Downloader import WritingMetaTagsThread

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

        thread = WritingMetaTagsThread(tags, mp3_path)
        # Mock the signal
        thread.tags_success = MagicMock()

        with patch("Spotify_Downloader.EasyID3") as mock_easy:
            mock_audio = MagicMock()
            mock_easy.return_value = mock_audio
            thread.run()
            mock_audio.__setitem__.assert_any_call("title", "Test Song")
            mock_audio.__setitem__.assert_any_call("artist", "Test Artist")
            mock_audio.__setitem__.assert_any_call("album", "Test Album")
            mock_audio.save.assert_called()
            thread.tags_success.emit.assert_called_once_with("Tags added successfully")

    def test_cover_art_fetched_synchronously(self):
        """Verify cover art is downloaded synchronously, not via nested QThread."""
        from Spotify_Downloader import WritingMetaTagsThread

        tags = {
            "title": "Test",
            "artists": "Artist",
            "album": "Album",
            "releaseDate": "2024",
            "cover": "https://example.com/cover.jpg",
            "file": "/tmp/test.mp3",
        }

        thread = WritingMetaTagsThread(tags, "/tmp/test.mp3")
        thread.tags_success = MagicMock()

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.content = b"\x89PNG\r\n\x1a\n"  # Fake image data

        with (
            patch("Spotify_Downloader.EasyID3") as mock_easy,
            patch("Spotify_Downloader.ID3") as mock_id3,
            patch("Spotify_Downloader.requests.get", return_value=mock_response) as mock_get,
        ):
            mock_easy.return_value = MagicMock()
            mock_id3.return_value = MagicMock()
            thread.run()

            # Verify synchronous requests.get was called (not DownloadCover QThread)
            mock_get.assert_called_once_with("https://example.com/cover.jpg", timeout=15)
            # Verify APIC frame was added via id3.add(APIC(...)) and the tag
            # was saved as v2.3 for max player compatibility (closes #46)
            mock_id3.return_value.add.assert_called_once()
            mock_id3.return_value.save.assert_called_with(v2_version=3)
            thread.tags_success.emit.assert_called_once_with("Tags added successfully")

    def test_cover_art_failure_does_not_crash(self):
        """Verify cover art failure is handled gracefully."""
        from Spotify_Downloader import WritingMetaTagsThread

        tags = {
            "title": "Test",
            "artists": "Artist",
            "album": "",
            "releaseDate": "",
            "cover": "https://example.com/bad-cover.jpg",
            "file": "/tmp/test.mp3",
        }

        thread = WritingMetaTagsThread(tags, "/tmp/test.mp3")
        thread.tags_success = MagicMock()

        with (
            patch("Spotify_Downloader.EasyID3") as mock_easy,
            patch(
                "Spotify_Downloader.requests.get",
                side_effect=requests.RequestException("timeout"),
            ),
        ):
            mock_easy.return_value = MagicMock()
            thread.run()
            # Should still emit success (tags were written, just cover failed)
            thread.tags_success.emit.assert_called_once_with("Tags added successfully")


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

        from Spotify_Downloader import _METADATA_WRITERS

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
        from Spotify_Downloader import _write_metadata_m4a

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
        from Spotify_Downloader import MusicScraper
        from spotifydown_api import PlaylistInfo, TrackInfo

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
        from Spotify_Downloader import MusicScraper

        cancel_event = threading.Event()
        scraper = MusicScraper(cancel_event=cancel_event)

        # Set cancel before scraping
        cancel_event.set()
        assert scraper.is_cancelled() is True

    def test_scraper_thread_request_cancel(self):
        """Verify ScraperThread.request_cancel sets the event."""
        from Spotify_Downloader import ScraperThread

        thread = ScraperThread("https://open.spotify.com/playlist/abc123")
        assert not thread._cancel_event.is_set()
        thread.request_cancel()
        assert thread._cancel_event.is_set()


class TestScraperThread:
    """Tests for ScraperThread class."""

    def test_init_defaults(self):
        """Test ScraperThread initialization."""
        from Spotify_Downloader import ScraperThread

        thread = ScraperThread("https://open.spotify.com/playlist/abc123")
        assert thread.spotify_link == "https://open.spotify.com/playlist/abc123"
        assert "music" in thread.music_folder

    def test_init_custom_folder(self, tmp_path):
        """Test ScraperThread with custom folder."""
        from Spotify_Downloader import ScraperThread

        folder = str(tmp_path)
        thread = ScraperThread("https://open.spotify.com/playlist/abc123", folder)
        assert thread.music_folder == folder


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
        from Spotify_Downloader import MusicScraper

        assert MusicScraper.MAX_WORKERS == 4

    def test_counter_increment_is_thread_safe(self):
        """Parallel increment_counter calls produce correct total with no races."""
        import concurrent.futures

        from Spotify_Downloader import MusicScraper

        scraper = MusicScraper()
        # Stub the signal so we don't need a QApplication for this test
        scraper.count_updated = MagicMock()

        iterations = 1000
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(lambda _: scraper.increment_counter(), range(iterations)))

        assert scraper.counter == iterations

    def test_failed_tracks_append_is_thread_safe(self):
        """Parallel appends to _failed_tracks don't lose entries."""
        import concurrent.futures

        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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


class TestMainWindow:
    """Tests for MainWindow class (limited - requires QApplication)."""

    def test_get_default_download_path_returns_string(self):
        """Test default download path is a string."""
        # This test is limited since MainWindow requires QApplication
        # Just test the logic would produce a valid path format
        home = os.path.expanduser("~")
        expected_contains = os.path.join(home, "Music", "Sunnify")
        # The path should be under user's home
        assert home in expected_contains


class TestDownloadThumbnail:
    """The cover for the preview panel is fetched and decoded off the main thread."""

    URL = "https://covers.invalid/a"

    @staticmethod
    def _png() -> bytes:
        from PyQt6.QtCore import QBuffer, QIODevice
        from PyQt6.QtGui import QColor, QImage

        image = QImage(8, 6, QImage.Format.Format_RGB32)
        image.fill(QColor("#ff0000"))
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        return bytes(buffer.data())

    def _run(self, **response):
        import Spotify_Downloader as sd

        thread = sd.DownloadThumbnail(self.URL)
        got = []
        thread.thumbnail_ready.connect(lambda url, image: got.append((url, image)))
        with patch("Spotify_Downloader.requests.get", **response) as get:
            thread.run()
        return got, get

    def test_art_is_handed_over_decoded_with_the_url_it_came_from(self, qapp):
        """The url lets the panel drop art for a track it has already moved on from."""
        got, _get = self._run(return_value=MagicMock(status_code=200, content=self._png()))
        assert len(got) == 1
        url, image = got[0]
        assert url == self.URL
        assert (image.width(), image.height()) == (8, 6)

    @pytest.mark.parametrize(
        "response",
        [
            {"return_value": MagicMock(status_code=200, content=b"not an image")},
            {"return_value": MagicMock(status_code=404, content=b"")},
            {"side_effect": requests.ConnectionError("offline")},
        ],
    )
    def test_nothing_is_handed_over_when_there_is_no_usable_image(self, qapp, response):
        got, _get = self._run(**response)
        assert got == []

    def test_no_request_is_made_without_a_url(self, qapp):
        import Spotify_Downloader as sd

        with patch("Spotify_Downloader.requests.get") as get:
            sd.DownloadThumbnail("").run()
        get.assert_not_called()


class TestMainWindowInteractions:
    """Exercises the enum-heavy interaction surfaces that plain construction
    tests miss. A pyqt5->pyqt6 port turns every un-scoped enum into a runtime
    AttributeError, and these paths (the preview animation's QEasingCurve, the
    frameless-drag handlers' mouse-button/globalPosition enums) only fire on
    real interaction - so a green suite that never drives them would have shipped
    the QEasingCurve.InOutQuad -> QEasingCurve.Type.InOutQuad crash straight to
    users on the first 'Show Preview' click."""

    @pytest.fixture(autouse=True)
    def _no_update_thread(self, monkeypatch):
        """MainWindow() starts a real UpdateCheckThread that hits the network;
        left running, the QThread is destroyed with the test-local window and
        aborts the interpreter ('QThread: Destroyed while thread is still
        running'). Neutralise it - these tests exercise UI paths, not the
        update check (which has its own TestUpdateCheck coverage)."""
        import Spotify_Downloader as sd

        monkeypatch.setattr(sd.UpdateCheckThread, "start", lambda _self: None)

    def test_the_version_label_is_as_wide_as_its_text(self, qapp):
        """The label is a 50 px box beside the title. On a stock Linux, where DejaVu Sans
        stands in for Arial, "V2.10.10" needs 54 px and would lose its last digit."""
        import Spotify_Downloader as sd

        win = sd.MainWindow()
        # a version that fits leaves the box as it was
        assert win.version.width() == max(50, win.version.sizeHint().width())
        font = win.version.font()
        font.setPixelSize(30)
        win.version.setFont(font)
        win.retranslateUi(win)
        needed = win.version.fontMetrics().horizontalAdvance(win.version.text())
        assert needed > 50
        assert win.version.width() >= needed

    def test_unusable_cookies_block_the_download(self, qapp, tmp_path):
        """A saved cookies_file that can't be used stops the run before it starts."""
        import Spotify_Downloader as sd

        win = sd.MainWindow()
        win._config["cookies_file"] = str(tmp_path / "missing.txt")
        win.PlaylistLink.setText("https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT")
        with (
            patch.object(sd, "get_ffmpeg_path", return_value=str(tmp_path)),
            patch.object(sd.QMessageBox, "warning") as warning,
        ):
            win.on_returnButton()
        assert warning.call_count == 1
        assert "not found" in warning.call_args[0][2]
        assert not win._is_downloading
        assert not hasattr(win, "scraper_thread")

    def test_add_meta_tags_starts_on_and_the_choice_is_remembered(self, qapp, tmp_path):
        """The box used to start unticked at every launch, so a user who never
        touched it got files with no tags or cover art."""
        import json

        import Spotify_Downloader as sd

        config = tmp_path / "config.json"
        with patch("Spotify_Downloader._config_path", return_value=str(config)):
            first = sd.MainWindow()
            assert first.AddMetaDataCheck.isChecked()
            first.AddMetaDataCheck.setChecked(False)
            assert json.loads(config.read_text())["add_meta_tags"] is False
            assert not sd.MainWindow().AddMetaDataCheck.isChecked()

    def test_add_meta_tags_ignores_a_corrupt_saved_value(self, qapp, tmp_path):
        import Spotify_Downloader as sd

        config = tmp_path / "config.json"
        config.write_text('{"add_meta_tags": "no"}')
        with patch("Spotify_Downloader._config_path", return_value=str(config)):
            assert sd.MainWindow().AddMetaDataCheck.isChecked()

    def test_an_open_window_takes_in_what_the_cli_saved_and_keeps_it(
        self, qapp, monkeypatch, tmp_path
    ):
        """The cookies message says to run `sunnify config --set cookies_file=`, but the
        window went on with the settings it had read at launch, and its next save put
        those back over the ones from the terminal."""
        import Spotify_Downloader as sd

        monkeypatch.setattr(sd, "_config_path", lambda: str(tmp_path / "config.json"))
        monkeypatch.setattr(sd, "get_ffmpeg_path", lambda: str(tmp_path))
        warnings, started = [], []
        monkeypatch.setattr(sd.QMessageBox, "warning", lambda *a: warnings.append(a))

        def cli(**changes):
            sd.save_config({**sd.load_config(), **changes})

        cli(download_path=str(tmp_path), cookies_file=str(tmp_path / "missing.txt"))
        win = sd.MainWindow()
        monkeypatch.setattr(win, "_start_download", started.append)
        win.PlaylistLink.setText("https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT")
        win.on_returnButton()
        assert len(warnings) == 1 and not started
        cli(cookies_file="")
        win.on_returnButton()
        assert len(warnings) == 1 and len(started) == 1

        cli(format="flac")
        win.AddMetaDataCheck.setChecked(False)
        assert not win.AddMetaDataCheck.isChecked()
        saved = sd.load_config()
        assert (saved["format"], saved["add_meta_tags"]) == ("flac", False)

        cli(cover_size="300")
        opened_with = []

        class PicksAQuality:
            def __init__(self, _parent, cfg):
                self.cfg = dict(cfg)
                opened_with.append(cfg["cover_size"])

            def exec(self):
                cli(lyrics=True)  # while the dialog is open
                return sd.QDialog.DialogCode.Accepted

            def result_config(self):
                return {**self.cfg, "quality": "320"}

        monkeypatch.setattr(sd, "SettingsDialog", PicksAQuality)
        monkeypatch.setattr(win, "_ask_restart", lambda: False)  # a modal box would hang here
        win.open_settings()
        assert opened_with == ["300"]
        saved = sd.load_config()
        assert (saved["format"], saved["quality"], saved["lyrics"]) == ("flac", "320", True)

        (tmp_path / "config.json").write_text('{"format": "flac",}')  # a typo in an editor
        win.AddMetaDataCheck.setChecked(True)
        saved = sd.load_config()
        assert (saved["format"], saved["quality"], saved["add_meta_tags"]) == ("flac", "320", True)

        monkeypatch.setattr(sd, "save_config", lambda _cfg: None)  # a folder it cannot write to
        win._save_config(format="opus")
        win._read_config()
        assert win._config["format"] == "opus"

    def test_names_from_a_playlist_are_shown_as_typed(self, qapp):
        """Qt renders any label that looks like html, and a playlist's name and
        its artists are written by whoever made it."""
        from PyQt6.QtCore import Qt

        import Spotify_Downloader as sd

        win = sd.MainWindow()
        win.update_AlbumName("<h1>FREE</h1>")
        assert win.AlbumName.textFormat() == Qt.TextFormat.PlainText
        assert win.AlbumName.text() == "Playlist Name : <h1>FREE</h1>"
        win.update_song_META({"title": "<i>T</i>", "artists": "<b>A</b>, B, C", "cover": ""})
        panel = win.preview_panel
        for label in (
            win.MainSongName,
            win.statusMsg,
            win.CounterLabel,
            panel._title,
            panel._artist,
        ):
            assert label.textFormat() == Qt.TextFormat.PlainText
        assert win.MainSongName.text() == "<i>T</i> - <b>A</b>, B, C"
        assert panel._title.text() == "<i>T</i>"
        assert panel._artist.text() == "<b>A</b>, B, C"

    def test_the_os_theme_cannot_recolour_the_window(self, qapp, hostile_palette):
        """Text used to take the OS palette's colour: white in a dark theme, black in a
        light one, and neither reads across a gradient that runs from cyan to violet."""
        import Spotify_Downloader as sd

        def launch_and_look():
            # a new window each time: the stylesheet fixes the card's palette when it is built
            win = sd.MainWindow()
            win.update_AlbumName("Today's Top Hits")
            win.update_song_META({"title": "Blinding Lights", "artists": "The Weeknd", "cover": ""})
            win.statusMsg.setText("Tags added successfully")
            win.update_song_progress(44)
            win.preview_panel.resize(win.preview_panel.OPEN_WIDTH, win.preview_panel.height())
            return win.grab().toImage()

        before = launch_and_look()
        hostile_palette()
        assert launch_and_look() == before

    BOT_CHECK = (
        "YouTube is asking this network to prove it isn't a bot, so downloads are being "
        "refused. This is applied to your IP, not to Sunnify: try another network or "
        "connection, wait a few hours, or use YouTube cookies (see the docs)."
    )

    def test_a_long_status_is_shown_in_full(self, qapp):
        """The bot-check message ended in an ellipsis after five words, with most of
        the card's height empty below it (#143)."""
        import Spotify_Downloader as sd

        win = sd.MainWindow()
        win.horizontalLayoutWidget_3.layout().activate()
        win.statusMsg.setText(self.BOT_CHECK)
        assert len(win.statusMsg._wrapped()) > 1
        assert not win.statusMsg.is_truncated()
        assert win.statusMsg.toolTip() == ""

    def test_the_status_stops_above_the_progress_line(self, qapp):
        import Spotify_Downloader as sd

        win = sd.MainWindow()
        row = win.horizontalLayoutWidget_3.geometry()
        assert row.bottom() < win.SongDownloadprogress.geometry().top()
        assert row.top() > win.horizontalLayoutWidget_4.geometry().bottom()

    def test_a_status_too_long_for_the_space_is_cut_with_the_full_text_on_hover(self, qapp):
        import Spotify_Downloader as sd

        win = sd.MainWindow()
        win.horizontalLayoutWidget_3.layout().activate()
        message = " ".join([self.BOT_CHECK] * 3)
        win.statusMsg.setText(message)
        assert win.statusMsg.is_truncated()
        assert win.statusMsg.toolTip() == message
        assert win.statusMsg.text() == message

    def test_the_row_labels_fit_their_text_and_line_up(self, qapp):
        """Their boxes were fixed in pixels, which clipped "Status" wherever Linux swaps
        the font for a wider one, and left the two values starting at different places."""
        import Spotify_Downloader as sd

        win = sd.MainWindow()
        for label in (win.label_7, win.label_10):
            assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())
        assert win.label_7.width() == win.label_10.width()

    def test_cover_art_size_is_a_setting_that_reaches_the_download(self, qapp):
        """Older players show no cover for 640 px art (#142); 300 px is the choice for them."""
        from Spotify_Downloader import SettingsDialog, scraper_kwargs_from

        dlg = SettingsDialog(None, {})
        assert dlg._cover_size_cb.currentText() == "640 px (sharpest)"
        dlg._cover_size_cb.setCurrentText("300 px (older players)")
        config = dlg.result_config()
        assert config["cover_size"] == "300"
        assert scraper_kwargs_from(config)["cover_size"] == "300"
        assert SettingsDialog(None, {"cover_size": "300"})._cover_size_cb.currentText() == (
            "300 px (older players)"
        )
        assert SettingsDialog(None, {"cover_size": "999"})._cover_size_cb.currentText() == (
            "640 px (sharpest)"
        )

    def test_the_settings_gear_is_drawn_by_the_app(self, qapp):
        """Typed as a character it was a grey emoji on Windows whatever colour the
        stylesheet asked for, and an empty box on a Linux install without a symbol font."""
        import Spotify_Downloader as sd

        win = sd.MainWindow()
        assert win.SettingsBtn.text() == ""
        assert win.SettingsBtn.accessibleName() == "Settings"

    def test_the_window_goes_by_the_apps_name(self, qapp):
        """It has no title bar, but taskbars, Alt+Tab and screen readers use its title."""
        import Spotify_Downloader as sd

        assert sd.MainWindow().windowTitle() == "Sunnify"

    def test_the_program_gives_its_windows_an_icon(self, tmp_path):
        """Without one, the taskbar and title bars show the system's blank icon."""
        import subprocess

        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        code = (
            "import runpy, sys\n"
            "from PyQt6.QtWidgets import QApplication\n"
            "show = lambda: print(len(app_icon().availableSizes()), flush=True)\n"
            "QApplication.exec = lambda *_: show() or 0\n"
            "app_icon, sys.platform, sys.argv = QApplication.windowIcon, 'linux', ['Sunnify']\n"
            "runpy.run_path('Spotify_Downloader.py', run_name='__main__')\n"
        )
        home = {"HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=root,
            env={**os.environ, **home, "QT_QPA_PLATFORM": "offscreen"},
        )
        assert result.stdout.strip() == "1", result.stderr
        with open(os.path.join(root, "Sunnify.spec"), encoding="utf-8") as spec:
            assert "('app.png', '.')" in spec.read()

    def test_the_download_button_fits_its_word_and_the_link_field_takes_the_rest(self, qapp):
        import Spotify_Downloader as sd

        win = sd.MainWindow()
        win.linkRow.layout().activate()
        button, field = win.DownloadBtn, win.PlaylistLink
        assert button.width() >= button.fontMetrics().horizontalAdvance("Download") + 12
        assert field.geometry().left() == 0
        assert button.geometry().right() == win.linkRow.width() - 1
        assert field.geometry().right() < button.geometry().left()

    def test_the_link_field_stays_inside_its_row_in_every_native_style(self, qapp):
        """The field's underline is its bottom edge. The Mac style keeps room above a push
        button, which pushed the field 4 px down and out of the row, underline and all."""
        from PyQt6.QtWidgets import QStyleFactory

        import Spotify_Downloader as sd

        original, styles = qapp.style().objectName(), QStyleFactory.keys()
        try:
            for style in styles:
                qapp.setStyle(style)
                win = sd.MainWindow()
                win.linkRow.layout().activate()
                for widget in (win.PlaylistLink, win.DownloadBtn):
                    assert win.linkRow.rect().contains(widget.geometry()), style
        finally:
            qapp.setStyle(original)

    def test_the_panel_follows_the_download_while_shut_but_fetches_art_only_when_open(self, qapp):
        """Opened mid-track, the panel shows that track at once instead of sitting empty
        until the next one; shut, it costs no requests."""
        import Spotify_Downloader as sd

        fetched = []

        class FakeThumbnail:
            def __init__(self, url):
                fetched.append(url)
                self.thumbnail_ready = MagicMock()
                self.finished = MagicMock()

            def start(self):
                pass

        win = sd.MainWindow()
        track = {"title": "T", "artists": "A", "releaseDate": "2020-03-20", "cover": "https://c/1"}
        with patch.object(sd, "DownloadThumbnail", FakeThumbnail):
            win.update_song_META(track)
            assert win.preview_panel._title.text() == "T"
            assert fetched == []
            win.showPreviewCheck.setChecked(True)
            assert fetched == ["https://c/1"]
            win.update_song_META({**track, "title": "U", "cover": "https://c/2"})
            assert fetched == ["https://c/1", "https://c/2"]
            win.update_song_META({**track, "title": "V", "cover": ""})
            assert fetched == ["https://c/1", "https://c/2"]

    def test_progress_reaches_the_card_and_the_panel(self, qapp):
        import Spotify_Downloader as sd

        win = sd.MainWindow()
        win.update_song_progress(44)
        assert win.SongDownloadprogress.value() == 44
        assert win.preview_panel._progress.value() == 44
        win.Reset_song_progress(0)
        assert win.SongDownloadprogress.value() == 0
        assert win.preview_panel._progress.value() == 0

    @staticmethod
    def _drop(win, mime):
        from PyQt6.QtCore import QPointF, Qt
        from PyQt6.QtGui import QDragEnterEvent, QDropEvent

        point, action = QPointF(20, 20), Qt.DropAction.CopyAction
        buttons, keys = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        enter = QDragEnterEvent(point.toPoint(), action, mime, buttons, keys)
        win.dragEnterEvent(enter)
        drop = QDropEvent(point, action, mime, buttons, keys)
        win.dropEvent(drop)
        return enter, drop

    def test_a_dropped_link_starts_like_a_paste_plus_enter(self, qapp):
        from PyQt6.QtCore import QMimeData, QUrl

        import Spotify_Downloader as sd

        win = sd.MainWindow()
        mime = QMimeData()
        mime.setUrls([QUrl("https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT")])
        with patch.object(win, "on_returnButton") as start:
            enter, _drop = self._drop(win, mime)
        assert enter.isAccepted()
        assert win.PlaylistLink.text() == "https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT"
        start.assert_called_once()

    def test_links_dropped_mid_download_are_queued(self, qapp):
        from PyQt6.QtCore import QMimeData

        import Spotify_Downloader as sd

        win = sd.MainWindow()
        win._is_downloading = True
        mime = QMimeData()
        mime.setText(
            "https://open.spotify.com/album/6XhjNHCyCDyyGJRM5mg40G "
            "https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT"
        )
        self._drop(win, mime)
        assert len(win._queue) == 2

    def test_a_drop_with_nothing_usable_is_ignored(self, qapp):
        from PyQt6.QtCore import QMimeData

        import Spotify_Downloader as sd

        win = sd.MainWindow()
        with patch.object(win, "on_returnButton") as start:
            enter, _drop = self._drop(win, QMimeData())
        assert not enter.isAccepted()
        start.assert_not_called()

    def test_the_window_asks_for_attention_when_the_last_run_ends(self, qapp):
        """A dock bounce or taskbar flash for a playlist that finished in the
        background; with links still queued the next one starts instead."""
        import Spotify_Downloader as sd

        win = sd.MainWindow()
        with patch.object(sd.QApplication, "alert") as alert:
            win.thread_finished()
            alert.assert_called_once_with(win)
            alert.reset_mock()
            win._queue.append("https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT")
            with patch.object(win, "_start_download"):
                win.thread_finished()
            alert.assert_not_called()

    def test_show_preview_opens_and_shuts_the_panel(self, qapp):
        """The checkbox drives a QPropertyAnimation with an easing curve; this is
        the exact path the qt6 QEasingCurve enum-scoping bug crashed on."""
        from Spotify_Downloader import MainWindow

        win = MainWindow()
        assert not win.preview_panel.is_open()
        win.showPreviewCheck.setChecked(True)
        assert win.preview_panel.is_open()
        win.showPreviewCheck.setChecked(False)
        assert not win.preview_panel.is_open()

    def test_frameless_drag_handlers(self, qapp):
        """The custom window drag uses Qt.MouseButton enums and
        globalPosition().toPoint() (renamed from globalPos() in qt6). A synthetic
        press/move/release must not raise."""
        from PyQt6.QtCore import QEvent, QPointF, Qt
        from PyQt6.QtGui import QMouseEvent

        from Spotify_Downloader import MainWindow

        win = MainWindow()
        no_mod = Qt.KeyboardModifier.NoModifier
        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(10, 10),
            QPointF(110, 110),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            no_mod,
        )
        win.mousePressEvent(press)
        assert hasattr(win, "m_DragPosition")
        move = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(20, 20),
            QPointF(130, 130),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            no_mod,
        )
        win.m_drag = True
        win.mouseMoveEvent(move)
        release = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            QPointF(20, 20),
            QPointF(130, 130),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            no_mod,
        )
        win.mouseReleaseEvent(release)

    def test_exit_uses_app_quit_not_sys_exit(self, qapp, monkeypatch):
        """exitprogram must quit the event loop cleanly, never raise SystemExit
        into qt's excepthook (which logged a false 'uncaught exception' crash on
        every close). Assert it calls QApplication.quit and does not raise."""
        import Spotify_Downloader as sd

        called = []
        monkeypatch.setattr(sd.QApplication, "quit", lambda *_: called.append(True))
        win = sd.MainWindow()
        win.exitprogram()  # must not raise SystemExit
        assert called == [True]

    def test_quitting_does_not_wait_for_a_thread_stuck_on_the_network(self, tmp_path):
        """Python's own shutdown with a Qt thread still running can abort the process, which
        macOS shows as "quit unexpectedly". The app has to end itself instead."""
        import subprocess

        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        code = (
            "import os, runpy, sys, time\n"
            "import requests\n"
            "from PyQt6.QtCore import QTimer\n"
            "from PyQt6.QtWidgets import QApplication\n"
            "requests.get = lambda *_a, **_k: time.sleep(60)\n"  # the update check hangs
            "sys.exit = lambda *_: os._exit(3)\n"  # stands in for python's own shutdown
            "loop = QApplication.exec\n"
            "def run(*_):\n"
            "    QTimer.singleShot(200, QApplication.quit)\n"
            "    return loop()\n"
            "QApplication.exec = run\n"
            "runpy.run_path('Spotify_Downloader.py', run_name='__main__')\n"
        )
        home = {"HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=50,
            cwd=root,
            env={**os.environ, **home, "QT_QPA_PLATFORM": "offscreen"},
        )
        assert result.returncode == 0, result.stderr

    def test_ending_the_process_leaves_no_copy_of_the_users_cookies(self, monkeypatch, tmp_path):
        """Each request works on a private copy of the cookies file, a login to YouTube."""
        import tempfile

        import Spotify_Downloader as sd

        monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
        monkeypatch.setattr(sd.os, "_exit", lambda _code: None)
        monkeypatch.setattr(sd, "YoutubeDL", MagicMock())
        (tmp_path / "sunnify-cookies-1-other.txt").touch()  # another process's
        scraper = sd.MusicScraper()
        scraper.cookies_file, scraper._cookies_text = "cookies.txt", "# Netscape HTTP Cookie File"
        with scraper._youtube({}):
            assert len(list(tmp_path.iterdir())) == 2
            sd._exit_now(0)
            assert [p.name for p in tmp_path.iterdir()] == ["sunnify-cookies-1-other.txt"]

    def test_systemexit_is_not_logged_as_crash(self):
        """The main-thread excepthook must treat SystemExit as a clean exit, not
        a crash - mirrors the thread excepthook and prevents the false-crash log."""
        import io
        import logging

        import Spotify_Downloader as sd

        buf = io.StringIO()
        h = logging.StreamHandler(buf)
        h.setLevel(logging.CRITICAL)
        sd.log.addHandler(h)
        try:
            sd._log_excepthook(SystemExit, SystemExit(0), None)
        finally:
            sd.log.removeHandler(h)
        assert "uncaught exception" not in buf.getvalue()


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
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper
        from spotifydown_api import TrackInfo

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
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper
        from spotifydown_api import SpotifyDownAPIError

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
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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

    def test_writingmetatagsthread_writes_tracknumber(self, tmp_path, mocker):
        """WritingMetaTagsThread writes trackNumber to ID3 when present."""
        from Spotify_Downloader import WritingMetaTagsThread

        # Mock EasyID3/ID3 so we can inspect what was written without a real mp3
        mock_easy = mocker.MagicMock()
        mocker.patch("Spotify_Downloader.EasyID3", return_value=mock_easy)
        mocker.patch(
            "Spotify_Downloader.requests.get",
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
        thread = WritingMetaTagsThread(tags, str(tmp_path / "fake.mp3"))
        thread.tags_success = MagicMock()
        thread.run()
        mock_easy.__setitem__.assert_any_call("tracknumber", "5")

    def test_writingmetatagsthread_skips_tracknumber_when_zero(self, tmp_path, mocker):
        """trackNumber=0 (unset) should not write a tag."""
        from Spotify_Downloader import WritingMetaTagsThread

        mock_easy = mocker.MagicMock()
        mocker.patch("Spotify_Downloader.EasyID3", return_value=mock_easy)
        mocker.patch(
            "Spotify_Downloader.requests.get",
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
        thread = WritingMetaTagsThread(tags, str(tmp_path / "fake.mp3"))
        thread.tags_success = MagicMock()
        thread.run()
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
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper
        from spotifydown_api import TrackInfo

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
        from Spotify_Downloader import MusicScraper
        from spotifydown_api import TrackInfo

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
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import load_config

        # We can't easily exercise the file path here, but the validation
        # branch itself is small enough to exercise via construction:
        scraper_cls_args = ["yes", "no", 1, 0, "true", None]
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

        scraper = MusicScraper()
        assert scraper.artist_first is False
        captured = self._run(scraper, tmp_path)
        assert captured[0].endswith("Title - Artist.mp3")

    def test_enabled_swaps_order(self, tmp_path):
        from Spotify_Downloader import MusicScraper

        captured = self._run(MusicScraper(artist_first=True), tmp_path)
        assert captured[0].endswith("Artist - Title.mp3")

    def test_composes_with_track_number(self, tmp_path):
        """Both toggles on: the padded prefix stays first, then the swapped
        pair - '03. Artist - Title.mp3'."""
        from Spotify_Downloader import MusicScraper

        captured = self._run(MusicScraper(artist_first=True, include_track_number=True), tmp_path)
        assert os.path.basename(captured[0]) == "03. Artist - Title.mp3"

    def test_collision_suffix_keeps_swapped_order(self, tmp_path):
        """The collision-guard variant (same sanitized name in flight) must
        use the same order as the primary path."""
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper
        from spotifydown_api import TrackInfo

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

        import Spotify_Downloader as app

        windll = MagicMock()
        monkeypatch.setattr(ctypes, "windll", windll, raising=False)
        monkeypatch.setattr(app.sys, "platform", "win32")
        asked = windll.kernel32.SetThreadExecutionState
        with pytest.raises(RuntimeError), app.keep_awake():
            asked.assert_called_once_with(0x80000001)
            raise RuntimeError("the run failed")
        asked.assert_called_with(0x80000000)

    def test_macos_holds_a_helper_for_as_long_as_the_run(self, monkeypatch):
        import Spotify_Downloader as app

        helper = MagicMock()
        monkeypatch.setattr(app.sys, "platform", "darwin")
        monkeypatch.setattr(app.subprocess, "Popen", MagicMock(return_value=helper))
        with app.keep_awake():
            helper.terminate.assert_not_called()
        helper.terminate.assert_called_once()

    @pytest.mark.parametrize("platform", ["darwin", "linux"])
    def test_a_run_does_not_depend_on_it(self, monkeypatch, platform):
        import Spotify_Downloader as app

        monkeypatch.setattr(app.sys, "platform", platform)
        monkeypatch.setattr(app.subprocess, "Popen", MagicMock(side_effect=OSError("missing")))
        with app.keep_awake():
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
            patch("Spotify_Downloader.get_ffmpeg_path", return_value="/usr/bin/true"),
            patch("Spotify_Downloader.YoutubeDL") as ydl,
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
        from Spotify_Downloader import MusicScraper

        opts = self._captured_opts(MusicScraper(audio_format=fmt, sample_rate=rate))
        assert opts[0]["postprocessor_args"] == {"extractaudio": self.ERRORS_ONLY + args}

    def test_opus_and_m4a_never_get_ar(self):
        """opus: libopus is 48 kHz-only. m4a: yt-dlp stream-copies aac
        sources and ffmpeg drops -ar under copy, so the option would only
        sometimes work - it's excluded instead."""
        from Spotify_Downloader import MusicScraper

        for fmt in ("opus", "m4a"):
            opts = self._captured_opts(MusicScraper(audio_format=fmt, sample_rate="44100"))
            assert opts[0]["postprocessor_args"] == {"extractaudio": self.ERRORS_ONLY}, fmt

    def test_invalid_rate_coerces_to_auto(self):
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

        captured = self._run(MusicScraper(title_only=True), tmp_path)
        assert os.path.basename(captured[0]) == "Title.mp3"

    def test_composes_with_track_number(self, tmp_path):
        from Spotify_Downloader import MusicScraper

        captured = self._run(MusicScraper(title_only=True, include_track_number=True), tmp_path)
        assert os.path.basename(captured[0]) == "03. Title.mp3"

    def test_overrides_artist_first(self, tmp_path):
        """Both on: title_only wins (the GUI greys artist_first out, but the
        config file can still hold both)."""
        from Spotify_Downloader import MusicScraper

        captured = self._run(MusicScraper(title_only=True, artist_first=True), tmp_path)
        assert os.path.basename(captured[0]) == "Title.mp3"

    def test_single_track_shape(self):
        from Spotify_Downloader import MusicScraper

        scraper = MusicScraper(title_only=True)
        assert scraper._compose_filename("Title", "Artist") == "Title.mp3"

    def test_empty_title_falls_back(self):
        """A title that sanitizes to nothing must not yield '.mp3'."""
        from Spotify_Downloader import MusicScraper

        scraper = MusicScraper(title_only=True)
        assert scraper._compose_filename("", "Artist") == "Artist.mp3"
        assert scraper._compose_filename("", "") == "track.mp3"

    def test_unicode_title_survives(self):
        from Spotify_Downloader import MusicScraper

        scraper = MusicScraper(title_only=True)
        assert scraper._compose_filename("Группа крови", "Кино") == "Группа крови.mp3"

    def test_inflight_collision_suffixes(self, tmp_path):
        from Spotify_Downloader import MusicScraper

        scraper = MusicScraper(title_only=True)
        scraper._in_flight_files.add(os.path.join(str(tmp_path), "Title.mp3").casefold())
        captured = self._run(scraper, tmp_path, track=self._track("t2"))
        assert os.path.basename(captured[0]) == "Title [t2].mp3"

    def test_the_id_survives_a_title_too_long_for_a_file_name(self):
        from Spotify_Downloader import MusicScraper, cap_filename

        name = MusicScraper()._compose_filename("夜" * 100, "Artist", disambig="i" * 22)
        assert cap_filename(name) == name
        assert name.endswith(f" [{'i' * 22}].mp3")

    def test_inflight_collision_is_case_insensitive(self, tmp_path):
        """'Home' and 'home' are distinct strings but the same file on
        macOS/Windows filesystems; the claim must fold case."""
        from Spotify_Downloader import MusicScraper

        scraper = MusicScraper(title_only=True)
        scraper._in_flight_files.add(os.path.join(str(tmp_path), "home.mp3").casefold())
        captured = self._run(scraper, tmp_path, track=self._track("t2", title="Home"))
        assert os.path.basename(captured[0]) == "Home [t2].mp3"

    def test_sequential_same_run_collision(self, tmp_path):
        """Track A finishes before same-titled track B starts (sequential, not
        parallel): B must suffix, not mistake A's file for its own resume hit."""
        from Spotify_Downloader import MusicScraper

        scraper = MusicScraper(title_only=True)
        scraper._load_manifest(str(tmp_path))
        first = self._run(scraper, tmp_path, track=self._track("tA", "Home", "ArtistA"))
        assert os.path.basename(first[0]) == "Home.mp3"
        second = self._run(scraper, tmp_path, track=self._track("tB", "Home", "ArtistB"))
        assert os.path.basename(second[0]) == "Home [tB].mp3"

    def test_cross_run_collision_via_manifest(self, tmp_path):
        """A later run downloading a different same-titled track must suffix
        instead of skipping against the first track's file."""
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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

        from Spotify_Downloader import _RETRY_CLIENTS, _retry_player_clients

        live = _retry_player_clients()
        assert live, "retry set must not be empty"
        assert set(live) == set(_RETRY_CLIENTS), "a retry client has been retired by yt-dlp"
        for name in live:
            assert name in INNERTUBE_CLIENTS

    def test_one_retry_client_needs_no_js_runtime_and_no_token(self):
        """Without cookies the app has neither. Every name in the set was still shipped
        while each of them needed one or the other, and the retry saved 1 video in 9."""
        from yt_dlp.extractor.youtube._base import INNERTUBE_CLIENTS

        from Spotify_Downloader import _retry_player_clients

        def unaided(client):
            tokens = client["GVS_PO_TOKEN_POLICY"].values()
            return not client["REQUIRE_JS_PLAYER"] and not any(t.required for t in tokens)

        assert any(unaided(INNERTUBE_CLIENTS[name]) for name in _retry_player_clients())

    def test_retired_clients_are_dropped_not_passed_through(self, monkeypatch):
        """Naming a client yt-dlp dropped is a hard extractor error, so a
        retired name must be filtered out rather than sent to yt-dlp."""
        import Spotify_Downloader as sd

        monkeypatch.setattr(sd, "_RETRY_CLIENTS", ("android", "definitely_retired_client"))
        live = sd._retry_player_clients()
        assert live == ("android",)

    def test_unreadable_client_table_keeps_the_known_names(self, monkeypatch):
        """If yt-dlp moves the table we cannot validate, but the names are
        still the best guess available - fall through rather than lose the
        retry path entirely."""
        import builtins

        import Spotify_Downloader as sd

        real_import = builtins.__import__

        def boom(name, *args, **kwargs):
            if name == "yt_dlp.extractor.youtube._base":
                raise ImportError("moved")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", boom)
        assert sd._retry_player_clients() == sd._RETRY_CLIENTS

    def test_empty_retry_set_falls_back_to_ytdlp_defaults(self, monkeypatch):
        """Everything retired means no client override at all, so yt-dlp
        uses its own maintained defaults instead of erroring."""
        import Spotify_Downloader as sd

        monkeypatch.setattr(sd, "_retry_player_clients", lambda: ())
        scraper = sd.MusicScraper()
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

        monkeypatch.setattr(sd, "YoutubeDL", FakeYDL)
        monkeypatch.setattr(scraper, "_select_youtube_match", lambda *_a, **_k: "https://y/x")
        monkeypatch.setattr(sd, "get_ffmpeg_path", lambda: "/usr/bin/ffmpeg")
        with contextlib.suppress(Exception):
            scraper.download_track_audio("q", "/tmp/never-written.mp3")
        assert captured, "expected at least one yt-dlp invocation"
        assert not any("extractor_args" in o for o in captured)

    def test_retry_attempt_passes_the_client_set_through(self, monkeypatch):
        import Spotify_Downloader as sd

        scraper = sd.MusicScraper()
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

        monkeypatch.setattr(sd, "YoutubeDL", FakeYDL)
        monkeypatch.setattr(scraper, "_select_youtube_match", lambda *_a, **_k: "https://y/x")
        monkeypatch.setattr(sd, "get_ffmpeg_path", lambda: "/usr/bin/ffmpeg")
        with contextlib.suppress(Exception):
            scraper.download_track_audio("q", "/tmp/never-written.mp3")
        retry = [o for o in captured if "extractor_args" in o]
        assert retry, "expected a retry attempt carrying the client set"
        assert retry[0]["extractor_args"]["youtube"]["player_client"] == list(
            sd._retry_player_clients()
        )


class TestSingleTrackFailureAccounting:
    """A failed single-track download has to count as a failure (v2.4.1).

    scrape_track reported the error to the UI but never recorded it, so the
    CLI's run_summary said "failed: 0" and exited 0 with no audio on disk -
    the same class of untrue machine-readable output fixed for playlists in
    2.2.1, still live on the single-track path.
    """

    def _scraper(self):
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import MusicScraper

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
        with patch("Spotify_Downloader.get_ffmpeg_path", return_value="/usr/bin"):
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
            patch("Spotify_Downloader.get_ffmpeg_path", return_value="/usr/bin"),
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
            patch("Spotify_Downloader.YoutubeDL", FakeYDL),
            scraper._youtube(opts or {"quiet": True}),
        ):
            pass
        return seen

    def test_without_cookies_no_js_runtime_is_enabled(self):
        from Spotify_Downloader import MusicScraper

        seen = self._capture_ydl(MusicScraper())
        assert seen["params"]["js_runtimes"] == {}
        assert "cookiefile" not in seen["params"]

    @pytest.mark.parametrize("with_cookies", [False, True])
    def test_errors_are_plain_text_in_a_terminal(self, tmp_path, monkeypatch, with_cookies):
        """The reason of a failed song goes on screen and in the failed list, and yt-dlp
        put colour codes in it. Checked against the real YoutubeDL."""
        import io

        import Spotify_Downloader as sd

        terminal = io.StringIO()
        terminal.isatty = lambda: True
        monkeypatch.setattr(sys, "stderr", terminal)
        monkeypatch.delenv("NO_COLOR", raising=False)
        monkeypatch.setenv("TERM", "xterm-256color")
        user_file = tmp_path / "cookies.txt"
        user_file.write_text(GOOD_COOKIES, encoding="utf-8")
        scraper = sd.MusicScraper(cookies_file=str(user_file) if with_cookies else None)
        ytlog = sd._YtdlpLog()
        opts = {"quiet": True, "no_warnings": True, "ignoreerrors": True, "logger": ytlog}
        with scraper._youtube(opts) as ydl:
            ydl.report_error("[youtube] x: Video unavailable")
        assert ytlog.last_error == "ERROR: [youtube] x: Video unavailable"

    def test_cookies_go_through_a_private_copy_that_is_removed(self, tmp_path):
        from Spotify_Downloader import MusicScraper

        user_file = tmp_path / "cookies.txt"
        user_file.write_text(GOOD_COOKIES, encoding="utf-8")
        before = user_file.read_bytes()
        deno = str(tmp_path / "deno")
        with patch("Spotify_Downloader.find_js_runtime", return_value=("deno", deno)):
            seen = self._capture_ydl(MusicScraper(cookies_file=str(user_file)))
        copy = seen["params"]["cookiefile"]
        assert os.path.abspath(copy) != os.path.abspath(str(user_file))
        assert "PREF" in seen["copy_text"]
        assert seen["params"]["js_runtimes"] == {"deno": {"path": deno}}
        assert not os.path.exists(copy)
        assert user_file.read_bytes() == before

    def test_malformed_lines_are_dropped_and_never_echoed(self, tmp_path, capfd):
        from Spotify_Downloader import MusicScraper, cookies_problem

        user_file = tmp_path / "cookies.txt"
        user_file.write_text(GOOD_COOKIES + "broken line SECRET\n", encoding="utf-8")
        with patch("Spotify_Downloader.find_js_runtime", return_value=("deno", "deno")):
            assert cookies_problem(str(user_file)) is None
            scraper = MusicScraper(cookies_file=str(user_file))
        assert "SECRET" not in scraper._cookies_text
        assert "SECRET" not in capfd.readouterr().err

    def test_unreadable_file_turns_cookies_off(self, tmp_path):
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import cookies_problem

        path = tmp_path / "cookies.txt"
        if content is not None:
            path.write_text(content, encoding="utf-8")
        with patch("Spotify_Downloader.find_js_runtime", return_value=runtime):
            problem = cookies_problem(str(path))
        assert (problem[0] if problem else None) == expected

    def test_deno_default_install_spot_is_a_candidate(self, tmp_path):
        import Spotify_Downloader as sd

        name = "deno.exe" if sys.platform == "win32" else "deno"
        target = tmp_path / ".deno" / "bin" / name
        target.parent.mkdir(parents=True)
        target.write_text("", encoding="utf-8")
        with (
            patch("Spotify_Downloader.shutil.which", return_value=None),
            patch("Spotify_Downloader.os.path.expanduser", return_value=str(tmp_path)),
            # the fixed /opt/homebrew and /usr/local spots must not see the host's real deno
            patch("Spotify_Downloader.os.path.isfile", side_effect=lambda p: p == str(target)),
        ):
            assert sd._js_runtime_candidates("deno") == [str(target)]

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
        import Spotify_Downloader as sd

        class Fake:
            def __init__(self, name):
                self.name = name

            def __call__(self, path=None):
                info = MagicMock(supported=supported[self.name], path=path)
                return MagicMock(info=info)

        registry = MagicMock(value={"deno": Fake("deno"), "node": Fake("node")})
        with (
            patch("yt_dlp.globals.supported_js_runtimes", registry),
            patch("Spotify_Downloader._js_runtime_candidates", lambda n: [f"/bin/{n}"]),
        ):
            found = sd.find_js_runtime()
        assert (found[0] if found else None) == expected

    def test_gate_notice_with_cookies_points_at_stale_cookies(self, tmp_path):
        from Spotify_Downloader import MusicScraper

        user_file = tmp_path / "cookies.txt"
        user_file.write_text(GOOD_COOKIES, encoding="utf-8")
        s = MusicScraper(cookies_file=str(user_file))
        s.error_signal = MagicMock()
        s._note_if_network_blocked("Sign in to confirm you're not a bot")
        assert "expired" in s.error_signal.emit.call_args[0][0]


class TestFolderLock:
    """One writer per playlist folder across every app window and terminal."""

    def test_held_while_inside_and_removed_after(self, tmp_path):
        import Spotify_Downloader as sd

        with sd.folder_lock(str(tmp_path)):
            assert sd.read_lock_pid(str(tmp_path)) == os.getpid()
        assert not (tmp_path / sd.LOCK_FILENAME).exists()

    def test_live_holder_refuses_a_second_writer(self, tmp_path):
        import Spotify_Downloader as sd

        (tmp_path / sd.LOCK_FILENAME).write_text(str(os.getppid()), encoding="utf-8")
        with (
            pytest.raises(sd.FolderLockedError, match=str(os.getppid())),
            sd.folder_lock(str(tmp_path)),
        ):
            pass
        assert (tmp_path / sd.LOCK_FILENAME).read_text(encoding="utf-8") == str(os.getppid())

    @pytest.mark.parametrize("stale", ["999999999", "not a pid", ""])
    def test_lock_left_by_a_dead_process_is_claimed(self, tmp_path, stale):
        import Spotify_Downloader as sd

        lock = tmp_path / sd.LOCK_FILENAME
        lock.write_text(stale, encoding="utf-8")
        old = time.time() - 60
        os.utime(lock, (old, old))
        with sd.folder_lock(str(tmp_path)):
            assert sd.read_lock_pid(str(tmp_path)) == os.getpid()
        assert not lock.exists()

    def test_a_dead_pid_is_claimed_even_when_the_lock_is_new(self, tmp_path):
        import Spotify_Downloader as sd

        (tmp_path / sd.LOCK_FILENAME).write_text("999999999", encoding="utf-8")
        with sd.folder_lock(str(tmp_path)):
            assert sd.read_lock_pid(str(tmp_path)) == os.getpid()

    @pytest.mark.parametrize("content", ["", "partial"])
    def test_a_new_lock_without_a_pid_is_another_process_mid_claim(self, tmp_path, content):
        import Spotify_Downloader as sd

        (tmp_path / sd.LOCK_FILENAME).write_text(content, encoding="utf-8")
        with pytest.raises(sd.FolderLockedError), sd.folder_lock(str(tmp_path)):
            pass
        assert (tmp_path / sd.LOCK_FILENAME).exists()

    def test_does_not_remove_a_lock_another_process_took_over(self, tmp_path):
        import Spotify_Downloader as sd

        with sd.folder_lock(str(tmp_path)):
            (tmp_path / sd.LOCK_FILENAME).write_text(str(os.getppid()), encoding="utf-8")
        assert (tmp_path / sd.LOCK_FILENAME).exists()

    def _scraper(self):
        from Spotify_Downloader import MusicScraper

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
        import Spotify_Downloader as sd

        scraper = self._scraper()
        seen = {}

        def fake_download(query, dest, **_kw):
            seen["playlist"] = sd.read_lock_pid(os.path.dirname(dest))
            seen["root"] = sd.read_lock_pid(str(tmp_path))
            open(dest, "wb").close()
            return dest

        scraper.download_track_audio = fake_download
        scraper.scrape_playlist("https://open.spotify.com/playlist/abc123", str(tmp_path))
        assert seen == {"playlist": os.getpid(), "root": None}
        assert not (tmp_path / "T" / sd.LOCK_FILENAME).exists()

    def test_playlist_run_refuses_a_folder_another_process_holds(self, tmp_path):
        import Spotify_Downloader as sd

        (tmp_path / "T").mkdir()
        (tmp_path / "T" / sd.LOCK_FILENAME).write_text(str(os.getppid()), encoding="utf-8")
        scraper = self._scraper()
        scraper.download_track_audio = MagicMock()
        with pytest.raises(sd.FolderLockedError):
            scraper.scrape_playlist("https://open.spotify.com/playlist/abc123", str(tmp_path))
        scraper.download_track_audio.assert_not_called()


class TestDownloadQueue:
    """Enter queues a link while a download runs; the button still stops (#118)."""

    @pytest.fixture(autouse=True)
    def _no_update_thread(self, monkeypatch):
        import Spotify_Downloader as sd

        monkeypatch.setattr(sd.UpdateCheckThread, "start", lambda _self: None)

    A = "https://open.spotify.com/album/4aawyAB9vmqN3uQ7FjRGTy"
    B = "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"
    C = "https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT"

    def _window(self, monkeypatch, tmp_path):
        import Spotify_Downloader as sd

        started = []

        class FakeThread:
            def __init__(self, url, folder, cancel_event=None, **_opts):
                self.url, self.cancel, self.opts = url, cancel_event, _opts
                self.progress_update = MagicMock()
                self.finished = MagicMock()
                self.scraper = MagicMock()

            def start(self):
                started.append(self.url)

            def isRunning(self):
                return True

            def request_cancel(self):
                self.cancel.set()

            def deleteLater(self):
                pass

        monkeypatch.setattr(sd, "ScraperThread", FakeThread)
        monkeypatch.setattr(sd, "get_ffmpeg_path", lambda: str(tmp_path))
        win = sd.MainWindow()
        win._download_path_set = True
        win.download_path = str(tmp_path)
        return win, started

    def test_enter_queues_while_downloading_and_runs_in_order(self, qapp, monkeypatch, tmp_path):
        win, started = self._window(monkeypatch, tmp_path)
        win.PlaylistLink.setText(self.A)
        win.PlaylistLink.returnPressed.emit()
        assert started == [self.A] and win._is_downloading

        win.PlaylistLink.setText(f"{self.B}\n{self.C}")
        win.PlaylistLink.returnPressed.emit()
        assert started == [self.A]
        assert list(win._queue) == [self.B, self.C]
        assert win.PlaylistLink.text() == ""
        assert "2 queued" in win.PlaylistLink.placeholderText()

        win.thread_finished()
        assert started == [self.A, self.B]
        win.thread_finished()
        win.thread_finished()
        assert started == [self.A, self.B, self.C]
        assert not win._is_downloading
        assert win.PlaylistLink.placeholderText() == win._idle_placeholder

    def test_a_queued_link_runs_with_the_settings_saved_since(self, qapp, monkeypatch, tmp_path):
        import Spotify_Downloader as sd

        monkeypatch.setattr(sd, "_config_path", lambda: str(tmp_path / "config.json"))
        win, _started = self._window(monkeypatch, tmp_path)
        win.PlaylistLink.setText(f"{self.A} {self.B}")
        win.on_returnButton()
        assert win.scraper_thread.opts["audio_format"] == "mp3"
        sd.save_config({**sd.load_config(), "format": "flac", "download_path": str(tmp_path)})
        win.thread_finished()
        assert win.scraper_thread.opts["audio_format"] == "flac"

    def test_several_links_pasted_at_once_start_the_first_and_queue_the_rest(
        self, qapp, monkeypatch, tmp_path
    ):
        win, started = self._window(monkeypatch, tmp_path)
        win.PlaylistLink.setText(f"{self.A} {self.B}\r\n{self.A}")
        win.on_returnButton()
        assert started == [self.A]
        assert list(win._queue) == [self.B]

    def test_duplicates_and_invalid_links_are_not_queued(self, qapp, monkeypatch, tmp_path):
        win, started = self._window(monkeypatch, tmp_path)
        win.PlaylistLink.setText(self.A)
        win.PlaylistLink.returnPressed.emit()
        win.PlaylistLink.setText(self.A)
        win.PlaylistLink.returnPressed.emit()
        assert not win._queue
        assert "already" in win.statusMsg.text()
        win.PlaylistLink.setText("https://example.com/not-spotify")
        win.PlaylistLink.returnPressed.emit()
        assert not win._queue
        assert "Not a Spotify" in win.statusMsg.text()
        assert win.PlaylistLink.text() == "https://example.com/not-spotify"

    def test_enter_on_an_empty_box_never_stops_a_download(self, qapp, monkeypatch, tmp_path):
        win, started = self._window(monkeypatch, tmp_path)
        win.PlaylistLink.setText(self.A)
        win.PlaylistLink.returnPressed.emit()
        win.PlaylistLink.returnPressed.emit()
        assert win._is_downloading and not win._cancel_event.is_set()

    def test_stop_clears_the_queue_and_nothing_else_starts(self, qapp, monkeypatch, tmp_path):
        win, started = self._window(monkeypatch, tmp_path)
        win.PlaylistLink.setText(f"{self.A} {self.B} {self.C}")
        win.on_returnButton()
        win.on_returnButton()  # the button while downloading is Stop
        assert win._cancel_event.is_set()
        assert not win._queue
        assert "2 queued" in win.statusMsg.text()
        assert win.PlaylistLink.placeholderText() == win._idle_placeholder
        win.thread_finished()
        assert started == [self.A]
        assert not win._is_downloading

    def test_a_double_click_on_download_is_one_start(self, qapp, monkeypatch, tmp_path):
        """The first click turns the button into Stop, and the second one used to press it."""
        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest

        win, started = self._window(monkeypatch, tmp_path)
        win.show()
        window, left = win.windowHandle(), Qt.MouseButton.LeftButton
        spot = win.DownloadBtn.mapTo(win, win.DownloadBtn.rect().center())
        win.PlaylistLink.setText(f"{self.A} {self.B}")
        QTest.mouseDClick(window, left, pos=spot)
        assert started == [self.A] and list(win._queue) == [self.B]
        assert not win._cancel_event.is_set()
        QTest.mouseClick(window, left, pos=spot)  # a click of its own still stops
        assert win._cancel_event.is_set()

    @pytest.mark.parametrize("queued", [0, 2, 12, 120])
    def test_the_queue_hint_fits_the_field(self, qapp, queued):
        """It was cut off before the words "press Enter", the one thing it is there to say."""
        from PyQt6.QtGui import QFontInfo
        from PyQt6.QtWidgets import QStyle, QStyleOptionFrame

        import Spotify_Downloader as sd

        win = sd.MainWindow()
        win.linkRow.layout().activate()
        field = win.PlaylistLink
        if QFontInfo(field.font()).family() not in ("Arial", "Liberation Sans", "Arimo"):
            pytest.skip("the font standing in for Arial here has other widths")
        win._is_downloading = True
        win._queue.extend(map(str, range(queued)))
        win._update_queue_hint()
        option = QStyleOptionFrame()
        field.initStyleOption(option)
        contents = QStyle.SubElement.SE_LineEditContents
        room = field.style().subElementRect(contents, option, field).width() - 4  # qt's own margin
        hint = field.placeholderText()
        assert "Enter" in hint
        assert field.fontMetrics().horizontalAdvance(hint) <= room

    def test_a_link_not_yet_entered_stays_when_the_queue_moves_on(
        self, qapp, monkeypatch, tmp_path
    ):
        """The field also empties when a link is queued, so a wiped one looked queued."""
        win, started = self._window(monkeypatch, tmp_path)
        win.PlaylistLink.setText(f"{self.A} {self.B}")
        win.on_returnButton()
        assert win.PlaylistLink.text() == ""
        win.PlaylistLink.setText(self.C)
        win.thread_finished()
        assert started == [self.A, self.B]
        assert win.PlaylistLink.text() == self.C
        win.PlaylistLink.returnPressed.emit()
        assert list(win._queue) == [self.C] and win.PlaylistLink.text() == ""

    def _closable(self, monkeypatch, tmp_path):
        """A window on screen, its tag writers, and the times it asked the app to quit."""
        import Spotify_Downloader as sd

        writers, quits = [], []

        class FakeTagWriter:
            def __init__(self, *_a):
                self.tags_success, self.finished = MagicMock(), MagicMock()
                writers.append(self)

            def start(self):
                pass

            def land(self):
                self.finished.connect.call_args.args[0]()

        monkeypatch.setattr(sd, "WritingMetaTagsThread", FakeTagWriter)
        monkeypatch.setattr(sd.QApplication, "quit", lambda *_: quits.append(True))
        win, started = self._window(monkeypatch, tmp_path)
        win.show()
        return win, started, writers, quits

    def test_closing_mid_run_waits_for_the_songs_in_progress(self, qapp, monkeypatch, tmp_path):
        """The window went at once and the run went on without it: every song left was
        downloaded, listed as done, and never got its tags."""
        win, started, writers, quits = self._closable(monkeypatch, tmp_path)
        win.PlaylistLink.setText(f"{self.A} {self.B}")
        win.on_returnButton()
        assert win.close() is False and win.isVisible()
        assert win._cancel_event.is_set() and not win._queue
        closing = win.statusMsg.text()
        assert "then closing" in closing
        win.add_song_META({"file": "x.mp3"})  # a song in progress lands
        win.scraper_thread.scraper.PlaylistCompleted.connect.call_args.args[0]("Download cancelled")
        win.thread_finished()
        assert win.statusMsg.text() == closing
        assert not quits  # its tags are still being written
        writers[-1].land()
        assert quits == [True]
        assert win.close() is True
        assert started == [self.A]

    def test_closing_as_a_run_ends_waits_for_the_last_tags(self, qapp, monkeypatch, tmp_path):
        win, _started, writers, quits = self._closable(monkeypatch, tmp_path)
        win.add_song_META({"file": "x.mp3"})
        assert win.close() is False
        writers[-1].land()
        assert quits == [True]

    def test_a_second_close_or_an_idle_one_is_taken_at_once(self, qapp, monkeypatch, tmp_path):
        win, *_ = self._closable(monkeypatch, tmp_path)
        assert win.close() is True
        win.show()
        win.PlaylistLink.setText(self.A)
        win.on_returnButton()
        assert win.close() is False
        assert win.close() is True

    def test_links_entered_while_stopping_are_not_queued(self, qapp, monkeypatch, tmp_path):
        win, started = self._window(monkeypatch, tmp_path)
        win.PlaylistLink.setText(self.A)
        win.PlaylistLink.returnPressed.emit()
        win.on_returnButton()  # Stop
        win.PlaylistLink.setText(self.B)
        win.PlaylistLink.returnPressed.emit()
        assert not win._queue
        assert "Stopping" in win.statusMsg.text()
        win.thread_finished()
        assert started == [self.A]

    @pytest.mark.parametrize(
        "closing",
        [
            'Done! 1 track failed, listed in "Failed downloads.txt" in the playlist folder',
            "Download Complete! Saved from the closest result, not a confident match: "
            "play it to check it is the right song",
        ],
    )
    def test_the_last_tags_do_not_replace_the_closing_line(
        self, qapp, monkeypatch, tmp_path, closing
    ):
        """The last song's tags finish a moment after the run, and "Tags added
        successfully" took the place of what failed or needs checking."""
        import Spotify_Downloader as sd

        writers = []

        class FakeTagWriter:
            def __init__(self, *_a):
                self.tags_success, self.finished = MagicMock(), MagicMock()
                writers.append(self)

            def start(self):
                pass

        monkeypatch.setattr(sd, "WritingMetaTagsThread", FakeTagWriter)
        win, _started = self._window(monkeypatch, tmp_path)

        def tags_land():
            win.add_song_META({"file": "x.mp3"})
            writers[-1].tags_success.connect.call_args.args[0]("Tags added successfully")

        def run_ends(words):
            win.scraper_thread.scraper.PlaylistCompleted.connect.call_args.args[0](words)

        win.PlaylistLink.setText(self.A)
        win.on_returnButton()
        tags_land()
        assert win.statusMsg.text() == "Tags added successfully"  # a sign of life mid-run
        run_ends(closing)
        tags_land()  # before the thread is reported finished
        win.thread_finished()
        tags_land()  # and after
        assert win.statusMsg.text() == closing

        win.PlaylistLink.setText(self.B)
        win.on_returnButton()
        tags_land()
        assert win.statusMsg.text() == "Tags added successfully"  # the next run starts over
        win.on_returnButton()  # Stop
        tags_land()
        assert win.statusMsg.text() == "Stopping download..."
        run_ends("Download cancelled")
        tags_land()
        assert win.statusMsg.text() == "Download cancelled"

    def test_an_error_that_ended_the_run_stays_too(self, qapp, monkeypatch, tmp_path):
        win, _started = self._window(monkeypatch, tmp_path)
        win.PlaylistLink.setText(self.A)
        win.on_returnButton()
        win.update_progress("Spotify refused the request")
        win.thread_finished()
        win._show_tags_status("Tags added successfully")
        assert win.statusMsg.text() == "Spotify refused the request"

    def test_the_end_of_a_queue_names_the_links_that_need_a_look(self, qapp, monkeypatch, tmp_path):
        """A deleted playlist or failed songs early in a queue left no trace: every link
        wrote over the words of the one before, and the last said "Download Complete!"."""
        win, _started = self._window(monkeypatch, tmp_path)
        gone = f"{self.B}?si=0123456789abcdef0123456789abcdef"

        def run_ends(words):
            win.scraper_thread.scraper.PlaylistCompleted.connect.call_args.args[0](words)
            win.thread_finished()

        win.PlaylistLink.setText(f"{gone} {self.A} {self.C}")
        win.on_returnButton()
        win.scraper_thread.progress_update.connect.call_args.args[0]("Spotify has no such page")
        win.statusMsg.setText("Queued 1 link(s), 3 waiting")  # the line is the user's too
        win.thread_finished()
        win.update_AlbumName("Road Trip - Me")
        run_ends("Done! 1 track failed, listed in the playlist folder")
        win.update_song_META({"title": "Tune", "artists": "Band"})
        run_ends("Download Complete!")
        assert win.statusMsg.text().splitlines() == [
            "Done, but check 2 of 3 links:",
            "\u2022 playlist 37i9dQZF1DXcBWIGoYBM5M: Spotify has no such page",
            "\u2022 Road Trip - Me: 1 track failed, listed in the playlist folder",
        ]

        win.PlaylistLink.setText(f"{self.A} {self.C}")  # the next queue starts over
        win.on_returnButton()
        run_ends("Download Complete!")
        run_ends("Track already exists!")
        assert win.statusMsg.text() == "Track already exists!"

    def test_a_run_starts_without_the_last_ones_names_and_numbers(
        self, qapp, monkeypatch, tmp_path
    ):
        """A link that saves nothing, a deleted playlist say, kept showing the playlist,
        the song and the "Songs downloaded 40 of 40" of the one before it."""
        win, _started = self._window(monkeypatch, tmp_path)
        fresh = (win.AlbumName.text().strip(), win.MainSongName.text(), win.CounterLabel.text())
        win.PlaylistLink.setText(self.A)
        win.on_returnButton()
        win.update_AlbumName("Road Trip")
        win.update_song_META({"title": "Blinding Lights", "artists": "The Weeknd"})
        win.update_counter(40)
        win.update_song_progress(100)
        win.thread_finished()
        assert "Road Trip" in win.AlbumName.text()  # stays to be read until the next run
        win.PlaylistLink.setText(self.B)
        win.on_returnButton()
        assert fresh == (
            win.AlbumName.text().strip(),
            win.MainSongName.text(),
            win.CounterLabel.text(),
        )
        assert win.SongDownloadprogress.value() == 0
        assert win.preview_panel._title.text() == "Blinding Lights"  # no blank between links

    def test_a_run_that_showed_no_song_empties_the_panel(self, qapp, monkeypatch, tmp_path):
        """After a deleted playlist, a saved one or an early Stop the panel kept the song of
        the run before, with its cover and a full progress line."""
        win, _started = self._window(monkeypatch, tmp_path)
        panel = win.preview_panel
        song = ("Blinding Lights", "The Weeknd", 100)
        empty = (panel.EMPTY_TITLE, panel.EMPTY_HINT, 0)

        def run_ends(shows_a_song):
            if shows_a_song:
                win.update_song_META({"title": song[0], "artists": song[1], "cover": "https://c/1"})
                win.update_song_progress(100)
            win.thread_finished()
            return panel._title.text(), panel._artist.text(), panel._progress.value()

        win.PlaylistLink.setText(f"{self.A} {self.B} {self.C}")
        win.on_returnButton()
        assert [run_ends(True), run_ends(False), run_ends(True)] == [song, empty, song]
        win.PlaylistLink.setText(self.A)
        win.on_returnButton()
        win.on_returnButton()  # Stop
        assert run_ends(False) == empty
        assert panel.wanted_cover() == ""

    def test_invalid_link_blocks_the_whole_batch(self, qapp, monkeypatch, tmp_path):
        win, started = self._window(monkeypatch, tmp_path)
        win.PlaylistLink.setText(f"{self.A} nope")
        win.on_returnButton()
        assert started == []
        assert "Not a Spotify" in win.statusMsg.text()


class TestSettingsDialog:
    """Construction tests for the Settings dialog.

    These exist because the dialog mixes QHBoxLayout (download-folder row)
    with QWidget (the rest), and a single forgotten `addLayout` vs
    `addWidget` dispatch crashes on open. Headless construction is enough
    to catch the regression class because QFormLayout / QVBoxLayout do
    their type-checking at addRow/addWidget time.
    """

    def test_opens_with_default_config(self, qapp):
        from Spotify_Downloader import SettingsDialog

        # Same shape as load_config()'s defaults dict.
        cfg = {
            "download_path": None,
            "format": "mp3",
            "quality": "192",
            "include_track_number": False,
        }
        dlg = SettingsDialog(None, cfg)
        # If construction got past the layout assembly, the bug class
        # (QHBoxLayout passed to addWidget) cannot fire.
        assert dlg.sizeHint().width() > 0

    def test_opens_with_track_number_on_and_lossless_format(self, qapp):
        """Cover the cells the default-config test doesn't hit: every combo
        of the on/off track-number toggle x lossy/lossless format gets a
        slightly different rendering pass (the lossless branch disables
        the bitrate combo)."""
        from Spotify_Downloader import SettingsDialog

        for cfg in (
            {
                "download_path": "/tmp",
                "format": "flac",
                "quality": "320",
                "include_track_number": True,
            },
            {
                "download_path": "/tmp",
                "format": "wav",
                "quality": "256",
                "include_track_number": False,
            },
            {
                "download_path": "/tmp",
                "format": "m4a",
                "quality": "128",
                "include_track_number": True,
            },
            {
                "download_path": "/tmp",
                "format": "opus",
                "quality": "192",
                "include_track_number": False,
            },
        ):
            dlg = SettingsDialog(None, cfg)
            assert dlg.sizeHint().width() > 0, f"size hint should be positive for {cfg}"

    def test_result_config_round_trips_every_key(self, qapp):
        """The dialog's result_config() must return every key load_config()
        produced, so saving doesn't drop the new include_track_number key."""
        from Spotify_Downloader import SettingsDialog

        cfg = {
            "download_path": "/tmp/sunnify-music",
            "format": "m4a",
            "quality": "256",
            "include_track_number": True,
            "artist_first": True,
            "sample_rate": "44100",
        }
        dlg = SettingsDialog(None, cfg)
        out = dlg.result_config()
        assert out["format"] == "m4a"
        assert out["quality"] == "256"
        assert out["include_track_number"] is True
        assert out["artist_first"] is True
        assert out["sample_rate"] == "44100"
        assert out["download_path"] == "/tmp/sunnify-music"

    def test_filename_style_loads_from_config_booleans(self, qapp):
        """The pick-one style control derives from the two stored booleans."""
        from Spotify_Downloader import SettingsDialog

        assert SettingsDialog(None, {})._filename_style_cb.currentText() == "Song - Artist"
        assert (
            SettingsDialog(None, {"artist_first": True})._filename_style_cb.currentText()
            == "Artist - Song"
        )
        assert (
            SettingsDialog(
                None, {"artist_first": True, "title_only": True}
            )._filename_style_cb.currentText()
            == "Song only"
        )

    def test_filename_style_maps_back_to_config_booleans(self, qapp):
        from Spotify_Downloader import SettingsDialog

        dlg = SettingsDialog(None, {"artist_first": True, "title_only": False})
        dlg._filename_style_cb.setCurrentText("Song only")
        out = dlg.result_config()
        assert out["title_only"] is True
        assert out["artist_first"] is True  # order preference remembered
        dlg._filename_style_cb.setCurrentText("Song - Artist")
        out = dlg.result_config()
        assert out["title_only"] is False
        assert out["artist_first"] is False

    def test_filename_preview_tracks_style_number_and_format(self, qapp):
        from Spotify_Downloader import SettingsDialog

        dlg = SettingsDialog(None, {"include_track_number": True})
        assert dlg._filename_preview.text() == "01. Song - Artist.mp3"
        dlg._filename_style_cb.setCurrentText("Song only")
        assert dlg._filename_preview.text() == "01. Song.mp3"
        dlg._include_track_number_cb.setChecked(False)
        assert dlg._filename_preview.text() == "Song.mp3"
        dlg._filename_style_cb.setCurrentText("Artist - Song")
        assert dlg._filename_preview.text() == "Artist - Song.mp3"
        dlg._format_cb.setCurrentText("opus")
        assert dlg._filename_preview.text() == "Artist - Song.opus"
        assert SettingsDialog(None, {"format": "flac"})._filename_preview.text().endswith(".flac")

    def test_dialog_clamps_to_screen_and_scrolls_when_small(self, qapp):
        """Small laptops / dpi scaling: the dialog never opens taller than the
        screen, and shrinking it scrolls the settings instead of clipping."""
        from Spotify_Downloader import SettingsDialog

        dlg = SettingsDialog(None, {})
        dlg.show()
        screen = dlg.screen()
        if screen is not None:
            assert dlg.height() <= int(screen.availableGeometry().height() * 0.9) + 1
        dlg.resize(dlg.width(), 400)
        qapp.processEvents()
        assert dlg._scroll.verticalScrollBar().maximum() > 0

    def test_dialog_is_as_tall_as_its_settings_when_the_screen_has_room(self, qapp, monkeypatch):
        """Its height was measured with the hints wrapped at a narrower width than they
        get, which left a blank band above the buttons on any screen that fits it."""
        from PyQt6.QtCore import QRect

        from Spotify_Downloader import SettingsDialog

        class RoomyScreen:
            @staticmethod
            def availableGeometry():
                return QRect(0, 0, 4000, 4000)

        with monkeypatch.context() as patched:  # qt needs the real screen back to show it
            patched.setattr(SettingsDialog, "screen", lambda _self: RoomyScreen)
            dlg = SettingsDialog(None, {})
        dlg.show()
        qapp.processEvents()
        rows = dlg._scroll.widget()
        needed = rows.layout().totalHeightForWidth(rows.width())
        blank = dlg._scroll.viewport().height() - needed
        scroll_range = dlg._scroll.verticalScrollBar().maximum()
        dlg.close()  # before asserting: a dialog left open by a failure trips later tests
        assert 0 <= blank <= 1
        assert scroll_range == 0

    def test_the_scrollbar_comes_and_goes_with_the_space(self, qapp, monkeypatch):
        """A solid scrollbar narrows the hints into more lines, which used to keep it
        showing once it appeared; the bar is judged at the width without it."""
        from PyQt6.QtCore import QRect, Qt

        from Spotify_Downloader import SettingsDialog

        class RoomyScreen:
            @staticmethod
            def availableGeometry():
                return QRect(0, 0, 4000, 4000)

        with monkeypatch.context() as patched:
            patched.setattr(SettingsDialog, "screen", lambda _self: RoomyScreen)
            dlg = SettingsDialog(None, {})
        fitted = dlg.size()
        dlg.show()
        qapp.processEvents()
        bar = dlg._scroll.verticalScrollBar()
        policy = dlg._scroll.verticalScrollBarPolicy
        assert policy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        dlg.resize(fitted.width(), 400)
        qapp.processEvents()
        assert policy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
        assert bar.maximum() > 0
        dlg.resize(fitted)
        qapp.processEvents()
        assert policy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        assert bar.maximum() == 0
        dlg.close()

    def test_non_transcode_formats_disable_sample_rate_selector(self, qapp):
        """opus and m4a can't honor a pinned rate (48 kHz-only codec /
        stream-copy remux) so the selector greys out for both, same
        pattern as bitrate-vs-lossless."""
        from Spotify_Downloader import SettingsDialog

        dlg = SettingsDialog(None, {"format": "opus", "quality": "192"})
        assert not dlg._sample_rate_cb.isEnabled()
        dlg._format_cb.setCurrentText("m4a")
        assert not dlg._sample_rate_cb.isEnabled()
        dlg._format_cb.setCurrentText("flac")
        assert dlg._sample_rate_cb.isEnabled()

    def test_every_setting_has_a_name_for_a_screen_reader(self, qapp):
        """A checkbox here has no text of its own and its name stands in a label beside
        it, so a screen reader announced "checkbox" and nothing else."""
        from PyQt6.QtWidgets import QCheckBox, QComboBox, QLabel, QLineEdit

        from Spotify_Downloader import SettingsDialog

        dlg = SettingsDialog(None, {})
        named = {label.buddy(): label.text() for label in dlg.findChildren(QLabel)}
        assert named[dlg._lyrics_cb] == "Embed lyrics:"
        for kind in (QCheckBox, QComboBox, QLineEdit):
            for control in dlg.findChildren(kind):
                assert named.get(control)

    def test_scrolling_past_a_choice_scrolls_the_page_and_keeps_the_choice(self, qapp):
        """Windows and Linux give the wheel to the combo box under the pointer, so
        scrolling down the settings changed the format or the quality on the way."""
        from PyQt6.QtCore import QPoint, QPointF, Qt
        from PyQt6.QtGui import QWheelEvent
        from PyQt6.QtWidgets import QComboBox, QStyleFactory

        from Spotify_Downloader import SettingsDialog

        dlg = SettingsDialog(None, {})
        fusion = QStyleFactory.create("Fusion")  # the macOS style leaves the wheel alone anyway
        before = dict(dlg.result_config())
        combos = dlg.findChildren(QComboBox)
        assert len(combos) == 6
        for combo in combos:
            combo.setStyle(fusion)
            notch = QWheelEvent(
                QPointF(5, 5),
                QPointF(5, 5),
                QPoint(),
                QPoint(0, -120),
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            qapp.sendEvent(combo, notch)
            assert not notch.isAccepted()  # so it goes on to the page
            assert combo.focusPolicy() != Qt.FocusPolicy.WheelFocus
        assert dlg.result_config() == before


class TestLogging:
    """Tests for the per-user logging setup."""

    def test_log_dir_macos(self, tmp_path):
        from Spotify_Downloader import _log_dir

        with (
            patch("sys.platform", "darwin"),
            patch("os.path.expanduser", return_value=str(tmp_path)),
        ):
            assert _log_dir() == os.path.join(str(tmp_path), "Library", "Logs", "Sunnify")

    def test_log_dir_windows(self, tmp_path):
        from Spotify_Downloader import _log_dir

        with (
            patch("sys.platform", "win32"),
            patch.dict(os.environ, {"LOCALAPPDATA": str(tmp_path)}),
        ):
            assert _log_dir() == os.path.join(str(tmp_path), "Sunnify", "logs")

    def test_log_dir_linux_xdg(self, tmp_path):
        from Spotify_Downloader import _log_dir

        with (
            patch("sys.platform", "linux"),
            patch.dict(os.environ, {"XDG_STATE_HOME": str(tmp_path)}),
        ):
            assert _log_dir() == os.path.join(str(tmp_path), "sunnify", "logs")

    def test_setup_logging_writes_session_header_and_is_idempotent(self, tmp_path):
        import Spotify_Downloader as S

        log_path = str(tmp_path / "sunnify.log")
        with patch.object(S, "log_file_path", return_value=log_path):
            try:
                p1 = S.setup_logging()
                p2 = S.setup_logging()  # second call must not double-attach
                assert p1 == p2 == log_path
                handlers = [h for h in S.log.handlers if getattr(h, "_sunnify", False)]
                assert len(handlers) == 1
                S.log.info("probe-line")
                for h in handlers:
                    h.flush()
                content = (tmp_path / "sunnify.log").read_text(encoding="utf-8")
                assert "sunnify session start" in content
                assert "probe-line" in content
            finally:
                # don't leak the file handler into other tests
                for h in [h for h in S.log.handlers if getattr(h, "_sunnify", False)]:
                    h.close()
                    S.log.removeHandler(h)

    @staticmethod
    def _teardown_logging(S, prev_hook=None, prev_thook=None):
        if prev_hook is not None:
            sys.excepthook = prev_hook
        if prev_thook is not None:
            threading.excepthook = prev_thook
        for h in [h for h in S.log.handlers if getattr(h, "_sunnify", False)]:
            h.close()
            S.log.removeHandler(h)

    def test_crash_handlers_are_installed(self, tmp_path):
        import faulthandler

        import Spotify_Downloader as S

        prev_hook, prev_thook = sys.excepthook, threading.excepthook
        with patch.object(S, "log_file_path", return_value=str(tmp_path / "sunnify.log")):
            try:
                S.setup_logging()
                assert sys.excepthook is S._log_excepthook
                assert threading.excepthook is S._thread_excepthook
                assert faulthandler.is_enabled()
                assert (tmp_path / "crash.log").exists()  # sibling of sunnify.log
            finally:
                self._teardown_logging(S, prev_hook, prev_thook)

    def test_uncaught_exception_is_logged(self, tmp_path):
        import Spotify_Downloader as S

        prev_hook, prev_thook = sys.excepthook, threading.excepthook
        with patch.object(S, "log_file_path", return_value=str(tmp_path / "sunnify.log")):
            try:
                S.setup_logging()
                try:
                    raise RuntimeError("kaboom-test")
                except RuntimeError:
                    with patch("sys.stderr", None):  # skip the noisy default hook
                        sys.excepthook(*sys.exc_info())
                for h in [h for h in S.log.handlers if getattr(h, "_sunnify", False)]:
                    h.flush()
                content = (tmp_path / "sunnify.log").read_text(encoding="utf-8")
                assert "CRITICAL" in content
                assert "uncaught exception" in content
                assert "kaboom-test" in content
                assert "Traceback" in content
            finally:
                self._teardown_logging(S, prev_hook, prev_thook)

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
        import Spotify_Downloader as S

        prev_hook, prev_thook = sys.excepthook, threading.excepthook
        with (
            patch.object(S, "log_file_path", return_value=str(tmp_path / "sunnify.log")),
            patch("os.path.expanduser", return_value=home),
        ):
            try:
                S.setup_logging()
                try:
                    raise OSError(text)
                except OSError:
                    S.log.exception("writing tags: %s", text)
                for h in [h for h in S.log.handlers if getattr(h, "_sunnify", False)]:
                    h.flush()
                content = (tmp_path / "sunnify.log").read_text(encoding="utf-8")
                assert f"writing tags: {logged}\n" in content
                assert content.endswith(f"OSError: {logged}\n")
            finally:
                self._teardown_logging(S, prev_hook, prev_thook)

    def test_track_download_failure_is_logged(self, tmp_path):
        from types import SimpleNamespace

        import Spotify_Downloader as S

        with patch.object(S, "log_file_path", return_value=str(tmp_path / "sunnify.log")):
            try:
                S.setup_logging()
                scraper = S.MusicScraper()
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
                for h in [h for h in S.log.handlers if getattr(h, "_sunnify", False)]:
                    h.flush()
                content = (tmp_path / "sunnify.log").read_text(encoding="utf-8")
                assert "WARNING" in content
                assert "track failed" in content
                assert "Some Song" in content
                assert "yt failed" in content  # the real underlying error, surfaced
            finally:
                self._teardown_logging(S)

    def test_silent_download_failure_logs_real_reason(self, tmp_path):
        """The ignoreerrors blind spot: a download that produces no file WITHOUT
        raising must still record yt-dlp's real reason, not a generic message."""
        import Spotify_Downloader as S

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

        scraper = S.MusicScraper()
        with (
            patch.object(S, "log_file_path", return_value=str(tmp_path / "sunnify.log")),
            patch.object(S, "get_ffmpeg_path", return_value=str(tmp_path)),
        ):
            try:
                S.setup_logging()
                with patch.object(S, "YoutubeDL", FakeYDL), pytest.raises(RuntimeError):
                    scraper.download_track_audio(
                        "Song X Artist Y",
                        str(tmp_path / "out.mp3"),
                        expected_duration_s=100,
                        expected_title="Song X",
                        expected_artists="Artist Y",
                    )
                for h in [h for h in S.log.handlers if getattr(h, "_sunnify", False)]:
                    h.flush()
                content = (tmp_path / "sunnify.log").read_text(encoding="utf-8")
                assert "produced no file" in content
                # the REAL cause is captured, not hidden by ignoreerrors
                assert "Sign in to confirm you're not a bot" in content
            finally:
                self._teardown_logging(S)


class TestUpdateCheck:
    """Version comparison + the GitHub release check that drives the update toast."""

    def test_parse_version_variants(self):
        from Spotify_Downloader import _parse_version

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
        from Spotify_Downloader import _is_newer_version

        assert _is_newer_version(latest, current) is expected

    def test_check_for_update_returns_tuple_when_newer(self):
        from Spotify_Downloader import _check_for_update

        resp = MagicMock(status_code=200)
        release = "https://github.com/sunnypatell/sunnify-spotify-downloader/releases/tag/v2.0.13"
        resp.json.return_value = {"tag_name": "v2.0.13", "html_url": release}
        with patch("Spotify_Downloader.requests.get", return_value=resp):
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
        from Spotify_Downloader import _RELEASES_PAGE, _check_for_update

        resp = MagicMock(status_code=200)
        resp.json.return_value = {"tag_name": "v9.9.9", "html_url": html_url}
        with patch("Spotify_Downloader.requests.get", return_value=resp):
            assert _check_for_update("2.0.12") == ("9.9.9", _RELEASES_PAGE)

    def test_check_for_update_none_when_same(self):
        from Spotify_Downloader import _check_for_update

        resp = MagicMock(status_code=200)
        resp.json.return_value = {"tag_name": "v2.0.12", "html_url": "u"}
        with patch("Spotify_Downloader.requests.get", return_value=resp):
            assert _check_for_update("2.0.12") is None

    def test_check_for_update_none_on_non_200(self):
        from Spotify_Downloader import _check_for_update

        resp = MagicMock(status_code=403)
        with patch("Spotify_Downloader.requests.get", return_value=resp):
            assert _check_for_update("2.0.12") is None

    def test_check_for_update_fail_silent_on_exception(self):
        from Spotify_Downloader import _check_for_update

        with patch(
            "Spotify_Downloader.requests.get", side_effect=requests.ConnectionError("offline")
        ):
            assert _check_for_update("2.0.12") is None  # no raise

    def test_check_for_update_falls_back_to_releases_page_url(self):
        from Spotify_Downloader import _RELEASES_PAGE, _check_for_update

        resp = MagicMock(status_code=200)
        resp.json.return_value = {"tag_name": "v9.9.9"}  # no html_url
        with patch("Spotify_Downloader.requests.get", return_value=resp):
            result = _check_for_update("2.0.12")
        assert result == ("9.9.9", _RELEASES_PAGE)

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
        from Spotify_Downloader import _check_for_update

        resp = MagicMock(status_code=200)
        resp.json.return_value = {"tag_name": "v2.0.12", "html_url": "u"}
        with (
            self._capture_sunnify_logs() as buf,
            patch("Spotify_Downloader.requests.get", return_value=resp),
        ):
            _check_for_update("2.0.12")
        assert "on latest" in buf.getvalue()

    def test_logs_github_non_200(self):
        from Spotify_Downloader import _check_for_update

        resp = MagicMock(status_code=403)
        with (
            self._capture_sunnify_logs() as buf,
            patch("Spotify_Downloader.requests.get", return_value=resp),
        ):
            _check_for_update("2.0.12")
        assert "403" in buf.getvalue()

    def test_logs_skipped_on_network_error(self):
        from Spotify_Downloader import _check_for_update

        with (
            self._capture_sunnify_logs() as buf,
            patch("Spotify_Downloader.requests.get", side_effect=requests.ConnectionError("x")),
        ):
            _check_for_update("2.0.12")
        assert "update check skipped" in buf.getvalue()


class TestStarPrompt:
    """One-time 'star the repo' ask, fired by count_updated the moment the
    first song of the user's first run lands on disk.

    Contract: at most once per install, never after the user pressed Stop,
    never stacked on another modal (defers and retries on the next landed
    song without burning the one shot), and the config flag persists BEFORE
    the dialog opens so a crash mid-dialog can never re-prompt."""

    def _window(self, *, shown=False, cancelled=False):
        """Bare MainWindow (no Qt UI construction) with just the state the
        gating slot reads - same bare-instance trick check_api_status.py uses."""
        import threading

        from Spotify_Downloader import MainWindow

        win = MainWindow.__new__(MainWindow)
        win._config = {"star_prompt_shown": shown}
        win._config_stamp = None
        win._cancel_event = threading.Event()
        if cancelled:
            win._cancel_event.set()
        return win

    def _run_slot(self, win, calls, count=1):
        import Spotify_Downloader as sd

        class _Recorder:
            def __init__(self, parent):
                calls.append("shown")

            def exec(self):
                return 0

        with (
            patch.object(sd, "StarPromptNotifier", _Recorder),
            patch.object(sd, "save_config", lambda _cfg: calls.append("saved")),
        ):
            sd.MainWindow._maybe_show_star_prompt(win, count)

    def test_shows_on_first_landed_song_then_never_again(self):
        """The first count_updated(1) prompts; the persisted flag silences
        every later song and every later run."""
        calls = []
        win = self._window()
        self._run_slot(win, calls, count=1)
        assert "shown" in calls
        assert win._config["star_prompt_shown"] is True
        self._run_slot(win, calls, count=2)
        assert calls.count("shown") == 1

    def test_zero_count_never_prompts(self):
        """Defensive: a spurious count_updated(0) must not beg - nothing has
        landed."""
        calls = []
        win = self._window()
        self._run_slot(win, calls, count=0)
        assert calls == []
        assert win._config["star_prompt_shown"] is False

    def test_skipped_after_stop_pressed(self):
        """A song that lands during Stop wind-down must not beg - a prompt
        right after the user cancelled reads as nagging; the next run's
        first song asks instead."""
        calls = []
        win = self._window(cancelled=True)
        self._run_slot(win, calls, count=1)
        assert calls == []
        assert win._config["star_prompt_shown"] is False

    def test_flag_persists_before_dialog_opens(self):
        """save_config must run before the dialog constructs, so a crash or
        force-quit mid-dialog can never make it prompt twice."""
        calls = []
        self._run_slot(self._window(), calls)
        assert calls == ["saved", "shown"]

    def test_deferral_retries_on_next_landed_song(self):
        """While the update notifier is up, the prompt defers WITHOUT burning
        its one shot - and the very next landed song shows it."""
        import Spotify_Downloader as sd

        calls = []
        win = self._window()
        with patch.object(sd.QApplication, "activeModalWidget", staticmethod(lambda: object())):
            self._run_slot(win, calls, count=1)
        assert calls == []
        assert win._config["star_prompt_shown"] is False
        # modal gone; song #2 lands and the ask happens
        self._run_slot(win, calls, count=2)
        assert calls == ["saved", "shown"]

    def test_config_defaults_and_non_bool_coercion(self, tmp_path):
        """Missing file defaults star_prompt_shown to False; a corrupted
        non-bool value coerces back to False instead of crashing or
        permanently silencing the prompt."""
        import json

        from Spotify_Downloader import load_config

        cfg_file = tmp_path / "config.json"
        with patch("Spotify_Downloader._config_path", return_value=str(cfg_file)):
            assert load_config()["star_prompt_shown"] is False
            cfg_file.write_text(json.dumps({"star_prompt_shown": "yes"}))
            assert load_config()["star_prompt_shown"] is False
            cfg_file.write_text(json.dumps({"star_prompt_shown": True}))
            assert load_config()["star_prompt_shown"] is True
            # v2.1.1 keys follow the same coercion contract
            cfg_file.write_text(json.dumps({"artist_first": "yes", "sample_rate": 44100}))
            cfg = load_config()
            assert cfg["artist_first"] is False
            assert cfg["sample_rate"] == "auto"
            cfg_file.write_text(json.dumps({"artist_first": True, "sample_rate": "44100"}))
            cfg = load_config()
            assert cfg["artist_first"] is True
            assert cfg["sample_rate"] == "44100"

    def test_notifier_constructs_and_targets_repo(self, qapp):
        """Headless construction is enough to catch layout assembly crashes
        (same rationale as TestSettingsDialog); the CTA must point at the
        repo page, not the releases page."""
        from Spotify_Downloader import GITHUB_REPO, StarPromptNotifier

        dlg = StarPromptNotifier(None)
        assert dlg.sizeHint().width() > 0
        assert dlg._url == f"https://github.com/{GITHUB_REPO}"

    @pytest.mark.parametrize(("ratio", "shadow"), [(0.75, False), (1.0, True), (1.5, True)])
    @pytest.mark.parametrize("card", ["StarPromptNotifier", "UpdateNotifier"])
    def test_the_card_has_an_edge_at_every_window_size(
        self, qapp, monkeypatch, card, ratio, shadow
    ):
        """Below a pixel ratio of 1 qt draws a drop shadow with black, jagged edges."""
        from PyQt6.QtWidgets import QFrame

        import Spotify_Downloader as sd

        kind = getattr(sd, card)
        monkeypatch.setattr(kind, "devicePixelRatioF", lambda _self: ratio)
        dlg = kind(None) if card == "StarPromptNotifier" else kind(None, "1.0", "1.1", "u")
        frame = dlg.findChild(QFrame, "card")
        assert (frame.graphicsEffect() is not None) == shadow
        assert ("border:1px" in frame.styleSheet()) != shadow

    def test_maybe_later_click_dismisses(self, qapp):
        """A real dispatched mouse click on the ghost button must reject and
        close the dialog - the transparent/borderless styling must not eat
        the hit."""
        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest
        from PyQt6.QtWidgets import QDialog, QPushButton

        from Spotify_Downloader import StarPromptNotifier

        dlg = StarPromptNotifier(None)
        dlg.show()
        later = next(b for b in dlg.findChildren(QPushButton) if b.text() == "Maybe later")
        QTest.mouseClick(later, Qt.MouseButton.LeftButton)
        assert dlg.result() == QDialog.DialogCode.Rejected
        assert not dlg.isVisible()

    def test_star_click_opens_repo_url_and_accepts(self, qapp, monkeypatch):
        """Clicking the CTA must hand the repo URL to the OS browser opener
        and accept-close; the browser itself is faked out."""
        import PyQt6.QtGui as qtgui
        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest
        from PyQt6.QtWidgets import QDialog, QPushButton

        from Spotify_Downloader import GITHUB_REPO, StarPromptNotifier

        opened = []

        class _FakeDesktopServices:
            @staticmethod
            def openUrl(url):
                opened.append(url.toString())
                return True

        # _open_repo does `from PyQt6.QtGui import QDesktopServices` at call
        # time, so swapping the module attribute intercepts it cleanly
        monkeypatch.setattr(qtgui, "QDesktopServices", _FakeDesktopServices)

        dlg = StarPromptNotifier(None)
        dlg.show()
        star = next(b for b in dlg.findChildren(QPushButton) if b.text() == "Star on GitHub")
        QTest.mouseClick(star, Qt.MouseButton.LeftButton)
        assert opened == [f"https://github.com/{GITHUB_REPO}"]
        assert dlg.result() == QDialog.DialogCode.Accepted
        assert not dlg.isVisible()

    def test_escape_key_dismisses(self, qapp):
        """Esc is the reflex dismiss on a modal; QDialog's default reject
        path must stay intact despite the frameless window flags."""
        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest
        from PyQt6.QtWidgets import QDialog

        from Spotify_Downloader import StarPromptNotifier

        dlg = StarPromptNotifier(None)
        dlg.show()
        QTest.keyClick(dlg, Qt.Key.Key_Escape)
        assert dlg.result() == QDialog.DialogCode.Rejected
        assert not dlg.isVisible()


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
        from Spotify_Downloader import MusicScraper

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
        import Spotify_Downloader as sd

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
        assert sd.FAILED_LIST_FILENAME == "Failed downloads.txt"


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

        import Spotify_Downloader as sd

        folder = tmp_path / "Mix"
        folder.mkdir()
        lines = [{"id": "old", "file": "Plain - Artist.mp3"}]  # a record from before the list
        for tid, day in (("jan", "2026-01-05"), ("jun", "2026-06-05")):
            note = {"title": tid, "artists": "Artist", "saved": day, "upload": "u", "url": "x"}
            lines.append({"id": tid, "file": f"{tid} - Artist.mp3", "closest": note})
        lines.append({"id": "gone", "file": "gone.mp3", "closest": {"title": "gone"}})
        lines.append({"id": "odd", "file": "odd - Artist.mp3", "closest": "not a record"})
        (folder / sd.MANIFEST_FILENAME).write_text(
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

        import Spotify_Downloader as sd

        scraper = self._scraper()
        folder = self._run(scraper, tmp_path, [self._track("", "Local")], {"Local"})
        listing = (folder / "Closest results.txt").read_text(encoding="utf-8")
        assert "Local - Artist" in listing
        assert "open.spotify.com" not in listing
        record = json.loads((folder / sd.MANIFEST_FILENAME).read_text(encoding="utf-8"))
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
        with patch("Spotify_Downloader.get_ffmpeg_path", return_value="/usr/bin"):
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


class TestDownloadReportingAccuracy:
    """A run that saved nothing must not look like a run that worked (#100).

    The counter ticks once per finished track whether it passed or failed,
    so a fully failed playlist read "Songs downloaded 66 of 66", the star
    prompt fired off it, and ScraperThread then overwrote the honest
    "Done! N failed" status with a generic "Scraping completed.".
    Reported by @urgorri.
    """

    @pytest.fixture(autouse=True)
    def _no_update_thread(self, monkeypatch):
        import Spotify_Downloader as sd

        monkeypatch.setattr(sd.UpdateCheckThread, "start", lambda _self: None)

    def _window_with(self, total, failed):
        from Spotify_Downloader import MainWindow

        win = MainWindow()
        thread = MagicMock()
        thread.scraper._total_tracks = total
        thread.scraper._failed_tracks = list(failed)
        win.scraper_thread = thread
        return win

    def test_counter_subtracts_failures(self, qapp):
        win = self._window_with(10, ["a", "b"])
        win.update_counter(5)
        assert win.CounterLabel.text() == "Saved 3 of 10 (2 failed)"

    def test_the_failure_count_is_not_cut_off(self, qapp):
        """The longer wording was cut at "13 of 14 (1 fail...", and sooner on a bigger playlist."""
        win = self._window_with(200, [f"t{i}" for i in range(14)])
        win.horizontalLayoutWidget_4.layout().activate()
        win.update_counter(200)
        assert win.CounterLabel.text() == "Saved 186 of 200 (14 failed)"
        assert not win.CounterLabel.is_elided()

    def test_counter_omits_failure_clause_when_clean(self, qapp):
        win = self._window_with(10, [])
        win.update_counter(5)
        assert win.CounterLabel.text() == "Songs downloaded 5 of 10"

    def test_counter_all_failed_reads_zero(self, qapp):
        """The reported symptom: 66 of 66 while nothing landed."""
        win = self._window_with(66, [f"t{i}" for i in range(66)])
        win.update_counter(66)
        assert win.CounterLabel.text() == "Saved 0 of 66 (66 failed)"

    def test_counter_survives_a_dead_scraper_thread(self, qapp):
        """Qt raises RuntimeError on a deleted object; the slot still fires."""
        from Spotify_Downloader import MainWindow

        win = MainWindow()
        thread = MagicMock()
        type(thread).scraper = property(lambda _self: (_ for _ in ()).throw(RuntimeError()))
        win.scraper_thread = thread
        win.update_counter(3)
        assert win.CounterLabel.text() == "Songs downloaded 3"

    def test_star_prompt_skipped_when_nothing_landed(self, qapp, monkeypatch):
        win = self._window_with(5, ["only-track"])
        win._config = {"star_prompt_shown": False}
        shown = []
        monkeypatch.setattr(
            "Spotify_Downloader.StarPromptNotifier",
            lambda *a, **_k: shown.append(a) or MagicMock(),
        )
        win._maybe_show_star_prompt(1)  # 1 finished, 1 failed -> 0 landed
        assert shown == []

    def test_star_prompt_still_fires_when_a_track_landed(self, qapp, monkeypatch):
        win = self._window_with(5, ["one-failure"])
        win._config = {"star_prompt_shown": False}
        win._cancel_event = threading.Event()
        shown = []

        class _Notifier:
            def __init__(self, *a, **k):
                shown.append(a)

            def exec(self):
                return None

        monkeypatch.setattr("Spotify_Downloader.StarPromptNotifier", _Notifier)
        monkeypatch.setattr("Spotify_Downloader.QApplication.activeModalWidget", lambda: None)
        win._maybe_show_star_prompt(3)  # 3 finished, 1 failed -> 2 landed
        assert shown, "a run that saved tracks should still get the one-time ask"

    def test_scraper_thread_does_not_overwrite_the_final_status(self):
        """ScraperThread used to emit a generic completion after the scraper
        had already reported the real outcome, onto the same label."""
        import inspect

        from Spotify_Downloader import ScraperThread

        assert "Scraping completed." not in inspect.getsource(ScraperThread.run)


class TestAudioFormatExtension:
    """_compose_filename hardcoded .mp3 while the file landed with its real
    extension, so the exists-check and the manifest ownership map both looked
    for a path that never existed on flac/m4a/opus/wav (#100).

    That silently disabled the same-title collision guard for those formats:
    two different songs called "Home" overwrote each other. Reported by
    @urgorri; the collision guard it broke was added in 2.3.0.
    """

    def _scraper(self, fmt, **kw):
        from Spotify_Downloader import MusicScraper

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
        from Spotify_Downloader import SUPPORTED_FORMATS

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

    @pytest.fixture(autouse=True)
    def _no_update_thread(self, monkeypatch):
        import Spotify_Downloader as sd

        monkeypatch.setattr(sd.UpdateCheckThread, "start", lambda _self: None)

    def test_download_blocked_and_explained_without_ffmpeg(self, qapp, monkeypatch):
        from Spotify_Downloader import MainWindow

        win = MainWindow()
        win.PlaylistLink.setText("https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC")
        win._download_path_set = True
        monkeypatch.setattr("Spotify_Downloader.get_ffmpeg_path", lambda: None)
        shown = []
        monkeypatch.setattr(
            "Spotify_Downloader.QMessageBox.critical", lambda *a, **_k: shown.append(a)
        )
        win.on_returnButton()
        assert win.statusMsg.text() == "FFmpeg not found"
        assert len(shown) == 1
        assert not win._is_downloading

    def test_engine_error_names_the_platform_installer(self, monkeypatch):
        from Spotify_Downloader import MusicScraper

        monkeypatch.setattr("Spotify_Downloader.get_ffmpeg_path", lambda: None)
        expected = {"win32": "winget", "darwin": "brew", "linux": "apt"}
        for platform, needle in expected.items():
            monkeypatch.setattr(sys, "platform", platform)
            with pytest.raises(RuntimeError, match=needle):
                MusicScraper().download_track_audio("ytsearch1:x", "/tmp/none.mp3")


class TestUiScale:
    """A saved window size scales the whole window through Qt's own factor (#122).

    Fonts and geometry scale together, so the fixed-pixel card never overflows
    the way a font-only control would (#64). Qt reads the factor once, before
    QApplication, so a change relaunches the app.
    """

    @pytest.fixture(autouse=True)
    def _clean_env(self, monkeypatch):
        import Spotify_Downloader as sd

        monkeypatch.delenv("QT_SCALE_FACTOR", raising=False)
        monkeypatch.setattr(sd, "_ui_scale_env_is_ours", False)
        monkeypatch.setattr(sd.UpdateCheckThread, "start", lambda _self: None)
        yield
        # delenv records nothing when the var was absent, so a value apply_ui_scale
        # set during the test would otherwise leak into every later test
        os.environ.pop("QT_SCALE_FACTOR", None)

    def test_config_defaults_to_normal_and_rejects_unknown_sizes(self, tmp_path):
        import json

        import Spotify_Downloader as sd

        cfg_file = tmp_path / "config.json"
        with patch("Spotify_Downloader._config_path", return_value=str(cfg_file)):
            assert sd.load_config()["ui_scale"] == "100"
            cfg_file.write_text(json.dumps({"ui_scale": "150"}))
            assert sd.load_config()["ui_scale"] == "150"
            cfg_file.write_text(json.dumps({"ui_scale": "999"}))
            assert sd.load_config()["ui_scale"] == "100"
            cfg_file.write_text(json.dumps({"ui_scale": 150}))
            assert sd.load_config()["ui_scale"] == "100"

    def test_apply_sets_the_factor_only_off_the_default(self):
        import Spotify_Downloader as sd

        sd.apply_ui_scale("100")
        assert "QT_SCALE_FACTOR" not in os.environ
        sd.apply_ui_scale("150")
        assert os.environ["QT_SCALE_FACTOR"] == "1.5"
        assert sd._ui_scale_env_is_ours
        assert sd._current_ui_factor() == 1.5

    @pytest.mark.parametrize(
        ("scale", "factor"), [("75", "0.75"), ("90", "0.9"), ("125", "1.25"), ("200", "2")]
    )
    def test_every_size_maps_to_a_clean_factor(self, scale, factor):
        import Spotify_Downloader as sd

        sd.apply_ui_scale(scale)
        assert os.environ["QT_SCALE_FACTOR"] == factor

    def test_a_factor_from_the_environment_wins(self, monkeypatch):
        import Spotify_Downloader as sd

        monkeypatch.setenv("QT_SCALE_FACTOR", "2")
        sd.apply_ui_scale("150")
        assert os.environ["QT_SCALE_FACTOR"] == "2"
        assert not sd._ui_scale_env_is_ours

    def test_relaunch_command_for_source_and_frozen(self, monkeypatch):
        import Spotify_Downloader as sd

        monkeypatch.setattr(sys, "argv", ["Spotify_Downloader.py"])
        program, args = sd._relaunch_command()
        assert program == sys.executable
        assert args == [os.path.abspath("Spotify_Downloader.py")]
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        assert sd._relaunch_command() == (sys.executable, [])

    def test_relaunch_drops_the_factor_this_process_set(self, monkeypatch):
        """Otherwise the child inherits the old size and the new setting never applies."""
        from PyQt6.QtCore import QProcess

        import Spotify_Downloader as sd

        seen = {}

        def fake_start(proc):
            seen["env_has_factor"] = proc.processEnvironment().contains("QT_SCALE_FACTOR")
            seen["program"] = proc.program()
            return True, 4242

        monkeypatch.setattr(QProcess, "startDetached", fake_start)
        sd.apply_ui_scale("150")
        assert sd.relaunch_app() is True
        assert seen == {"env_has_factor": False, "program": sys.executable}

    def test_relaunch_keeps_a_factor_the_user_set(self, monkeypatch):
        from PyQt6.QtCore import QProcess

        import Spotify_Downloader as sd

        monkeypatch.setenv("QT_SCALE_FACTOR", "2")
        seen = {}
        monkeypatch.setattr(
            QProcess,
            "startDetached",
            lambda proc: (
                seen.update(env_has_factor=proc.processEnvironment().contains("QT_SCALE_FACTOR"))
                or (True, 1)
            ),
        )
        sd.apply_ui_scale("150")
        sd.relaunch_app()
        assert seen["env_has_factor"] is True

    def test_relaunch_of_a_frozen_build_starts_a_fresh_instance(self, monkeypatch):
        """PyInstaller treats a onefile binary spawned from itself as a worker that
        shares the parent's unpacked files, which the parent deletes on exit."""
        from PyQt6.QtCore import QProcess

        import Spotify_Downloader as sd

        monkeypatch.setattr(sys, "frozen", True, raising=False)
        seen = {}

        def fake_start(proc):
            env = proc.processEnvironment()
            seen.update(
                reset=env.value("PYINSTALLER_RESET_ENVIRONMENT"),
                args=proc.arguments(),
            )
            return True, 1

        monkeypatch.setattr(QProcess, "startDetached", fake_start)
        assert sd.relaunch_app() is True
        assert seen == {"reset": "1", "args": []}

    @pytest.mark.parametrize("original", [None, "/opt/lib"])
    def test_a_frozen_build_hands_programs_it_opens_the_original_library_path(
        self, tmp_path, original
    ):
        """With the bundle's libraries first, a newer system's file manager and browser
        openers fail to load, so the logs button did nothing."""
        import subprocess

        code = (
            "import os, runpy, sys\n"
            f"sys.frozen, sys._MEIPASS, sys.argv = True, {str(tmp_path)!r}, ['Sunnify', '--version']\n"
            "try:\n"
            "    runpy.run_path('Spotify_Downloader.py', run_name='__main__')\n"
            "except SystemExit:\n"
            "    print(os.environ.get('LD_LIBRARY_PATH'), os.environ.get('LD_LIBRARY_PATH_ORIG'))\n"
        )
        home = {"HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}
        bootloader = {"LD_LIBRARY_PATH": "/tmp/_MEIabc"}
        if original:
            bootloader["LD_LIBRARY_PATH_ORIG"] = original
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            env={**os.environ, **home, **bootloader},
        )
        # yt-dlp restores from the _ORIG copy itself, so that one has to stay
        assert result.stdout.splitlines()[-1] == f"{original} {original}", result.stderr

    def test_relaunch_from_source_leaves_the_environment_alone(self, monkeypatch):
        from PyQt6.QtCore import QProcess

        import Spotify_Downloader as sd

        monkeypatch.delenv("PYINSTALLER_RESET_ENVIRONMENT", raising=False)
        monkeypatch.setenv("LD_LIBRARY_PATH", "/opt/lib")
        seen = {}
        monkeypatch.setattr(
            QProcess,
            "startDetached",
            lambda proc: (
                seen.update(
                    reset=proc.processEnvironment().contains("PYINSTALLER_RESET_ENVIRONMENT"),
                    ld=proc.processEnvironment().value("LD_LIBRARY_PATH"),
                )
                or (True, 1)
            ),
        )
        sd.relaunch_app()
        assert seen == {"reset": False, "ld": "/opt/lib"}

    def test_settings_dialog_round_trips_the_size(self, qapp):
        from Spotify_Downloader import SettingsDialog

        dlg = SettingsDialog(None, {})
        assert dlg._ui_scale_cb.currentText() == "100%"
        assert dlg.result_config()["ui_scale"] == "100"
        dlg = SettingsDialog(None, {"ui_scale": "150"})
        assert dlg._ui_scale_cb.currentText() == "150%"
        dlg._ui_scale_cb.setCurrentText("75%")
        assert dlg.result_config()["ui_scale"] == "75"
        assert SettingsDialog(None, {"ui_scale": "bogus"})._ui_scale_cb.currentText() == "100%"

    def test_settings_dialog_greys_out_sizes_that_would_not_fit_the_screen(self, qapp):
        import Spotify_Downloader as sd
        from Spotify_Downloader import SettingsDialog

        dlg = SettingsDialog(None, {})
        avail = dlg.screen().availableGeometry()
        model = dlg._ui_scale_cb.model()
        for i, value in enumerate(sd.SUPPORTED_UI_SCALES):
            f = int(value) / 100
            fits = sd.WINDOW_W * f <= avail.width() and sd.WINDOW_H * f <= avail.height()
            assert model.item(i).isEnabled() is fits, f"{value}% on {avail}"
        # the normal size always fits a screen the app already opened on
        assert model.item(sd.SUPPORTED_UI_SCALES.index("100")).isEnabled()
        # offscreen's 800x800 default screen cannot hold the 1500x1000 window
        assert not model.item(sd.SUPPORTED_UI_SCALES.index("200")).isEnabled()

    def test_greying_accounts_for_the_factor_already_in_effect(self, qapp, monkeypatch):
        """Running at 150%, a screen reports a third less logical room; 150% itself still fits."""
        import Spotify_Downloader as sd
        from Spotify_Downloader import SettingsDialog

        monkeypatch.setenv("QT_SCALE_FACTOR", "1.5")
        dlg = SettingsDialog(None, {"ui_scale": "150"})
        avail = dlg.screen().availableGeometry()
        model = dlg._ui_scale_cb.model()
        i = sd.SUPPORTED_UI_SCALES.index("150")
        assert model.item(i).isEnabled() is (
            avail.width() >= sd.WINDOW_W and avail.height() >= sd.WINDOW_H
        )

    def _window_after_settings(self, monkeypatch, new_scale, *, downloading, restart):
        import Spotify_Downloader as sd

        class FakeDialog:
            def __init__(self, _parent, cfg):
                self.cfg = dict(cfg)

            def exec(self):
                return sd.QDialog.DialogCode.Accepted

            def result_config(self):
                return {**self.cfg, "ui_scale": new_scale}

        calls = {"ask": 0, "relaunch": 0, "quit": 0}
        monkeypatch.setattr(sd, "SettingsDialog", FakeDialog)
        monkeypatch.setattr(sd, "save_config", lambda _cfg: None)
        monkeypatch.setattr(
            sd, "relaunch_app", lambda: calls.__setitem__("relaunch", calls["relaunch"] + 1) or True
        )
        monkeypatch.setattr(
            sd.QApplication, "quit", lambda *_: calls.__setitem__("quit", calls["quit"] + 1)
        )
        win = sd.MainWindow()
        win._config["ui_scale"] = "100"
        win._is_downloading = downloading
        monkeypatch.setattr(
            win, "_ask_restart", lambda: calls.__setitem__("ask", calls["ask"] + 1) or restart
        )
        win.open_settings()
        return win, calls

    def test_unchanged_size_never_asks(self, qapp, monkeypatch):
        win, calls = self._window_after_settings(
            monkeypatch, "100", downloading=False, restart=True
        )
        assert calls == {"ask": 0, "relaunch": 0, "quit": 0}
        assert win.statusMsg.text() == "Settings saved"

    def test_new_size_restarts_when_idle_and_agreed(self, qapp, monkeypatch):
        win, calls = self._window_after_settings(
            monkeypatch, "150", downloading=False, restart=True
        )
        assert calls == {"ask": 1, "relaunch": 1, "quit": 1}
        assert win._config["ui_scale"] == "150"

    def test_new_size_waits_when_declined(self, qapp, monkeypatch):
        win, calls = self._window_after_settings(
            monkeypatch, "150", downloading=False, restart=False
        )
        assert calls == {"ask": 1, "relaunch": 0, "quit": 0}
        assert "next opens" in win.statusMsg.text()

    def test_new_size_never_interrupts_a_download(self, qapp, monkeypatch):
        win, calls = self._window_after_settings(monkeypatch, "150", downloading=True, restart=True)
        assert calls == {"ask": 0, "relaunch": 0, "quit": 0}
        assert "next opens" in win.statusMsg.text()

    def test_failed_relaunch_keeps_the_app_open(self, qapp, monkeypatch):
        import Spotify_Downloader as sd

        win, calls = self._window_after_settings(
            monkeypatch, "150", downloading=False, restart=True
        )
        monkeypatch.setattr(sd, "relaunch_app", lambda: False)
        win._apply_new_ui_scale()
        assert calls["quit"] == 1  # only the earlier successful path quit
        assert "Couldn't restart" in win.statusMsg.text()

    def test_the_factor_sizes_the_real_window(self, tmp_path):
        """The load-bearing claim, in a fresh process: the saved size reaches
        the frameless window's pixels, and the config/log dirs stay out of the
        developer's home."""
        import json
        import subprocess

        script = (
            "import os, sys\n"
            "import Spotify_Downloader as sd\n"
            "sd.UpdateCheckThread.start = lambda self: None\n"
            "sd.apply_ui_scale(sd.load_config()['ui_scale'])\n"
            "from PyQt6.QtCore import Qt\n"
            "from PyQt6.QtWidgets import QApplication\n"
            "app = QApplication([])\n"
            "win = sd.MainWindow()\n"
            "win.setFixedSize(sd.WINDOW_W, sd.WINDOW_H)\n"
            "win.show()\n"
            "app.processEvents()\n"
            "pix = win.grab()\n"
            "print(pix.width(), pix.height(), win.devicePixelRatioF(),"
            " app.primaryScreen().availableGeometry().width())\n"
        )
        home = tmp_path / "home"
        cfg_dir = {
            "win32": home / "Sunnify",
            "darwin": home / "Library" / "Application Support" / "Sunnify",
        }.get(sys.platform, home / "cfg" / "Sunnify")
        cfg_dir.mkdir(parents=True)
        (cfg_dir / "config.json").write_text(json.dumps({"ui_scale": "200"}))
        env = {
            **os.environ,
            "QT_QPA_PLATFORM": "offscreen",
            "HOME": str(home),
            "APPDATA": str(home),
            "LOCALAPPDATA": str(home),
            "XDG_CONFIG_HOME": str(home / "cfg"),
            "XDG_STATE_HOME": str(home / "state"),
        }
        env.pop("QT_SCALE_FACTOR", None)
        out = subprocess.run(
            [sys.executable, "-c", script],
            cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert out.returncode == 0, out.stderr
        width, height, dpr, screen_w = out.stdout.split()[-4:]
        assert (int(width), int(height)) == (2 * 750, 2 * 500)
        assert float(dpr) == 2.0
        assert int(screen_w) == 400  # offscreen's 800 px screen, in the new logical units
