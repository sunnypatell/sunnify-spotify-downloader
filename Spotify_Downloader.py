#
"""
Sunnify (Spotify Downloader)
Copyright (C) 2024-2026 Sunny Patel <sunnypatel124555@gmail.com>

EDUCATIONAL PROJECT DISCLAIMER:
This software is a student portfolio project developed for educational purposes only.
It is intended to demonstrate software engineering skills and is provided free of charge.
Users are solely responsible for ensuring compliance with applicable laws in their jurisdiction.
This software should only be used with content you own or have permission to download.
See DISCLAIMER.md for full terms.

For the program to work, the playlist URL pattern must follow the format of
/playlist/abcdefghijklmnopqrstuvwxyz... If the program stops working, email
<sunnypatel124555@gmail.com> or open an issue in the repository.
"""

from __future__ import annotations

import collections
import contextlib
import logging
import os
import signal
import sys
import threading
import time
import webbrowser

import requests
from PyQt6.QtCore import (
    Qt,
    QThread,
    QTimer,
    pyqtSignal,
    pyqtSlot,
)

import sunnify_engine as engine
from spotifydown_api import SpotifyDownAPIError, has_short_link, resolve_short_links

# The window needs qt's gui libraries, and those need a display stack (libGL, libEGL,
# xkbcommon) that a server or a container doesn't have. The commands this file hands to
# sunnify_cli use none of it, so a failed import here only matters when a window is asked for.
try:
    from PyQt6.QtGui import QCursor, QIcon, QImage, QKeySequence, QShortcut
    from PyQt6.QtWidgets import (
        QApplication,
        QCheckBox,
        QDialog,
        QDialogButtonBox,
        QFileDialog,
        QGraphicsDropShadowEffect,
        QHBoxLayout,
        QMainWindow,
        QMessageBox,
        QPushButton,
        QVBoxLayout,
    )

    from sunnify_ui import PreviewPanel, WheelSafeComboBox
    from Template import Ui_MainWindow
except ImportError as _gui_error:
    GUI_IMPORT_ERROR: ImportError | None = _gui_error
    # inert bases, so the window classes below still define
    QDialog = QMainWindow = type("_NoGui", (), {})  # type: ignore[misc,assignment]
    Ui_MainWindow = type("_NoGuiForm", (), {})  # type: ignore[misc,assignment]
else:
    GUI_IMPORT_ERROR = None

log = engine.log


def _exit_now(code: int) -> None:
    """End the process while a thread is still waiting on the network.

    Nothing can stop such a thread, and Python can abort when one runs on into its shutdown."""
    engine._drop_cookie_copies()
    log.info("==== sunnify session end ====")
    os._exit(code)


# the frameless card is a fixed composition; this is its size in logical pixels
WINDOW_W, WINDOW_H = 750, 500
# the longest a closed window waits for the songs in progress
CLOSE_WAIT_MS = 60_000
# the longest quitting waits for tags being written; Windows gives a logout five seconds
LAST_TAGS_WAIT_S = 2


_UI_SCALE_ENV = "QT_SCALE_FACTOR"
_ui_scale_env_is_ours = False


def apply_ui_scale(scale: str) -> None:
    """Size the whole window, fonts included, from the saved setting.

    Qt reads QT_SCALE_FACTOR once, before QApplication exists, and multiplies
    it onto the system's scaling, so a change needs a relaunch. A value already
    in the environment wins, which is Qt's own convention.
    ref: https://doc.qt.io/qt-6/highdpi.html#environment-variable-reference
    """
    global _ui_scale_env_is_ours
    if os.environ.get(_UI_SCALE_ENV):
        log.info("ui scale: %s=%s from the environment", _UI_SCALE_ENV, os.environ[_UI_SCALE_ENV])
        return
    if scale not in engine.SUPPORTED_UI_SCALES or scale == "100":
        return
    os.environ[_UI_SCALE_ENV] = f"{int(scale) / 100:g}"
    _ui_scale_env_is_ours = True
    log.info("ui scale: %s%%", scale)


def _current_ui_factor() -> float:
    """The factor this process runs at, 1 when none is set."""
    try:
        return float(os.environ.get(_UI_SCALE_ENV) or 1) or 1.0
    except ValueError:
        return 1.0


def _relaunch_command() -> tuple[str, list[str]]:
    """This same app, started again: the frozen binary, or python on the script."""
    if getattr(sys, "frozen", False):
        return sys.executable, []
    return sys.executable, [os.path.abspath(sys.argv[0])]


def relaunch_app() -> bool:
    """Start a fresh, detached instance of the app; the caller quits this one."""
    from PyQt6.QtCore import QProcess, QProcessEnvironment

    program, args = _relaunch_command()
    proc = QProcess()
    proc.setProgram(program)
    proc.setArguments(args)
    proc.setWorkingDirectory(os.getcwd())
    env = QProcessEnvironment.systemEnvironment()
    # the factor this process set for itself must not pin the next one to it
    if _ui_scale_env_is_ours:
        env.remove(_UI_SCALE_ENV)
    if getattr(sys, "frozen", False):
        # a onefile build spawned from itself is a worker sharing the parent's unpacked
        # files, which the parent deletes on exit; this makes it a fresh instance instead
        # ref: https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html
        env.insert("PYINSTALLER_RESET_ENVIRONMENT", "1")
    proc.setProcessEnvironment(env)
    ok, _pid = proc.startDetached()
    if not ok:
        log.warning("relaunch failed: %s %s", program, args)
    return ok


class UpdateCheckThread(QThread):
    """Runs _check_for_update off the UI thread and signals if a release is newer."""

    update_available = pyqtSignal(str, str)  # (latest_version, release_url)

    def __init__(self, current_version: str):
        super().__init__()
        self._current = current_version

    def run(self):
        result = engine._check_for_update(self._current)
        if result:
            self.update_available.emit(result[0], result[1])


class ShortLinkThread(QThread):
    """Asks Spotify which links the short ones in a text stand for."""

    def __init__(self, text: str):
        super().__init__()
        self.text = text
        self.problem = ""

    def run(self):
        try:
            self.text = resolve_short_links(self.text)
        except SpotifyDownAPIError as exc:
            self.problem = str(exc)
        except Exception as exc:  # one that leaves a qt thread ends the app
            log.exception("short link lookup failed for %s", self.text)
            self.problem = f"{exc}"


class ScraperThread(QThread):
    """Runs one link's download. The engine tells its news on worker threads; the signals here
    bring it to the window's own."""

    progress_update = pyqtSignal(str)
    PlaylistCompleted = pyqtSignal(str)
    song_Album = pyqtSignal(str)
    song_meta = pyqtSignal(dict)
    add_song_meta = pyqtSignal(dict)
    count_updated = pyqtSignal(int)
    dlprogress_signal = pyqtSignal(int)
    Resetprogress_signal = pyqtSignal(int)
    error_signal = pyqtSignal(str)
    status_signal = pyqtSignal(str)

    def __init__(
        self,
        spotify_link,
        music_folder=None,
        cancel_event: threading.Event | None = None,
        **scraper_opts,
    ):
        super().__init__()
        self.spotify_link = spotify_link
        self.music_folder = music_folder or os.path.join(os.getcwd(), "music")
        self._cancel_event = cancel_event or threading.Event()
        # MusicScraper's explicit signature validates the option names
        self.scraper = engine.MusicScraper(cancel_event=self._cancel_event, **scraper_opts)
        for name in (
            "PlaylistCompleted",
            "song_Album",
            "song_meta",
            "add_song_meta",
            "count_updated",
            "dlprogress_signal",
            "Resetprogress_signal",
            "error_signal",
            "status_signal",
        ):
            # looked up each time: a kept signal.emit crashes once qt has deleted this object
            getattr(self.scraper, name).connect(
                lambda news, name=name: getattr(self, name).emit(news)
            )

    def request_cancel(self):
        """Request cancellation of the download."""
        self._cancel_event.set()

    def run(self):
        self.progress_update.emit("Scraping started...")
        try:
            self.scraper.scrape(self.spotify_link, self.music_folder)
        except Exception as e:
            log.exception("scrape failed for %s", self.spotify_link)
            self.progress_update.emit(f"{e}")


