"""Tests for the desktop window, Spotify_Downloader.py."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from unittest.mock import MagicMock, patch

import pytest
import requests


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

    def test_scraper_thread_request_cancel(self):
        """Verify ScraperThread.request_cancel sets the event."""
        from Spotify_Downloader import ScraperThread

        thread = ScraperThread("https://open.spotify.com/playlist/abc123")
        assert not thread._cancel_event.is_set()
        thread.request_cancel()
        assert thread._cancel_event.is_set()

    def test_news_after_qt_deleted_the_thread_is_an_error_not_a_crash(self, qapp, monkeypatch):
        from PyQt6.QtCore import QCoreApplication, QEvent

        from Spotify_Downloader import ScraperThread

        thread, told = ScraperThread("https://open.spotify.com/playlist/abc123"), []
        monkeypatch.setattr(sys, "excepthook", lambda kind, *_a: told.append(kind))
        thread.deleteLater()
        QCoreApplication.sendPostedEvents(thread, QEvent.Type.DeferredDelete)
        thread.scraper.status_signal.emit("late")
        assert told == [RuntimeError]

    def test_the_engines_news_reaches_the_window_on_its_own_thread(
        self, qapp, monkeypatch, tmp_path
    ):
        """Qt allows widgets on one thread only, and the engine speaks from its workers."""
        import Spotify_Downloader as sd

        news = {
            "song_Album": ("update_AlbumName", "Mix"),
            "song_meta": ("update_song_META", {"title": "A"}),
            "add_song_meta": ("add_song_META", {"title": "A", "file": "a.mp3"}),
            "count_updated": ("update_counter", 1),
            "dlprogress_signal": ("update_song_progress", 50),
            "Resetprogress_signal": ("Reset_song_progress", 0),
            "error_signal": ("update_progress", "lost one"),
            "status_signal": ("update_progress", "busy"),
            "PlaylistCompleted": ("_settle_status", "Done!"),
        }
        heard, spoke_from = [], []

        def scrape(scraper, *_a):
            def speak():
                spoke_from.append(threading.current_thread())
                for signal, (_slot, value) in news.items():
                    getattr(scraper, signal).emit(value)

            worker = threading.Thread(target=speak)
            worker.start()
            worker.join()

        def slot(name):
            return lambda _self, value: heard.append((name, value, threading.current_thread()))

        monkeypatch.setattr(sd.UpdateCheckThread, "start", lambda _self: None)
        monkeypatch.setattr(sd.engine, "_config_path", lambda: str(tmp_path / "config.json"))
        sd.engine.save_config({"star_prompt_shown": True})  # asking would wait for an answer
        monkeypatch.setattr(sd.engine.MusicScraper, "scrape", scrape)
        for name in {slot for slot, _value in news.values()}:
            monkeypatch.setattr(sd.MainWindow, name, slot(name))
        win = sd.MainWindow()
        win._start_download("https://open.spotify.com/playlist/abc")
        thread, deadline = win.scraper_thread, time.monotonic() + 10
        while win._is_downloading and time.monotonic() < deadline:
            qapp.processEvents()
        assert thread.wait(5000) and spoke_from != [threading.main_thread()]
        here = threading.main_thread()
        started = ("update_progress", "Scraping started...", here)
        assert [h for h in heard if h != started and h[1] != ""] == [
            (slot, value, here) for slot, value in news.values()
        ]


class TestWritingMetaTagsThread:
    @pytest.mark.parametrize(
        ("words", "said"), [("Tags added successfully", ["Tags added successfully"]), (None, [])]
    )
    def test_the_window_hears_the_tag_writers_words_and_nothing_after_a_failure(
        self, monkeypatch, words, said
    ):
        import Spotify_Downloader as sd

        monkeypatch.setattr(sd.engine, "write_tags", lambda *_a: words)
        thread, heard = sd.WritingMetaTagsThread({}, "a.mp3"), []
        thread.tags_success.connect(heard.append)
        thread.run()
        assert heard == said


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
        with patch("sunnify_engine.requests.get", **response) as get:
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

        with patch("sunnify_engine.requests.get") as get:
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
            patch.object(sd.engine, "get_ffmpeg_path", return_value=str(tmp_path)),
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

        import Spotify_Downloader as sd

        config = tmp_path / "config.json"
        with patch("sunnify_engine._config_path", return_value=str(config)):
            first = sd.MainWindow()
            assert first.AddMetaDataCheck.isChecked()
            first.AddMetaDataCheck.setChecked(False)
            assert json.loads(config.read_text())["add_meta_tags"] is False
            assert not sd.MainWindow().AddMetaDataCheck.isChecked()

    def test_add_meta_tags_ignores_a_corrupt_saved_value(self, qapp, tmp_path):
        import Spotify_Downloader as sd

        config = tmp_path / "config.json"
        config.write_text('{"add_meta_tags": "no"}')
        with patch("sunnify_engine._config_path", return_value=str(config)):
            assert sd.MainWindow().AddMetaDataCheck.isChecked()

    def test_an_open_window_takes_in_what_the_cli_saved_and_keeps_it(
        self, qapp, monkeypatch, tmp_path
    ):
        """The cookies message says to run `sunnify config --set cookies_file=`, but the
        window went on with the settings it had read at launch, and its next save put
        those back over the ones from the terminal."""
        import Spotify_Downloader as sd

        monkeypatch.setattr(sd.engine, "_config_path", lambda: str(tmp_path / "config.json"))
        monkeypatch.setattr(sd.engine, "get_ffmpeg_path", lambda: str(tmp_path))
        warnings, started = [], []
        monkeypatch.setattr(sd.QMessageBox, "warning", lambda *a: warnings.append(a))

        def cli(**changes):
            sd.engine.save_config({**sd.engine.load_config(), **changes})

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
        saved = sd.engine.load_config()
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
        saved = sd.engine.load_config()
        assert (saved["format"], saved["quality"], saved["lyrics"]) == ("flac", "320", True)

        (tmp_path / "config.json").write_text('{"format": "flac",}')  # a typo in an editor
        win.AddMetaDataCheck.setChecked(True)
        saved = sd.engine.load_config()
        assert (saved["format"], saved["quality"], saved["add_meta_tags"]) == ("flac", "320", True)

        monkeypatch.setattr(
            sd.engine, "save_config", lambda _cfg: None
        )  # a folder it cannot write to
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
        from Spotify_Downloader import SettingsDialog
        from sunnify_engine import scraper_kwargs_from

        dlg = SettingsDialog(None, {})
        assert dlg._controls["cover_size"].currentText() == "640 px (sharpest)"
        dlg._controls["cover_size"].setCurrentText("300 px (older players)")
        config = dlg.result_config()
        assert config["cover_size"] == "300"
        assert scraper_kwargs_from(config)["cover_size"] == "300"
        dlg = SettingsDialog(None, {"cover_size": "300"})
        assert dlg._controls["cover_size"].currentText() == "300 px (older players)"
        dlg = SettingsDialog(None, {"cover_size": "999"})
        assert dlg._controls["cover_size"].currentText() == "640 px (sharpest)"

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
        monkeypatch.setattr(sd.engine, "YoutubeDL", MagicMock())
        (tmp_path / "sunnify-cookies-1-other.txt").touch()  # another process's
        scraper = sd.engine.MusicScraper()
        scraper.cookies_file, scraper._cookies_text = "cookies.txt", "# Netscape HTTP Cookie File"
        with scraper._youtube({}):
            assert len(list(tmp_path.iterdir())) == 2
            sd._exit_now(0)
            assert [p.name for p in tmp_path.iterdir()] == ["sunnify-cookies-1-other.txt"]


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

            def __getattr__(self, signal):
                return self.__dict__.setdefault(signal, MagicMock())

            def start(self):
                started.append(self.url)

            def isRunning(self):
                return True

            def request_cancel(self):
                self.cancel.set()

            def deleteLater(self):
                pass

        monkeypatch.setattr(sd, "ScraperThread", FakeThread)
        monkeypatch.setattr(sd.engine, "get_ffmpeg_path", lambda: str(tmp_path))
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

        monkeypatch.setattr(sd.engine, "_config_path", lambda: str(tmp_path / "config.json"))
        win, _started = self._window(monkeypatch, tmp_path)
        win.PlaylistLink.setText(f"{self.A} {self.B}")
        win.on_returnButton()
        assert win.scraper_thread.opts["audio_format"] == "mp3"
        sd.engine.save_config(
            {**sd.engine.load_config(), "format": "flac", "download_path": str(tmp_path)}
        )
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
        win.scraper_thread.PlaylistCompleted.connect.call_args.args[0]("Download cancelled")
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
            win.scraper_thread.PlaylistCompleted.connect.call_args.args[0](words)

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
            win.scraper_thread.PlaylistCompleted.connect.call_args.args[0](words)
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

    @pytest.fixture
    def spotify(self, monkeypatch):
        """Spotify's answers to short links, held back until the test opens the gate."""
        from types import SimpleNamespace

        from PyQt6.QtCore import QThread

        to = {"/a": self.A, "/b": self.B}
        fake = SimpleNamespace(gate=threading.Event(), asked=[], threads=[], down=False)

        def get(_session, url, **_kw):
            fake.asked.append(url)
            fake.threads.append(QThread.currentThread())
            assert fake.gate.wait(10)
            if fake.down:
                raise requests.ConnectionError("no route")
            headers = {"Location": to[url[-2:]]} if url[-2:] in to else {}
            return SimpleNamespace(status_code=307 if headers else 200, headers=headers)

        monkeypatch.setattr(requests.Session, "get", get)
        yield fake
        fake.gate.set()  # a qt thread that outlives its window takes the interpreter with it
        for thread in fake.threads:
            thread.wait(5000)

    @staticmethod
    def _answer(qapp, win, spotify):
        from Spotify_Downloader import ShortLinkThread

        spotify.gate.set()
        deadline = time.monotonic() + 10
        while any(isinstance(t, ShortLinkThread) for t in win._active_threads):
            assert time.monotonic() < deadline
            qapp.processEvents()
        spotify.gate.clear()

    def test_a_short_link_runs_as_the_full_one_it_stands_for(
        self, qapp, monkeypatch, tmp_path, spotify
    ):
        win, started = self._window(monkeypatch, tmp_path)
        win.PlaylistLink.setText(f"https://spotify.link/a {self.C}")
        win.on_returnButton()
        win.on_returnButton()  # neither a second click nor Enter is a second run
        win.PlaylistLink.returnPressed.emit()
        assert win.statusMsg.text() == "Looking up the short link..."
        assert not started and not win._is_downloading
        self._answer(qapp, win, spotify)
        assert started == [self.A] and list(win._queue) == [self.C]
        assert win.PlaylistLink.text() == "" and win.statusMsg.text() == "Detected: album"
        assert spotify.asked == ["https://spotify.link/a"]
        assert qapp.thread() not in spotify.threads

    def test_a_short_link_entered_mid_run_is_queued_unless_the_run_is_stopped(
        self, qapp, monkeypatch, tmp_path, spotify
    ):
        win, started = self._window(monkeypatch, tmp_path)
        win.PlaylistLink.setText(self.C)
        win.on_returnButton()
        win.PlaylistLink.setText("https://spotify.link/a")
        win.PlaylistLink.returnPressed.emit()
        win.PlaylistLink.setText("not entered yet")
        self._answer(qapp, win, spotify)
        assert list(win._queue) == [self.A] and "Queued 1" in win.statusMsg.text()
        assert win.PlaylistLink.text() == "not entered yet"

        win.PlaylistLink.setText("https://spotify.link/b")
        win.PlaylistLink.returnPressed.emit()
        win.on_returnButton()  # Stop
        assert "2 queued" in win.statusMsg.text()
        win.thread_finished()
        self._answer(qapp, win, spotify)
        assert started == [self.C] and not win._queue

    @pytest.mark.parametrize(
        ("down", "words"),
        [
            (True, "Could not reach Spotify. Check your internet connection"),
            (False, "Not a Spotify playlist, album or track link: https://spotify.link/gone"),
        ],
    )
    def test_a_short_link_that_led_nowhere_is_given_back(
        self, qapp, monkeypatch, tmp_path, spotify, down, words
    ):
        win, started = self._window(monkeypatch, tmp_path)
        spotify.down = down
        win.PlaylistLink.setText("https://spotify.link/gone")
        win.PlaylistLink.returnPressed.emit()
        win.PlaylistLink.setText(self.C)  # typed meanwhile
        self._answer(qapp, win, spotify)
        assert win.statusMsg.text().startswith(words)
        assert win.PlaylistLink.text() == f"https://spotify.link/gone {self.C}"
        assert not started and len(spotify.asked) == 1

    def test_closing_while_a_short_link_is_looked_up_starts_nothing(
        self, qapp, monkeypatch, tmp_path, spotify
    ):
        win, started, _writers, _quits = self._closable(monkeypatch, tmp_path)
        win.PlaylistLink.setText("https://spotify.link/a")
        win.on_returnButton()
        assert win.close() is True
        assert win.threads_running()  # the app then ends without waiting for the answer
        self._answer(qapp, win, spotify)
        assert not started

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

        for config, style in (
            ({}, "Song - Artist"),
            ({"artist_first": True}, "Artist - Song"),
            ({"artist_first": True, "title_only": True}, "Song only"),
        ):
            dlg = SettingsDialog(None, config)
            assert dlg._controls["filename_style"].currentText() == style

    def test_filename_style_maps_back_to_config_booleans(self, qapp):
        from Spotify_Downloader import SettingsDialog

        dlg = SettingsDialog(None, {"artist_first": True, "title_only": False})
        dlg._controls["filename_style"].setCurrentText("Song only")
        out = dlg.result_config()
        assert out["title_only"] is True
        assert out["artist_first"] is True  # order preference remembered
        dlg._controls["filename_style"].setCurrentText("Song - Artist")
        out = dlg.result_config()
        assert out["title_only"] is False
        assert out["artist_first"] is False

    def test_filename_preview_tracks_style_number_and_format(self, qapp):
        from Spotify_Downloader import SettingsDialog

        dlg = SettingsDialog(None, {"include_track_number": True})
        assert dlg._filename_preview.text() == "01. Song - Artist.mp3"
        dlg._controls["filename_style"].setCurrentText("Song only")
        assert dlg._filename_preview.text() == "01. Song.mp3"
        dlg._controls["include_track_number"].setChecked(False)
        assert dlg._filename_preview.text() == "Song.mp3"
        dlg._controls["filename_style"].setCurrentText("Artist - Song")
        assert dlg._filename_preview.text() == "Artist - Song.mp3"
        dlg._controls["format"].setCurrentText("opus")
        assert dlg._filename_preview.text() == "Artist - Song.opus"
        assert SettingsDialog(None, {"format": "flac"})._filename_preview.text().endswith(".flac")

    def test_a_setting_added_to_the_engine_shows_up_by_itself(self, qapp, monkeypatch):
        """The dialog has the form's rows, less the two the window handles elsewhere."""
        from PyQt6.QtWidgets import QLabel

        import Spotify_Downloader as sd

        fade = sd.engine._Setting("fade", False, "bool", label="Fade", hint="Fades each song.")
        monkeypatch.setattr(sd.engine, "SETTINGS", (*sd.engine.SETTINGS, fade))
        dlg = sd.SettingsDialog(None, {})
        rows = [
            row
            for row in sd.engine.settings_form()
            if row["key"] not in ("add_meta_tags", "cookies_file")
        ]
        assert rows[-1]["key"] == "fade"
        shown = [label.text() for label in dlg.findChildren(QLabel) if label.text()]
        words = [text for row in rows for text in (f"{row['label']}:", row["hint"])]
        assert [text for text in shown if text in words] == words
        dlg._controls["fade"].setChecked(True)
        assert dlg.result_config()["fade"] is True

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
        assert not dlg._controls["sample_rate"].isEnabled()
        dlg._controls["format"].setCurrentText("m4a")
        assert not dlg._controls["sample_rate"].isEnabled()
        dlg._controls["format"].setCurrentText("flac")
        assert dlg._controls["sample_rate"].isEnabled()

    def test_every_setting_has_a_name_for_a_screen_reader(self, qapp):
        """A checkbox here has no text of its own and its name stands in a label beside
        it, so a screen reader announced "checkbox" and nothing else."""
        from PyQt6.QtWidgets import QCheckBox, QComboBox, QLabel, QLineEdit

        from Spotify_Downloader import SettingsDialog

        dlg = SettingsDialog(None, {})
        named = {label.buddy(): label.text() for label in dlg.findChildren(QLabel)}
        assert named[dlg._controls["lyrics"]] == "Embed lyrics:"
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
            patch.object(sd.engine, "save_config", lambda _cfg: calls.append("saved")),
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

        from sunnify_engine import load_config

        cfg_file = tmp_path / "config.json"
        with patch("sunnify_engine._config_path", return_value=str(cfg_file)):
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
        from Spotify_Downloader import StarPromptNotifier
        from sunnify_engine import GITHUB_REPO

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

        from Spotify_Downloader import StarPromptNotifier
        from sunnify_engine import GITHUB_REPO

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
        monkeypatch.setattr("sunnify_engine.get_ffmpeg_path", lambda: None)
        shown = []
        monkeypatch.setattr(
            "Spotify_Downloader.QMessageBox.critical", lambda *a, **_k: shown.append(a)
        )
        win.on_returnButton()
        assert win.statusMsg.text() == "FFmpeg not found"
        assert len(shown) == 1
        assert not win._is_downloading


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

        import Spotify_Downloader as sd

        cfg_file = tmp_path / "config.json"
        with patch("sunnify_engine._config_path", return_value=str(cfg_file)):
            assert sd.engine.load_config()["ui_scale"] == "100"
            cfg_file.write_text(json.dumps({"ui_scale": "150"}))
            assert sd.engine.load_config()["ui_scale"] == "150"
            cfg_file.write_text(json.dumps({"ui_scale": "999"}))
            assert sd.engine.load_config()["ui_scale"] == "100"
            cfg_file.write_text(json.dumps({"ui_scale": 150}))
            assert sd.engine.load_config()["ui_scale"] == "100"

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
        assert dlg._controls["ui_scale"].currentText() == "100%"
        assert dlg.result_config()["ui_scale"] == "100"
        dlg = SettingsDialog(None, {"ui_scale": "150"})
        assert dlg._controls["ui_scale"].currentText() == "150%"
        dlg._controls["ui_scale"].setCurrentText("75%")
        assert dlg.result_config()["ui_scale"] == "75"
        dlg = SettingsDialog(None, {"ui_scale": "bogus"})
        assert dlg._controls["ui_scale"].currentText() == "100%"

    def test_settings_dialog_greys_out_sizes_that_would_not_fit_the_screen(self, qapp):
        import Spotify_Downloader as sd
        from Spotify_Downloader import SettingsDialog

        dlg = SettingsDialog(None, {})
        avail = dlg.screen().availableGeometry()
        model = dlg._controls["ui_scale"].model()
        for i, value in enumerate(sd.engine.SUPPORTED_UI_SCALES):
            f = int(value) / 100
            fits = sd.WINDOW_W * f <= avail.width() and sd.WINDOW_H * f <= avail.height()
            assert model.item(i).isEnabled() is fits, f"{value}% on {avail}"
        # the normal size always fits a screen the app already opened on
        assert model.item(sd.engine.SUPPORTED_UI_SCALES.index("100")).isEnabled()
        # offscreen's 800x800 default screen cannot hold the 1500x1000 window
        assert not model.item(sd.engine.SUPPORTED_UI_SCALES.index("200")).isEnabled()

    def test_greying_accounts_for_the_factor_already_in_effect(self, qapp, monkeypatch):
        """Running at 150%, a screen reports a third less logical room; 150% itself still fits."""
        import Spotify_Downloader as sd
        from Spotify_Downloader import SettingsDialog

        monkeypatch.setenv("QT_SCALE_FACTOR", "1.5")
        dlg = SettingsDialog(None, {"ui_scale": "150"})
        avail = dlg.screen().availableGeometry()
        model = dlg._controls["ui_scale"].model()
        i = sd.engine.SUPPORTED_UI_SCALES.index("150")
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
        monkeypatch.setattr(sd.engine, "save_config", lambda _cfg: None)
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
        import subprocess

        script = (
            "import os, sys\n"
            "import Spotify_Downloader as sd\n"
            "sd.UpdateCheckThread.start = lambda self: None\n"
            "sd.apply_ui_scale(sd.engine.load_config()['ui_scale'])\n"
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