class WritingMetaTagsThread(QThread):
    tags_success = pyqtSignal(str)

    def __init__(self, tags, filename):
        super().__init__()
        self.tags = tags
        self.filename = filename

    def run(self):
        words = engine.write_tags(self.tags, self.filename)
        if words:
            self.tags_success.emit(words)


class DownloadThumbnail(QThread):
    """Fetch and decode one cover off the main thread; the url rides along so the
    panel can drop art for a track it has already moved on from."""

    thumbnail_ready = pyqtSignal(str, object)  # url, QImage

    def __init__(self, url):
        super().__init__()
        self.url = url

    def run(self):
        if not self.url:
            return
        try:
            response = requests.get(self.url, stream=True, timeout=10)
            if response.status_code == 200:
                image = QImage()
                if image.loadFromData(response.content):
                    self.thumbnail_ready.emit(self.url, image)
        except Exception as exc:
            log.debug("thumbnail fetch failed: %s", exc)


# one has a box in the main window, the other is set with `sunnify config`
_NOT_IN_THE_DIALOG = ("add_meta_tags", "cookies_file")


class SettingsDialog(QDialog):
    """The engine's settings form as one dialog, plus a preview of the filename."""

    def __init__(self, parent, config: dict):
        super().__init__(parent)
        self.setWindowTitle("Sunnify Settings")
        self.setModal(True)
        # min width so long macOS paths fit; height is sized at the end once hints exist
        self.setMinimumWidth(560)
        self._config = dict(config)

        from PyQt6.QtWidgets import QLabel

        self._rows = [r for r in engine.settings_form() if r["key"] not in _NOT_IN_THE_DIALOG]
        values = engine.form_values(self._config)
        self._controls = {row["key"]: self._control(row, values[row["key"]]) for row in self._rows}

        self._filename_preview = QLabel()
        self._filename_preview.setStyleSheet("font-weight: 600;")
        self._controls["format"].currentTextChanged.connect(self._on_format_change)
        self._controls["format"].currentTextChanged.connect(self._update_filename_preview)
        self._controls["include_track_number"].toggled.connect(self._update_filename_preview)
        self._controls["filename_style"].currentTextChanged.connect(self._update_filename_preview)
        self._disable_scales_larger_than_screen()
        self._on_format_change(self._controls["format"].currentText())
        self._update_filename_preview()

        # Each setting owns its height as a QFrame+QVBoxLayout block:
        # QFormLayout computes row height from the label column and clips
        # word-wrapped hints, this lets every hint take the lines it needs.
        from PyQt6.QtGui import QFontMetrics, QPalette
        from PyQt6.QtWidgets import QFrame, QSizePolicy

        browse = QPushButton("Choose folder")
        browse.clicked.connect(self._choose_folder)
        folder_row = QHBoxLayout()
        folder_row.addWidget(self._controls["download_path"], 1)
        folder_row.addWidget(browse)

        # one list so the label column is measured from the longest label, not a magic width
        _settings = []
        for row in self._rows:
            control = folder_row if row["key"] == "download_path" else self._controls[row["key"]]
            _settings.append((f"{row['label']}:", control, row["hint"]))
            if row["key"] == "filename_style":
                _settings.append(("Filename preview:", self._filename_preview, ""))
        _fm = QFontMetrics(self.font())
        LABEL_W = max(_fm.horizontalAdvance(lbl) for lbl, _, _ in _settings) + 8

        # muted palette text so hints stay readable on light (win/linux) and dark (mac) themes
        _fg = self.palette().color(QPalette.ColorRole.WindowText)
        _hint_color = f"rgba({_fg.red()}, {_fg.green()}, {_fg.blue()}, 175)"

        def _setting_block(label_text: str, control, hint_text: str) -> QFrame:
            container = QFrame()
            box = QVBoxLayout(container)
            box.setSpacing(4)
            box.setContentsMargins(0, 0, 0, 12)  # visual gap between settings

            # Top row: label + control side-by-side, label fixed-width so all
            # the controls in different blocks line up vertically.
            row = QHBoxLayout()
            row.setSpacing(10)
            row.setContentsMargins(0, 0, 0, 0)
            name = QLabel(label_text)
            name.setMinimumWidth(LABEL_W)
            name.setMaximumWidth(LABEL_W)
            name.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            row.addWidget(name)
            # a screen reader reads the buddy's text as the control's name
            if isinstance(control, QHBoxLayout):
                row.addLayout(control, 1)
                name.setBuddy(control.itemAt(0).widget())
            else:
                row.addWidget(control, 1)
                name.setBuddy(control)
            box.addLayout(row)

            # Hint below, indented to start under the control column so it
            # visually associates with the control rather than the label.
            if hint_text:
                hint = QLabel(hint_text)
                hint.setWordWrap(True)
                hint.setStyleSheet(f"color: {_hint_color}; font-size: 11px;")
                hint.setContentsMargins(LABEL_W + 12, 2, 4, 0)
                hint.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
                box.addWidget(hint)
            return container

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        # Gives users a one-click way to grab the log file to attach to a bug
        # report, without hunting through ~/Library/Logs or %LOCALAPPDATA%.
        open_logs = btns.addButton("Open logs folder", QDialogButtonBox.ButtonRole.ActionRole)
        open_logs.setToolTip(engine.log_file_path())
        open_logs.clicked.connect(self._open_logs)

        from PyQt6.QtWidgets import QScrollArea, QWidget

        class _FitScroll(QScrollArea):
            # a shown bar narrows the word-wrapped hints into more lines, which keeps it
            # needed, so whether the page fits is judged at the width it has without one
            def resizeEvent(self, event):
                full = self.maximumViewportSize()
                page = self.widget()
                fits = page is not None and (
                    page.layout().totalHeightForWidth(full.width()) <= full.height()
                )
                self.setVerticalScrollBarPolicy(
                    Qt.ScrollBarPolicy.ScrollBarAlwaysOff
                    if fits
                    else Qt.ScrollBarPolicy.ScrollBarAsNeeded
                )
                super().resizeEvent(event)

        rows_host = QWidget()
        rows = QVBoxLayout(rows_host)
        rows.setSpacing(0)
        rows.setContentsMargins(0, 0, 0, 0)
        for _label, _control, _hint in _settings:
            rows.addWidget(_setting_block(_label, _control, _hint))
        rows.addStretch(1)

        # settings scroll when the screen can't fit them (small laptops,
        # windows dpi scaling); the ok/cancel row never leaves the screen
        self._scroll = _FitScroll()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setWidget(rows_host)

        layout = QVBoxLayout(self)
        layout.addWidget(self._scroll, 1)
        layout.addWidget(btns)

        # open at the height the settings need, clamped to the screen so small laptops
        # and dpi scaling scroll instead of clipping. the hints word-wrap, so the rows
        # are measured at the width they will get, plus what the layout puts around them
        rows.activate()
        screen = self.screen() or QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else None
        content_w = max(rows_host.sizeHint().width() + 40, 620)
        if avail is not None:
            content_w = min(content_w, int(avail.width() * 0.9))
        layout.activate()
        edge = layout.contentsMargins()
        rows_w = content_w - edge.left() - edge.right()
        around = layout.totalSizeHint().height() - self._scroll.sizeHint().height()
        content_h = rows.totalHeightForWidth(rows_w) + around
        if avail is not None:
            content_h = min(content_h, int(avail.height() * 0.9))
        self.resize(content_w, content_h)

    def _control(self, row: dict, value):
        """The widget for one row of the form, showing the value it has now."""
        from PyQt6.QtWidgets import QLineEdit

        if row["kind"] == "bool":
            box = QCheckBox()
            box.setChecked(value)
            return box
        if row["kind"] == "choice":
            combo = WheelSafeComboBox()
            for choice, label in row["choices"]:
                combo.addItem(label, choice)
            combo.setCurrentIndex(combo.findData(value))
            return combo
        # Read-only QLineEdit: long paths scroll instead of truncating;
        # tooltip carries the full value.
        path = QLineEdit(value or "(not set)")
        path.setReadOnly(True)
        path.setFrame(False)
        path.setCursorPosition(0)
        path.setToolTip(path.text())
        path.setStyleSheet("QLineEdit { background: transparent; padding: 0; }")
        return path

    def _open_logs(self):
        """Reveal the log folder in the OS file manager."""
        from PyQt6.QtCore import QUrl
        from PyQt6.QtGui import QDesktopServices

        log_dir = engine._log_dir()
        with contextlib.suppress(OSError):
            os.makedirs(log_dir, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(log_dir))

    def _choose_folder(self):
        path = self._controls["download_path"]
        start = path.text() if os.path.isdir(path.text()) else os.path.expanduser("~")
        folder = QFileDialog.getExistingDirectory(
            self,
            "Select Download Folder",
            start,
            QFileDialog.Option.ShowDirsOnly | QFileDialog.Option.DontResolveSymlinks,
        )
        if folder:
            # Only append "Sunnify" when the user picked a non-Sunnify folder,
            # otherwise re-selecting the existing destination creates nested
            # Sunnify/Sunnify/... paths.
            chosen = (
                folder
                if os.path.basename(folder.rstrip(os.sep)) == "Sunnify"
                else os.path.join(folder, "Sunnify")
            )
            path.setText(chosen)
            path.setCursorPosition(0)
            path.setToolTip(chosen)

    def _on_format_change(self, fmt: str) -> None:
        """Grey out what makes no difference to this format, like the bitrate to flac."""
        for row in self._rows:
            if row["formats"]:
                self._controls[row["key"]].setEnabled(fmt in row["formats"])

    def _disable_scales_larger_than_screen(self) -> None:
        """Grey out sizes at which the window would not fit this screen.

        The window is WINDOW_W x WINDOW_H at the factor in effect now, so a
        candidate size changes it in proportion to that factor."""
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        current = _current_ui_factor()
        sizes = self._controls["ui_scale"]
        for i in range(sizes.count()):
            factor = int(sizes.itemData(i)) / 100 / current
            fits = WINDOW_W * factor <= avail.width() and WINDOW_H * factor <= avail.height()
            sizes.model().item(i).setEnabled(fits)

    def _update_filename_preview(self) -> None:
        style = self._controls["filename_style"]
        stem = "Song" if style.currentData() == "song" else style.currentText()
        prefix = "01. " if self._controls["include_track_number"].isChecked() else ""
        ext = engine.SUPPORTED_FORMATS[self._controls["format"].currentData()]["ext"]
        self._filename_preview.setText(f"{prefix}{stem}.{ext}")

    def result_config(self) -> dict:
        for row in self._rows:
            control = self._controls[row["key"]]
            if row["kind"] == "bool":
                value = control.isChecked()
            else:
                value = control.currentData() if row["kind"] == "choice" else control.text()
            engine.apply_form_value(self._config, row["key"], value)
        return self._config


class UpdateNotifier(QDialog):
    """Toast-style 'new version available' card. Static copy, dynamic versions,
    so there's no per-release content to maintain. Download opens the releases
    page (where the auto-generated changelog already lives)."""

    def __init__(self, parent, current: str, latest: str, url: str):
        super().__init__(parent)
        from PyQt6.QtGui import QColor, QFont, QFontMetrics
        from PyQt6.QtWidgets import QFrame, QLabel, QWidget

        self._url = url
        self.setWindowTitle("Update available")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setModal(True)
        self.setFont(QFont("Arial", 10))

        green, green_hover = "#1ED760", "#1FE968"
        cyan, purple = "rgba(80, 214, 255, 255)", "rgba(112, 32, 213, 255)"
        ink, mute = "#15151F", "#7A7A8C"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 26, 28, 30)  # room for the drop shadow
        # fractional dpi under-measures the wrapped body and squeezes the card (#64)
        outer.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)

        card = QFrame()
        card.setObjectName("card")
        card.setFixedWidth(430)
        card.setStyleSheet("QFrame#card{background:#FFFFFF;border-radius:18px;}")
        if self.devicePixelRatioF() >= 1:
            shadow = QGraphicsDropShadowEffect(blurRadius=48, xOffset=0, yOffset=16)
            shadow.setColor(QColor(20, 10, 40, 110))
            card.setGraphicsEffect(shadow)
        else:  # qt draws the shadow with black edges here; a line keeps white apart from white
            card.setStyleSheet(card.styleSheet() + "QFrame#card{border:1px solid #C9C9D6;}")
        outer.addWidget(card)

        v = QVBoxLayout(card)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        header = QFrame()
        header.setObjectName("hdr")
        header.setStyleSheet(
            "QFrame#hdr{border-top-left-radius:18px;border-top-right-radius:18px;"
            f"background:qlineargradient(spread:pad, x1:0, y1:0, x2:1, y2:1,"
            f"stop:0.23 {cyan}, stop:0.81 {purple});}}"
        )
        hv = QVBoxLayout(header)
        hv.setContentsMargins(26, 20, 26, 22)
        hv.setSpacing(0)  # gaps are set explicitly between rows below

        eyebrow = QLabel("UPDATE AVAILABLE")
        ef = QFont("Arial", 9, QFont.Weight.Bold)
        ef.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.5)
        eyebrow.setFont(ef)
        eyebrow.setStyleSheet("color: rgba(255,255,255,0.85);")
        hv.addWidget(eyebrow)
        hv.addSpacing(8)

        name = QLabel("Sunnify")
        nfont = QFont("Arial", 22, QFont.Weight.Bold)
        name.setFont(nfont)
        name.setStyleSheet("color: #FFFFFF;")
        # large bold glyphs exceed QLabel's tight default box; reserve full height
        name.setMinimumHeight(QFontMetrics(nfont).height() + 10)
        hv.addWidget(name)
        hv.addSpacing(10)  # clear gap so the 'y' descender never crowds the version line

        # current -> new, read left to right; new version brighter/bold to draw the eye
        prog = QLabel(
            f'<span style="color:rgba(255,255,255,0.8)">{current}</span>'
            "&nbsp;&nbsp;&#8594;&nbsp;&nbsp;"
            f'<span style="color:#FFFFFF;font-weight:bold">{latest}</span>'
        )
        pfont = QFont("Arial", 13)
        prog.setFont(pfont)
        prog.setMinimumHeight(QFontMetrics(pfont).height() + 6)
        hv.addWidget(prog)
        v.addWidget(header)

        body = QWidget()
        bv = QVBoxLayout(body)
        bv.setContentsMargins(26, 22, 26, 6)
        msg = QLabel(
            "A newer version of Sunnify is available. Download it from the "
            "releases page to get the latest fixes and improvements."
        )
        msg.setWordWrap(True)
        msg.setFont(QFont("Arial", 10))
        msg.setStyleSheet(f"color: {mute};")
        bv.addWidget(msg)
        v.addWidget(body)

        footer = QWidget()
        fv = QHBoxLayout(footer)
        fv.setContentsMargins(26, 8, 26, 22)
        fv.setSpacing(10)

        later = QPushButton("Remind me later")
        later.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        later.setFont(QFont("Arial", 10, QFont.Weight.Bold))
        later.setFixedHeight(40)
        later.setStyleSheet(
            f"QPushButton{{background:transparent;color:{mute};border:none;}}"
            f"QPushButton:hover{{color:{ink};}}"
        )
        later.clicked.connect(self.reject)
        fv.addWidget(later)
        fv.addStretch(1)

        download = QPushButton("Download")
        download.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        download.setFont(QFont("Arial", 10, QFont.Weight.Bold))
        download.setFixedSize(132, 40)
        download.setStyleSheet(
            f"QPushButton{{background:{green};color:white;border-radius:10px;}}"
            f"QPushButton:hover{{background:{green_hover};}}"
        )
        download.clicked.connect(self._open_releases)
        fv.addWidget(download)
        v.addWidget(footer)

    def _open_releases(self):
        from PyQt6.QtCore import QUrl
        from PyQt6.QtGui import QDesktopServices

        if not QDesktopServices.openUrl(QUrl(self._url)):
            log.warning("could not open releases page in browser: %s", self._url)
        self.accept()


class StarPromptNotifier(QDialog):
    """One-time 'star the repo' card, shown the moment the first song of the
    user's first download lands on disk (owner call: value is proven by a
    real file and the user is mid-wait; huge playlists never reach
    'complete' in one sitting, so completion was the wrong hook). Same card
    pattern as UpdateNotifier so it inherits the high-dpi behaviour verified
    for 2.0.13. Shown exactly once per install: the config flag is persisted
    before the dialog opens, so even a crash mid-dialog can never make it
    nag twice."""

    def __init__(self, parent):
        super().__init__(parent)
        from PyQt6.QtGui import QColor, QFont, QFontMetrics
        from PyQt6.QtWidgets import QFrame, QLabel, QWidget

        self._url = f"https://github.com/{engine.GITHUB_REPO}"
        self.setWindowTitle("Enjoying Sunnify?")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setModal(True)
        self.setFont(QFont("Arial", 10))

        green, green_hover = "#1ED760", "#1FE968"
        cyan, purple = "rgba(80, 214, 255, 255)", "rgba(112, 32, 213, 255)"
        ink, mute = "#15151F", "#7A7A8C"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 26, 28, 30)  # room for the drop shadow
        # fractional dpi under-measures the wrapped body and squeezes the card (#64)
        outer.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)

        card = QFrame()
        card.setObjectName("card")
        card.setFixedWidth(430)
        card.setStyleSheet("QFrame#card{background:#FFFFFF;border-radius:18px;}")
        if self.devicePixelRatioF() >= 1:
            shadow = QGraphicsDropShadowEffect(blurRadius=48, xOffset=0, yOffset=16)
            shadow.setColor(QColor(20, 10, 40, 110))
            card.setGraphicsEffect(shadow)
        else:  # qt draws the shadow with black edges here; a line keeps white apart from white
            card.setStyleSheet(card.styleSheet() + "QFrame#card{border:1px solid #C9C9D6;}")
        outer.addWidget(card)

        v = QVBoxLayout(card)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        header = QFrame()
        header.setObjectName("hdr")
        header.setStyleSheet(
            "QFrame#hdr{border-top-left-radius:18px;border-top-right-radius:18px;"
            f"background:qlineargradient(spread:pad, x1:0, y1:0, x2:1, y2:1,"
            f"stop:0.23 {cyan}, stop:0.81 {purple});}}"
        )
        hv = QVBoxLayout(header)
        hv.setContentsMargins(26, 20, 26, 22)
        hv.setSpacing(0)  # gaps are set explicitly between rows below

        eyebrow = QLabel("FIRST SONG DOWNLOADED")
        ef = QFont("Arial", 9, QFont.Weight.Bold)
        ef.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.5)
        eyebrow.setFont(ef)
        eyebrow.setStyleSheet("color: rgba(255,255,255,0.85);")
        hv.addWidget(eyebrow)
        hv.addSpacing(8)

        name = QLabel("Enjoying Sunnify?")
        nfont = QFont("Arial", 22, QFont.Weight.Bold)
        name.setFont(nfont)
        name.setStyleSheet("color: #FFFFFF;")
        # large bold glyphs exceed QLabel's tight default box; reserve full height
        name.setMinimumHeight(QFontMetrics(nfont).height() + 10)
        hv.addWidget(name)
        hv.addSpacing(6)  # descender room; 'j'/'y'/'g' tails clip at 1.5x without it
        v.addWidget(header)

        body = QWidget()
        bv = QVBoxLayout(body)
        bv.setContentsMargins(26, 22, 26, 6)
        msg = QLabel(
            "A star on GitHub keeps this project alive - it's how new people "
            "find Sunnify, and it takes five seconds. This asks once and never "
            "again."
        )
        msg.setWordWrap(True)
        msg.setFont(QFont("Arial", 10))
        msg.setStyleSheet(f"color: {mute};")
        bv.addWidget(msg)
        v.addWidget(body)

        footer = QWidget()
        fv = QHBoxLayout(footer)
        fv.setContentsMargins(26, 8, 26, 22)
        fv.setSpacing(10)

        later = QPushButton("Maybe later")
        later.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        later.setFont(QFont("Arial", 10, QFont.Weight.Bold))
        later.setFixedHeight(40)
        # pad right so the invisible hit area matches the other card's dismiss
        later.setStyleSheet(
            f"QPushButton{{background:transparent;color:{mute};border:none;"
            "text-align:left;padding-right:32px;}"
            f"QPushButton:hover{{color:{ink};}}"
        )
        later.clicked.connect(self.reject)
        fv.addWidget(later)
        fv.addStretch(1)

        star = QPushButton("Star on GitHub")
        star.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        sfont = QFont("Arial", 10, QFont.Weight.Bold)
        star.setFont(sfont)
        star.setFixedHeight(40)
        # metrics-derived width; a fixed box clips when linux substitutes arial
        star.setMinimumWidth(QFontMetrics(sfont).horizontalAdvance("Star on GitHub") + 44)
        star.setStyleSheet(
            f"QPushButton{{background:{green};color:white;border-radius:10px;"
            "padding-left:18px;padding-right:18px;}"
            f"QPushButton:hover{{background:{green_hover};}}"
        )
        star.clicked.connect(self._open_repo)
        fv.addWidget(star)
        v.addWidget(footer)

    def _open_repo(self):
        from PyQt6.QtCore import QUrl
        from PyQt6.QtGui import QDesktopServices

        if not QDesktopServices.openUrl(QUrl(self._url)):
            log.warning("could not open repo page in browser: %s", self._url)
        self.accept()


# Main Window
class MainWindow(QMainWindow, Ui_MainWindow):
    def __init__(self):
        """MainWindow constructor"""
        super().__init__()
        self.setupUi(self)
        # let the options row size to its content so "Add Meta Tags" isn't clipped
        # by the .ui's fixed-width container (varies with font/locale/dpi)
        self.horizontalLayoutWidget_5.adjustSize()

        self.preview_panel = PreviewPanel(self.frame, self.SongDownloadprogress, self.centralwidget)

        # Load persisted user config so format/quality/folder survive restarts
        self._config: dict = {}
        self._config_stamp = None
        self._read_config()
        self._active_threads = []  # Keep references to running threads to prevent GC crashes
        self._is_downloading = False  # Track download state for stop button
        self._status_settled = False  # the status line holds a run's closing words
        self._closing = False  # the user closed the window; it goes once the songs in progress land
        self._queue: collections.deque[str] = collections.deque()
        self._lookups: list[ShortLinkThread] = []  # links entered and still being looked up
        self._looked_up = ""  # the last answer; a short link left in it leads to no music
        self._current_link = ""
        self._links_run = 0  # since the window was last idle
        self._link_notes: list[str] = []  # which of those did not go in full, and why
        self._last_words = ""  # the run's own, whatever else the status line showed since
        self._idle_placeholder = self.PlaylistLink.placeholderText()
        self._cancel_event = threading.Event()  # Event for cooperative thread cancellation

        self.PlaylistLink.returnPressed.connect(self._on_link_entered)
        self.DownloadBtn.clicked.connect(self.on_returnButton)
        # the first click already turned the button into Stop
        self.DownloadBtn.mouseDoubleClickEvent = lambda event: event.accept()

        self.showPreviewCheck.toggled.connect(self.show_preview)
        # on unless the user turned it off: an unticked box means files with no tags or cover
        self.AddMetaDataCheck.setChecked(bool(self._config.get("add_meta_tags", True)))
        self.AddMetaDataCheck.toggled.connect(self._remember_meta_tags)

        self.Closed.clicked.connect(self.exitprogram)
        self.Select_Home.clicked.connect(self.Linkedin)
        self.SettingsBtn.clicked.connect(self.open_settings)
        QShortcut(QKeySequence("Ctrl+,"), self, activated=self.open_settings)  # cmd+, on macOS
        self.setAcceptDrops(True)

        # check for a newer release in the background; fail-silent, shows a toast only if found
        self._update_thread = UpdateCheckThread(engine.__version__)
        self._update_thread.update_available.connect(self._show_update_notifier)
        self._active_threads.append(self._update_thread)
        self._update_thread.start()

    @pyqtSlot(str, str)
    def _show_update_notifier(self, latest: str, url: str):
        if self._closing:
            return
        if QApplication.activeModalWidget() is not None:
            # never stack on another toast; the check simply runs again next launch
            log.info("update notifier skipped: another modal dialog is active")
            return
        log.info("update available: %s -> %s; showing notifier", engine.__version__, latest)
        UpdateNotifier(self, engine.__version__, latest, url).exec()

    @pyqtSlot(int)
    def _maybe_show_star_prompt(self, count: int):
        """One-time star ask the moment the first song of the user's first
        run lands on disk. Skipped after a Stop (a beg right then reads as
        nagging). Deferred cases (update toast on screen) retry naturally
        when the next song lands - the flag only persists once the dialog
        actually shows, so the one shot is never burned silently."""
        if self._config.get("star_prompt_shown"):
            return
        # count ticks per finished track either way, so a fully failed run
        # would otherwise beg for a star having saved nothing
        if count - self._failed_track_count() < 1:
            return
        if self._cancel_event.is_set():
            return
        if QApplication.activeModalWidget() is not None:
            # never stack on the update notifier; the next landed song retries
            log.info("star prompt deferred: another modal dialog is active")
            return
        # persist before showing so a crash mid-dialog can never re-prompt
        self._save_config(star_prompt_shown=True)
        log.info("first song landed - showing one-time star prompt")
        StarPromptNotifier(self).exec()

    @staticmethod
    def _config_file_stamp():
        """Differs after every save, which swaps in a new file. None without readable settings."""
        import json

        # a typo from an editor must not cost the open window the settings it has
        with contextlib.suppress(OSError, ValueError), open(engine._config_path(), "rb") as f:
            info = os.fstat(f.fileno())
            if isinstance(json.load(f), dict):
                return info.st_ino, info.st_mtime_ns
        return None

    def _read_config(self):
        """Take in what `sunnify config` or a second window saved since the last look."""
        stamp = self._config_file_stamp()
        # an unchanged file is not read again: settings that could not be saved still count
        if self._config and (stamp is None or stamp == self._config_stamp):
            return
        self._config_stamp = stamp
        self._config = engine.load_config()
        self.download_path = self._config.get("download_path") or self._get_default_download_path()
        self._download_path_set = bool(self._config.get("download_path"))

    def _save_config(self, **changes):
        """Save these settings and leave the others as the file has them now."""
        self._read_config()
        self._config.update(changes)
        if changes.get("download_path"):
            self.download_path = changes["download_path"]
            self._download_path_set = True
        engine.save_config(self._config)
        self._config_stamp = self._config_file_stamp()

    def _get_default_download_path(self):
        """Get a sensible default download path that's writable."""
        # Try user's Music folder first
        home = os.path.expanduser("~")
        music_folder = os.path.join(home, "Music", "Sunnify")

        # On Windows, Music might be in a different location
        if sys.platform == "win32":
            try:
                import winreg

                key = winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders",
                )
                music_folder = os.path.join(winreg.QueryValueEx(key, "My Music")[0], "Sunnify")
                winreg.CloseKey(key)
            except Exception:
                music_folder = os.path.join(home, "Music", "Sunnify")

        return music_folder

    def _ensure_download_path(self):
        """Ensure download path exists and is writable. Returns True if valid."""
        try:
            os.makedirs(self.download_path, exist_ok=True)
            # Test write access
            test_file = os.path.join(self.download_path, ".sunnify_test")
            with open(test_file, "w") as f:
                f.write("test")
            os.remove(test_file)
            return True
        except OSError as exc:
            log.error("download path not writable: %s (%s)", self.download_path, exc)
            return False

    def _prompt_download_location(self):
        """Prompt user to select download location. Returns True if selected."""
        folder = QFileDialog.getExistingDirectory(
            self,
            "Select Download Folder",
            os.path.expanduser("~"),
            QFileDialog.Option.ShowDirsOnly | QFileDialog.Option.DontResolveSymlinks,
        )
        if folder:
            # Keep downloads contained in a "Sunnify" subfolder, but avoid
            # creating nested Sunnify/Sunnify/... paths when the user picked
            # a folder that's already named Sunnify.
            if os.path.basename(folder.rstrip(os.sep)) != "Sunnify":
                folder = os.path.join(folder, "Sunnify")
            self._save_config(download_path=folder)
            return True
        return False

    def open_settings(self):
        """Full settings dialog: folder + audio format + bitrate."""
        self._read_config()
        before = dict(self._config)
        dialog = SettingsDialog(self, {**before, "download_path": self.download_path})
        if dialog.exec() == QDialog.DialogCode.Accepted:
            new = dialog.result_config()
            chosen = {s.key: s.coerce(new.get(s.key, s.default)) for s in engine.SETTINGS}
            changed = {k: v for k, v in chosen.items() if v != before.get(k)}
            self._save_config(**changed)
            self.statusMsg.setText("Settings saved")
            if "ui_scale" in changed:
                self._apply_new_ui_scale()

    def _apply_new_ui_scale(self):
        """A new window size needs a fresh process; offer one when nothing would be cut short."""
        if self._is_downloading or not self._ask_restart():
            self.statusMsg.setText("Window size applies when Sunnify next opens")
            return
        if relaunch_app():
            QApplication.quit()
            return
        self.statusMsg.setText("Couldn't restart; the window size applies when Sunnify next opens")

    def _ask_restart(self) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("Window size")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText("Restart Sunnify now to apply the new window size?")
        restart = box.addButton("Restart now", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Later", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(restart)
        box.exec()
        return box.clickedButton() is restart

    @pyqtSlot()
    def on_returnButton(self):
        # If already downloading, stop the download
        if self._is_downloading:
            self._stop_download()
            return
        if self._look_up_short_links():
            return

        links = self.PlaylistLink.text().split()
        if not links:
            self.statusMsg.setText("Please enter a Spotify URL")
            return

        if not engine.get_ffmpeg_path():
            if sys.platform == "win32":
                instructions = (
                    "Install FFmpeg on Windows using:\n"
                    "  winget install Gyan.FFmpeg\n"
                    "or\n"
                    "  choco install ffmpeg\n\n"
                    "Then restart Sunnify."
                )
            elif sys.platform == "darwin":
                instructions = "Install FFmpeg on macOS using:\n  brew install ffmpeg"
            else:
                instructions = "Install FFmpeg on Linux using:\n  sudo apt install ffmpeg"
            self.statusMsg.setText("FFmpeg not found")
            QMessageBox.critical(
                self,
                "FFmpeg Required",
                f"FFmpeg is required for audio downloads and conversion but was not found on your system.\n\n{instructions}",
            )
            return

        self._read_config()
        cookies = self._config.get("cookies_file")
        problem = engine.cookies_problem(os.path.expanduser(cookies)) if cookies else None
        if problem:
            self.statusMsg.setText("YouTube cookies can't be used")
            QMessageBox.warning(
                self,
                "YouTube Cookies",
                f"{problem[1]}.\n\nFix it, or turn cookies off with:\n"
                "  sunnify config --set cookies_file=",
            )
            return

        # ALWAYS prompt for download location on first download
        if not self._download_path_set:
            self.statusMsg.setText("Select download location...")
            if not self._prompt_download_location():
                self.statusMsg.setText("Download cancelled - no folder selected")
                return

        # Verify the selected path is still writable
        if not self._ensure_download_path():
            self.statusMsg.setText("Cannot write to download folder")
            QMessageBox.warning(
                self,
                "Invalid Download Location",
                f"Cannot write to:\n{self.download_path}\n\nPlease select a different folder.",
            )
            if not self._prompt_download_location():
                return

        bad = self._invalid_links(links)
        if bad:
            self.statusMsg.setText(f"Not a Spotify playlist, album or track link: {bad[0]}")
            return
        self._queue.extend(u for u in dict.fromkeys(links) if u != links[0])
        self._links_run, self._link_notes = 0, []
        self.PlaylistLink.clear()
        self._start_download(links[0])

    @staticmethod
    def _invalid_links(links: list[str]) -> list[str]:
        return [link for link in links if not engine.read_link(link)]

    def _on_link_entered(self):
        """Enter starts a download, or queues the link while one is running."""
        if not self._is_downloading:
            self.on_returnButton()
            return
        links = self.PlaylistLink.text().split()
        if not links:
            return
        if self._cancel_event.is_set():
            self.statusMsg.setText("Stopping - add links again once it finishes")
            return
        if self._look_up_short_links():
            return
        bad = self._invalid_links(links)
        if bad:
            self.statusMsg.setText(f"Not a Spotify playlist, album or track link: {bad[0]}")
            return
        new = [u for u in dict.fromkeys(links) if u != self._current_link and u not in self._queue]
        self._queue.extend(new)
        self.PlaylistLink.clear()
        self.statusMsg.setText(
            f"Queued {len(new)} link(s), {len(self._queue)} waiting"
            if new
            else "That link is already downloading or queued"
        )
        self._update_queue_hint()

    def _look_up_short_links(self) -> bool:
        """Whether the links entered wait, out of the field, until the short ones are looked up."""
        text = self.PlaylistLink.text()
        if not text and self._lookups:
            return True  # a second click or Enter
        if text == self._looked_up or not has_short_link(text):
            return False
        lookup = ShortLinkThread(text)
        lookup.finished.connect(lambda: self._short_links_looked_up(lookup))
        self._lookups.append(lookup)
        self._active_threads.append(lookup)
        self.PlaylistLink.clear()
        self.statusMsg.setText("Looking up the short link...")
        lookup.start()
        return True

    def _short_links_looked_up(self, lookup: ShortLinkThread):
        if lookup in self._lookups and not self._closing:
            self._lookups.remove(lookup)
            typed = self.PlaylistLink.text()
            self.PlaylistLink.setText(lookup.text)
            if lookup.problem:
                self.statusMsg.setText(lookup.problem)
            else:
                self._looked_up = self.PlaylistLink.text()
                self._on_link_entered()
            # what was not taken stays, and so does what was typed meanwhile
            left = self.PlaylistLink.text()
            self.PlaylistLink.setText(" ".join(filter(None, (left, typed))))
        self._cleanup_thread(lookup)

    def dragEnterEvent(self, event):
        mime = event.mimeData()
        if mime.hasUrls() or mime.hasText():
            event.acceptProposedAction()

    def dropEvent(self, event):
        """A link dragged in from a browser or the Spotify app: a paste plus Enter."""
        mime = event.mimeData()
        links = [url.toString() for url in mime.urls()] or mime.text().split()
        if not links:
            return
        event.acceptProposedAction()
        self.PlaylistLink.setText(" ".join(links))
        self._on_link_entered()

    def _update_queue_hint(self):
        if not self._is_downloading or self._cancel_event.is_set():
            hint = self._idle_placeholder
        elif self._queue:
            hint = f"{len(self._queue)} queued, Enter adds one"
        else:
            hint = "Enter queues another link"
        self.PlaylistLink.setPlaceholderText(hint)

    def _start_download(self, spotify_url: str):
        try:
            # Validate URL type
            url_type, _ = engine.detect_spotify_url_type(spotify_url)
            self.statusMsg.setText(f"Detected: {url_type}")
            self._read_config()
            self.AddMetaDataCheck.setChecked(bool(self._config.get("add_meta_tags", True)))

            # Reset cancel event and set downloading state
            self._cancel_event = threading.Event()
            self._current_link = spotify_url
            self._is_downloading = True
            self._links_run += 1
            self._status_settled = False
            self.DownloadBtn.setText("Stop")
            # a run that saves nothing never fills these, so the last one's would stay
            self.update_AlbumName("")
            self.MainSongName.setText("")
            self.CounterLabel.setText("Songs downloaded 0")
            self.SongDownloadprogress.setValue(0)

            self.scraper_thread = ScraperThread(
                spotify_url,
                self.download_path,
                cancel_event=self._cancel_event,
                **engine.scraper_kwargs_from(self._config),
            )
            self.scraper_thread.progress_update.connect(self.update_progress)
            self.scraper_thread.finished.connect(self.thread_finished)
            self.scraper_thread.song_Album.connect(self.update_AlbumName)
            self.scraper_thread.song_meta.connect(self.update_song_META)
            self.scraper_thread.add_song_meta.connect(self.add_song_META)
            self.scraper_thread.dlprogress_signal.connect(self.update_song_progress)
            self.scraper_thread.Resetprogress_signal.connect(self.Reset_song_progress)
            self.scraper_thread.PlaylistCompleted.connect(self._settle_status)
            self.scraper_thread.error_signal.connect(self.update_progress)
            self.scraper_thread.status_signal.connect(self.update_progress)

            # Connect the count_updated signal to the update_counter slot
            self.scraper_thread.count_updated.connect(self.update_counter)
            # after update_counter so the label reads "1" before the prompt opens
            self.scraper_thread.count_updated.connect(self._maybe_show_star_prompt)

            self.scraper_thread.start()
            self._update_queue_hint()

        except ValueError as e:
            self.statusMsg.setText(str(e))
            self._is_downloading = False
            self.DownloadBtn.setText("Download")

    def _stop_download(self):
        """Stop the current download gracefully using cooperative cancellation."""
        dropped = len(self._queue) + sum(len(asked.text.split()) for asked in self._lookups)
        self._queue.clear()
        self._lookups.clear()
        self._settle_status(
            f"Stopping download ({dropped} queued link(s) cleared)..."
            if dropped
            else "Stopping download..."
        )
        self.DownloadBtn.setEnabled(False)

        # Signal cancellation via event (thread checks this periodically)
        self._cancel_event.set()
        self._update_queue_hint()

        if hasattr(self, "scraper_thread") and self.scraper_thread.isRunning():
            self.scraper_thread.request_cancel()
            # Thread will finish current track and exit; UI resets via thread_finished signal

    def thread_finished(self):
        """Reset UI state when download thread finishes."""
        stopped = self._cancel_event.is_set()
        if self._current_link and not stopped:
            self._note_link()
        self._is_downloading = False
        self._status_settled = True
        self._current_link = ""
        if not self.MainSongName.text():  # the panel still shows an earlier run's song
            self.preview_panel.show_track(PreviewPanel.EMPTY_TITLE, PreviewPanel.EMPTY_HINT)
            self.preview_panel.set_progress(0)
        self.DownloadBtn.setText("Download")
        self.DownloadBtn.setEnabled(True)
        if hasattr(self, "scraper_thread"):
            self.scraper_thread.deleteLater()  # Clean up the thread properly
        if self._queue and not stopped:
            self._start_download(self._queue.popleft())
        elif not self._closing:
            if self._links_run > 1 and self._link_notes and not stopped:
                count = f"{len(self._link_notes)} of {self._links_run}"
                self.statusMsg.setText(
                    "\n".join([f"Done, but check {count} links:", *self._link_notes])
                )
            # dock bounce or taskbar flash; qt does nothing when the window is already active
            QApplication.alert(self)
        self._update_queue_hint()
        self._close_when_done()

    def _note_link(self):
        """Keep what a run left undone for the end of the queue: the next link takes the line."""
        if self._last_words in ("Download Complete!", "Track already exists!"):
            return
        kind, item_id = engine.detect_spotify_url_type(self._current_link)
        shown = self.MainSongName if kind == "track" else self.AlbumName
        name = shown.text().removeprefix("Playlist Name :").strip() or f"{kind} {item_id}"
        words = self._last_words.removeprefix("Done! ").removeprefix("Download Complete! ")
        self._link_notes.append(f"\u2022 {name}: {words}")

    def update_progress(self, message):
        self._last_words = message
        if not self._closing:
            self.statusMsg.setText(message)

    def _settle_status(self, message: str):
        self._status_settled = True
        self.update_progress(message)

    def _show_tags_status(self, message: str):
        # a run's last tags land after its closing words, which are the ones to keep
        if not self._status_settled:
            self.statusMsg.setText(message)

    @pyqtSlot(dict)
    def update_song_META(self, song_meta):
        """Update UI with current track info (called BEFORE download starts)."""
        # the panel is kept current even while shut, so opening it mid-track shows that track
        self.preview_panel.show_track(
            song_meta.get("title", ""),
            song_meta.get("artists", ""),
            song_meta.get("releaseDate", ""),
            song_meta.get("cover", ""),
        )
        if self.preview_panel.is_open():
            self._fetch_cover(self.preview_panel.wanted_cover())

        self.MainSongName.setText(song_meta.get("title", "") + " - " + song_meta.get("artists", ""))
        # NOTE: Meta tags are written in add_song_META (after file exists), not here

    @pyqtSlot(dict)
    def add_song_META(self, song_meta):
        if self.AddMetaDataCheck.isChecked():
            meta_thread = WritingMetaTagsThread(song_meta, song_meta["file"])
            meta_thread.tags_success.connect(self._show_tags_status)
            self._active_threads.append(meta_thread)
            meta_thread.finished.connect(lambda: self._cleanup_thread(meta_thread))
            meta_thread.start()

    def _fetch_cover(self, cover_url: str):
        """Art is only fetched while the panel is open: a shut panel costs no requests."""
        if not cover_url:
            return
        thumb_thread = DownloadThumbnail(cover_url)
        thumb_thread.thumbnail_ready.connect(self.preview_panel.show_cover)
        self._active_threads.append(thumb_thread)
        thumb_thread.finished.connect(lambda: self._cleanup_thread(thumb_thread))
        thumb_thread.start()

    def _cleanup_thread(self, thread):
        """Remove finished thread from active list."""
        if thread in self._active_threads:
            self._active_threads.remove(thread)
        self._close_when_done()

    def _writing_tags(self) -> bool:
        return any(isinstance(t, WritingMetaTagsThread) for t in self._active_threads)

    def threads_running(self) -> bool:
        return self._is_downloading or any(t.isRunning() for t in self._active_threads)

    def closeEvent(self, event):
        """Every way out closes the window: the X, Cmd+Q, Alt+F4, a logout from macOS.

        The first close lets the songs in progress land and get their tags, which no later
        run would add. A second one is taken at once.
        """
        if self._closing or not (self._is_downloading or self._writing_tags()):
            self._lookups.clear()  # no run may start behind a closed window
            event.accept()
            return
        event.ignore()
        log.info("window closed during a run: finishing the songs in progress first")
        if self._is_downloading:
            self._stop_download()
        self._settle_status(
            "Finishing the songs in progress, then closing. Close again to quit now."
        )
        self._closing = True
        self.linkRow.setEnabled(False)
        self.setAcceptDrops(False)
        QTimer.singleShot(CLOSE_WAIT_MS, QApplication.quit)

    def _close_when_done(self):
        if self._closing and not (self._is_downloading or self._writing_tags()):
            QApplication.quit()

    def finish_tags(self):
        """Give the songs already saved a moment to get their tags as the app quits.

        A Windows logout sends no close event first, so there this is all the time there is.
        """
        self._closing = True
        self._queue.clear()
        self._cancel_event.set()
        deadline = time.monotonic() + LAST_TAGS_WAIT_S
        QApplication.processEvents()  # a song that has just landed starts its tags here
        while self._writing_tags() and time.monotonic() < deadline:
            QApplication.processEvents()
            time.sleep(0.01)

    @pyqtSlot(str)
    def update_AlbumName(self, AlbumName):
        self.AlbumName.setText("Playlist Name : " + AlbumName)

    def _live_scraper(self):
        """The running scraper, or None once the thread is gone (qt raises
        RuntimeError on a deleted object, which outlives the python ref)."""
        try:
            return getattr(getattr(self, "scraper_thread", None), "scraper", None)
        except RuntimeError:
            return None

    def _failed_track_count(self) -> int:
        return len(getattr(self._live_scraper(), "_failed_tracks", []) or [])

    @pyqtSlot(int)
    def update_counter(self, count):
        scraper = self._live_scraper()
        total = getattr(scraper, "_total_tracks", 0) or 0
        failed = self._failed_track_count()
        # count is "tracks finished", not "tracks saved": a failure ticks it too.
        # the longer wording leaves no room in its row for "(N failed)"
        text = f"{'Saved' if failed else 'Songs downloaded'} {max(0, count - failed)}"
        if total:
            text += f" of {total}"
        if failed:
            text += f" ({failed} failed)"
        self.CounterLabel.setText(text)

    @pyqtSlot(int)
    def update_song_progress(self, progress):
        self.preview_panel.set_progress(progress)
        self.SongDownloadprogress.setValue(progress)

    @pyqtSlot(int)
    def Reset_song_progress(self, progress):
        self.preview_panel.set_progress(0)
        self.SongDownloadprogress.setValue(0)

    # DRAGGLESS INTERFACE
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.m_drag = True
            self.m_DragPosition = event.globalPosition().toPoint() - self.pos()
            event.accept()
            self.setCursor(QCursor(Qt.CursorShape.ClosedHandCursor))

    def mouseMoveEvent(self, QMouseEvent):
        try:
            if Qt.MouseButton.LeftButton and self.m_drag:
                self.move(QMouseEvent.globalPosition().toPoint() - self.m_DragPosition)
                QMouseEvent.accept()
        except AttributeError:
            pass

    def mouseReleaseEvent(self, QMouseEvent):
        self.m_drag = False
        self.setCursor(QCursor(Qt.CursorShape.ArrowCursor))

    def _remember_meta_tags(self, on: bool):
        self._save_config(add_meta_tags=on)

    def show_preview(self, checked: bool):
        self.preview_panel.set_open(checked)
        if checked:
            self._fetch_cover(self.preview_panel.wanted_cover())

    def exitprogram(self):
        # QApplication.quit() unwinds the event loop cleanly so app.exec()
        # returns and the atexit session-end runs; sys.exit() inside a slot
        # raised SystemExit into qt's excepthook and logged a false crash
        QApplication.quit()

    def Linkedin(self):
        webbrowser.open("https://www.linkedin.com/in/sunny-patel-30b460204/")


# Main
if __name__ == "__main__":
    if getattr(sys, "frozen", False):
        # the bootloader's library path is for this process; a browser it opens needs the system's
        for _key in ("LD_LIBRARY_PATH", "LIBPATH"):
            if f"{_key}_ORIG" in os.environ:
                os.environ[_key] = os.environ[f"{_key}_ORIG"]
            else:
                os.environ.pop(_key, None)

    # Headless CLI dispatch (before any Qt/logging setup): a known first arg,
    # or a flag with a command after it, routes to sunnify_cli; anything else -
    # including a bare double-click - is the GUI, byte-identical to before.
    _cli_commands = ("download", "info", "status", "config", "doctor", "help")
    _arg1 = sys.argv[1] if len(sys.argv) > 1 else ""
    _flag_first = _arg1.startswith("-") and any(a in _cli_commands for a in sys.argv[2:])
    if _arg1 in (*_cli_commands, "--version", "-V", "--help", "-h") or _flag_first:
        import sunnify_cli

        sys.exit(sunnify_cli.main(sys.argv[1:]))
    if _arg1.isascii() and _arg1.isalpha():
        # a bare word is a command attempt, not launcher argv (macOS -psn_*,
        # file paths all carry non-letters); don't swallow it into a GUI launch
        import difflib

        close = difflib.get_close_matches(_arg1.lower(), _cli_commands, n=1)
        hint = f" (did you mean '{close[0]}'?)" if close else ""
        print(
            f"sunnify: unknown command '{_arg1}'{hint}\nrun 'sunnify --help' for usage",
            file=sys.stderr,
        )
        sys.exit(2)
    if _arg1.startswith(("https://", "http://", "open.spotify.com/", "spotify:")):
        print("to download a link: sunnify download <link>", file=sys.stderr)
        sys.exit(2)

    if GUI_IMPORT_ERROR is not None:
        print(
            f"sunnify: the desktop window can't start here ({GUI_IMPORT_ERROR})\n"
            "the command line needs no display: run 'sunnify --help'",
            file=sys.stderr,
        )
        sys.exit(1)

    # Logging must never stop the app from launching (e.g. a locked-down or
    # read-only log dir). Failure here just means no log file this session.
    with contextlib.suppress(Exception):
        engine.setup_logging()

    # sigint/sigterm: log WHICH signal killed us, then re-raise under
    # SIG_DFL. A default-action signal skips atexit and every hook (why
    # signal deaths never left a log line); this keeps instant-kill
    # semantics with no event-loop dependence, plus one forensic line.
    def _fatal_signal(sig, _frame):
        with contextlib.suppress(Exception):
            log.info("terminated by signal %s (ctrl+c or external)", signal.Signals(sig).name)
            logging.shutdown()
        engine._drop_cookie_copies()
        signal.signal(sig, signal.SIG_DFL)
        os.kill(os.getpid(), sig)

    with contextlib.suppress(Exception):
        signal.signal(signal.SIGINT, _fatal_signal)
        signal.signal(signal.SIGTERM, _fatal_signal)
        # nohup has it ignored, and windows has no such signal
        if signal.getsignal(signal.SIGHUP) == signal.SIG_DFL:
            signal.signal(signal.SIGHUP, _fatal_signal)
    # the saved window size rides qt's scale factor, which must be set before QApplication
    with contextlib.suppress(Exception):
        apply_ui_scale(engine.load_config().get("ui_scale", "100"))
    # fixed-pixel ui overflows on fractional dpi without this (#64); PassThrough avoids
    # rounding 150%->100%. must precede QApplication. ref: doc.qt.io/qt-6/highdpi.html
    try:
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
    except Exception as exc:  # log so a scaling failure (rendering bugs) is diagnosable
        log.debug("high-dpi setup skipped: %s", exc)
    app = QApplication(sys.argv)
    if sys.platform != "darwin":  # a mac shows the icon of the app bundle
        here = os.path.dirname(os.path.abspath(__file__))
        app.setWindowIcon(QIcon(os.path.join(here, "app.png")))
    # wake python every 200ms during exec() so a pending signal's handler runs
    # promptly (qt's c++ loop otherwise defers python signals until a qt slot)
    _signal_waker = QTimer()
    _signal_waker.start(200)
    _signal_waker.timeout.connect(lambda: None)
    Screen = MainWindow()
    Screen.setFixedHeight(WINDOW_H)
    Screen.setFixedWidth(WINDOW_W)
    Screen.setWindowFlags(Qt.WindowType.FramelessWindowHint)
    Screen.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    Screen.show()
    app.aboutToQuit.connect(Screen.finish_tags)
    exit_code = app.exec()
    if Screen.threads_running():
        _exit_now(exit_code)
    sys.exit(exit_code)
