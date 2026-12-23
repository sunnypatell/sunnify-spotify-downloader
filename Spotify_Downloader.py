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

__version__ = "2.11.1"

import atexit
import collections
import concurrent.futures
import contextlib
import faulthandler
import glob
import io
import logging
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
from logging.handlers import RotatingFileHandler

import requests
from mutagen.easyid3 import EasyID3
from mutagen.id3 import APIC, ID3, USLT
from PyQt6.QtCore import (
    Qt,
    QThread,
    QTimer,
    pyqtSignal,
    pyqtSlot,
)
from yt_dlp import YoutubeDL

from lyrics import fetch_lyrics
from spotifydown_api import (
    ContentUnavailableError,
    ExtractionError,
    NetworkError,
    PlaylistClient,
    PlaylistInfo,
    RateLimitError,
    ShortListingError,
    SpotifyDownAPIError,
    cap_filename,
    detect_spotify_url_type,
    pick_image,
    sanitize_filename,
)

# The window needs qt's gui libraries, and those need a display stack (libGL, libEGL,
# xkbcommon) that a server or a container doesn't have. The engine and the cli use
# none of it, so a failed import here only matters when a window is asked for.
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

# Module logger. Stays a no-op (no handlers) until _setup_logging() runs at
# startup, so importing this module in tests stays silent and writes nothing.
log = logging.getLogger("sunnify")


def _log_excepthook(exc_type, exc, tb):
    """Route uncaught main-thread exceptions to the log before the default handler."""
    # ctrl+c and an intentional sys.exit() are clean exits, not crashes
    if not issubclass(exc_type, (KeyboardInterrupt, SystemExit)):
        with contextlib.suppress(Exception):
            log.critical("uncaught exception", exc_info=(exc_type, exc, tb))
    if sys.stderr is not None:  # windowed builds have no stderr to write to
        sys.__excepthook__(exc_type, exc, tb)


def _thread_excepthook(args):
    """Same, for python threads; qt threads log inside their own run()."""
    if issubclass(args.exc_type, SystemExit):
        return
    with contextlib.suppress(Exception):
        log.critical(
            "uncaught exception in thread %s",
            args.thread.name if args.thread else "?",
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )


def _install_crash_handlers() -> None:
    """Make every abnormal exit land in the log; logging is our only diagnostic."""
    sys.excepthook = _log_excepthook
    threading.excepthook = _thread_excepthook
    # faulthandler catches native crashes (qt/ffmpeg segfaults) excepthook can't;
    # crash.log sits next to sunnify.log and stays open for the process lifetime.
    with contextlib.suppress(Exception):
        crash_path = os.path.join(os.path.dirname(log_file_path()), "crash.log")
        faulthandler.enable(open(crash_path, "a"))  # noqa: SIM115
    atexit.register(lambda: log.info("==== sunnify session end ===="))


def _drop_cookie_copies() -> None:
    """Remove this process's private copies of the user's cookies file."""
    folder = tempfile.tempdir
    if folder is None:  # set by the first temp file, so there is no copy yet
        return
    for path in glob.glob(os.path.join(glob.escape(folder), f"{_cookies_copy_prefix()}*")):
        with contextlib.suppress(OSError):
            os.remove(path)


def _exit_now(code: int) -> None:
    """End the process while a thread is still waiting on the network.

    Nothing can stop such a thread, and Python can abort when one runs on into its shutdown."""
    _drop_cookie_copies()
    log.info("==== sunnify session end ====")
    os._exit(code)


class _YtdlpLog:
    """Bridge yt-dlp's own output into our log and remember the last error.

    With ignoreerrors=True a failed download won't raise, so capturing error()
    here is the only way to record *why* no audio file landed (bot-block vs
    unavailable vs format vs nsig). Routine yt-dlp chatter goes to our DEBUG so
    the default INFO log stays lean.
    """

    def __init__(self):
        self.last_error = None

    def debug(self, msg):
        log.debug("yt-dlp: %s", msg)

    info = debug

    def warning(self, msg):
        log.debug("yt-dlp warning: %s", msg)

    def error(self, msg):
        self.last_error = msg
        log.debug("yt-dlp error: %s", msg)


def get_ffmpeg_path():
    """Get path to FFmpeg - checks bundled first, then system paths."""
    # Check bundled FFmpeg first (for PyInstaller builds)
    if getattr(sys, "frozen", False):
        base_path = sys._MEIPASS
        if sys.platform == "win32":
            ffmpeg = os.path.join(base_path, "ffmpeg", "ffmpeg.exe")
        else:
            ffmpeg = os.path.join(base_path, "ffmpeg", "ffmpeg")
        if os.path.exists(ffmpeg):
            return os.path.join(base_path, "ffmpeg")

    # Check common system paths (for homebrew/system installs)
    ffmpeg_name = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    common_paths = [
        "/opt/homebrew/bin",  # macOS ARM homebrew
        "/usr/local/bin",  # macOS Intel homebrew / Linux
        "/usr/bin",  # Linux system
    ]
    if sys.platform == "win32":
        # package managers put these on PATH, so shutil.which below usually
        # wins first; these cover the install-then-same-shell case, and are
        # read from each tool's own env var so a relocated install still hits
        choco = os.environ.get("CHOCOLATEYINSTALL") or r"C:\ProgramData\chocolatey"
        scoop = os.environ.get("SCOOP") or os.path.join(os.path.expanduser("~"), "scoop")
        common_paths += [
            os.path.join(choco, "bin"),
            os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links"),
            os.path.join(os.environ.get("PROGRAMFILES", r"C:\Program Files"), "WinGet", "Links"),
            os.path.join(scoop, "shims"),
            r"C:\ffmpeg\bin",  # the unzip convention, the one that never lands on PATH
        ]

    for path in common_paths:
        ffmpeg = os.path.join(path, ffmpeg_name)
        if os.path.exists(ffmpeg):
            return path

    # Check if ffmpeg is in PATH
    import shutil

    ffmpeg_in_path = shutil.which("ffmpeg")
    if ffmpeg_in_path:
        return os.path.dirname(ffmpeg_in_path)

    # On Windows, check user/machine environment in case PATH was modified recently
    if sys.platform == "win32":
        try:
            import winreg

            for hkey in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                sub = (
                    r"Environment"
                    if hkey == winreg.HKEY_CURRENT_USER
                    else r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"
                )
                try:
                    with winreg.OpenKey(hkey, sub) as key:
                        val, _ = winreg.QueryValueEx(key, "PATH")
                        for p in val.split(os.pathsep):
                            expanded = os.path.expandvars(p.strip())
                            if expanded and os.path.exists(os.path.join(expanded, "ffmpeg.exe")):
                                return expanded
                except OSError:
                    pass
        except Exception:
            pass
        return _winget_ffmpeg_dir()

    return None


def _winget_ffmpeg_dir() -> str | None:
    """The folder of an ffmpeg.exe winget installed but left unreachable.

    winget unpacks a portable package under its Packages root and then links
    its commands or puts the folder on PATH. An upgrade can drop that PATH
    entry without adding the link (microsoft/winget-cli#6461), which leaves
    an installed ffmpeg that nothing above can see.

    ref: https://learn.microsoft.com/en-us/windows/package-manager/winget/settings#portablepackageuserroot-setting
    """
    roots = [
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages"),
        os.path.join(os.environ.get("PROGRAMFILES", r"C:\Program Files"), "WinGet", "Packages"),
    ]
    for root in roots:
        try:
            packages = sorted(d for d in os.listdir(root) if "ffmpeg" in d.lower())
        except OSError:
            continue
        for package in packages:
            for folder, _dirs, files in os.walk(os.path.join(root, package)):
                if any(name.lower() == "ffmpeg.exe" for name in files):
                    return folder
    return None


# yt-dlp's own preference order; deno's runtime only gets fixes until about october 2027
_JS_RUNTIMES = ("deno", "node")


def _js_runtime_candidates(name: str) -> list[str]:
    """PATH first, then the usual install spots, since a Finder-launched app gets a bare PATH."""
    exe = f"{name}.exe" if sys.platform == "win32" else name
    home = os.path.expanduser("~")
    candidates = [shutil.which(name)]
    if name == "deno":
        candidates.append(os.path.join(home, ".deno", "bin", exe))
    if sys.platform == "win32":
        scoop = os.environ.get("SCOOP") or os.path.join(home, "scoop")
        choco = os.environ.get("CHOCOLATEYINSTALL") or r"C:\ProgramData\chocolatey"
        candidates += [
            os.path.expandvars(rf"%LOCALAPPDATA%\Microsoft\WinGet\Links\{exe}"),
            os.path.join(scoop, "shims", exe),
            os.path.join(choco, "bin", exe),
            os.path.join(os.environ.get("PROGRAMFILES", r"C:\Program Files"), "nodejs", exe),
        ]
    else:
        candidates += [f"/opt/homebrew/bin/{name}", f"/usr/local/bin/{name}"]
    return [c for c in dict.fromkeys(candidates) if c and os.path.isfile(c)]


def find_js_runtime() -> tuple[str, str] | None:
    """(name, path) of a javascript runtime yt-dlp supports, which a logged-in youtube
    session needs for its challenge solver. yt-dlp judges the version, so this never
    accepts a runtime yt-dlp would then refuse."""
    from yt_dlp.globals import supported_js_runtimes

    for name in _JS_RUNTIMES:
        runtime = supported_js_runtimes.value.get(name)
        for path in _js_runtime_candidates(name) if runtime else ():
            info = runtime(path=path).info
            if info and info.supported:
                return name, path
    return None


def _read_cookie_jar(path: str):
    """Load a cookies.txt without yt-dlp echoing malformed lines (cookie values) to stderr."""
    from yt_dlp.cookies import YoutubeDLCookieJar

    jar = YoutubeDLCookieJar(path)
    with contextlib.redirect_stderr(io.StringIO()):
        jar.load()
    return jar


def _cookies_text(path: str) -> str:
    """The file's valid cookies, re-serialized for yt-dlp's private copies."""
    jar = _read_cookie_jar(path)
    fd, tmp = tempfile.mkstemp(prefix="sunnify-cookies-", suffix=".txt")
    os.close(fd)
    try:
        jar.save(tmp)
        with open(tmp, encoding="utf-8") as f:
            return f.read()
    finally:
        with contextlib.suppress(OSError):
            os.remove(tmp)


def _cookies_copy_prefix() -> str:
    """Names this process's private cookie copies, so quitting can remove what is left of them."""
    return f"sunnify-cookies-{os.getpid()}-"


def cookies_problem(path: str) -> tuple[str, str] | None:
    """(error code, message) when a youtube cookies file can't be used, else None."""
    if not os.path.isfile(path):
        return "cookies_unusable", f"cookies file not found: {path}"
    try:
        jar = _read_cookie_jar(path)
    except Exception:
        return "cookies_unusable", f"not a netscape cookies.txt file: {path}"
    if not any(
        c.domain.lstrip(".") == "youtube.com" or c.domain.endswith(".youtube.com") for c in jar
    ):
        return "cookies_unusable", f"no youtube.com cookies in {path}"
    if find_js_runtime() is None:
        return (
            "deno_missing",
            "no supported javascript runtime (deno, or node 22+); youtube needs one with cookies",
        )
    return None


# Supported output formats. "lossy" means quality/bitrate applies; "lossless"
# means the ffmpeg postprocessor ignores preferredquality.
SUPPORTED_FORMATS = {
    "mp3": {"ext": "mp3", "lossy": True},
    "m4a": {"ext": "m4a", "lossy": True},
    "opus": {"ext": "opus", "lossy": True},
    "flac": {"ext": "flac", "lossy": False},
    "wav": {"ext": "wav", "lossy": False},
}
SUPPORTED_QUALITIES = ("128", "192", "256", "320")
# "auto" keeps whatever rate the source stream has (48 or 44.1 kHz).
SUPPORTED_SAMPLE_RATES = ("auto", "44100", "48000")
# whole-window scale in percent, on top of the system's own display scaling
SUPPORTED_UI_SCALES = ("75", "90", "100", "125", "150", "175", "200")
# widest cover in pixels: Spotify lists 640, 300 and 64. Some older players
# (Walkmans, car stereos) show nothing for the 640 one (#142).
SUPPORTED_COVER_SIZES = ("640", "300")
# the frameless card is a fixed composition; this is its size in logical pixels
WINDOW_W, WINDOW_H = 750, 500
# the longest a closed window waits for the songs in progress
CLOSE_WAIT_MS = 60_000
# the longest quitting waits for tags being written; Windows gives a logout five seconds
LAST_TAGS_WAIT_S = 2


class _Setting:
    """One user setting: config key, validation, scraper wiring, CLI surface."""

    __slots__ = ("key", "default", "kind", "choices", "scraper_kwarg", "cli_flag", "help")

    def __init__(self, key, default, kind, choices=(), scraper_kwarg=None, cli_flag=None, help=""):
        self.key = key
        self.default = default
        self.kind = kind  # "choice" | "bool" | "path"
        self.choices = choices
        self.scraper_kwarg = scraper_kwarg
        self.cli_flag = cli_flag
        self.help = help

    def coerce(self, value):
        """Validated value or the default - never raises on user data."""
        if self.kind == "bool":
            return value if isinstance(value, bool) else self.default
        if self.kind == "choice":
            return value if value in self.choices else self.default
        if isinstance(value, str):
            return os.path.expanduser(value)  # `config --set` and hand edits can bring in a ~
        return None if value is None else self.default


# Single source of truth for user settings. Config load/validation, scraper
# construction, and every CLI flag derive from this - a new setting added
# here reaches the CLI with zero CLI changes (the dialog row stays bespoke).
SETTINGS = (
    _Setting("download_path", None, "path", help="where downloads land"),
    _Setting(
        "format",
        "mp3",
        "choice",
        tuple(SUPPORTED_FORMATS),
        scraper_kwarg="audio_format",
        cli_flag="--format",
        help="audio format",
    ),
    _Setting(
        "quality",
        "192",
        "choice",
        SUPPORTED_QUALITIES,
        scraper_kwarg="audio_quality",
        cli_flag="--quality",
        help="bitrate in kbps, lossy formats only",
    ),
    _Setting(
        "sample_rate",
        "auto",
        "choice",
        SUPPORTED_SAMPLE_RATES,
        scraper_kwarg="sample_rate",
        cli_flag="--sample-rate",
        help="output sample rate, applies to mp3/flac/wav",
    ),
    _Setting(
        "include_track_number",
        False,
        "bool",
        scraper_kwarg="include_track_number",
        cli_flag="--track-numbers",
        help="prefix filenames with playlist position",
    ),
    _Setting(
        "artist_first",
        False,
        "bool",
        scraper_kwarg="artist_first",
        cli_flag="--artist-first",
        help='name files "Artist - Song" instead of "Song - Artist"',
    ),
    _Setting(
        "title_only",
        False,
        "bool",
        scraper_kwarg="title_only",
        cli_flag="--title-only",
        help="name files by song title alone; the artist stays in the tags",
    ),
    _Setting(
        "cover_size",
        "640",
        "choice",
        SUPPORTED_COVER_SIZES,
        scraper_kwarg="cover_size",
        cli_flag="--cover-size",
        help="widest cover art to embed, in pixels; 300 suits older players",
    ),
    _Setting(
        "loose_match",
        False,
        "bool",
        scraper_kwarg="loose_match",
        cli_flag="--loose-match",
        help="fall back to the closest result when strict matching finds nothing",
    ),
    _Setting(
        "lyrics",
        False,
        "bool",
        scraper_kwarg="fetch_lyrics",
        cli_flag="--lyrics",
        help="embed song lyrics from lrclib.net (sends artist and title to that service)",
    ),
    _Setting(
        "cookies_file",
        None,
        "path",
        scraper_kwarg="cookies_file",
        cli_flag="--cookies",
        help="youtube cookies.txt for networks youtube gates (needs deno or node 22+)",
    ),
    _Setting(
        "ui_scale",
        "100",
        "choice",
        SUPPORTED_UI_SCALES,
        help="window and text size in percent, on top of the system's display scaling",
    ),
    _Setting(
        "add_meta_tags",
        True,
        "bool",
        scraper_kwarg="write_tags",
        help="the desktop window's Add Meta Tags box (the cli always writes tags)",
    ),
)


def scraper_kwargs_from(settings: dict) -> dict:
    """Registry-derived MusicScraper kwargs from a config/settings dict."""
    return {s.scraper_kwarg: settings.get(s.key, s.default) for s in SETTINGS if s.scraper_kwarg}


# Resume manifest: JSON-lines file per playlist folder recording landed tracks,
# so a rate-limited playlist finishes across sessions instead of restarting (#40).
MANIFEST_FILENAME = ".sunnify-manifest.jsonl"

# One writer per playlist folder, across every desktop window and terminal.
LOCK_FILENAME = ".sunnify.lock"

# a download is made in a folder of its own inside the music folder, so a song that
# was cut off never carries a song's name
WORK_FOLDER_PREFIX = ".sunnify-work-"

# The tracks a playlist run could not save, next to the ones it did (#141).
FAILED_LIST_FILENAME = "Failed downloads.txt"

# The songs in a playlist folder that came from a closest result, to be checked by ear (#145).
CLOSEST_LIST_FILENAME = "Closest results.txt"


def _one_line(value) -> str:
    """Text from an upload or a manifest, safe as one line of a list."""
    return " ".join(str(value or "").split())


def _length_gap(off_s) -> str:
    """How an upload's length compares with Spotify's, for the closest results list."""
    if not isinstance(off_s, int) or isinstance(off_s, bool):
        return ""
    if off_s == 0:
        return " (same length)"
    return f" ({abs(off_s)} s {'longer' if off_s > 0 else 'shorter'} than Spotify's)"


class FolderLockedError(RuntimeError):
    """Another live sunnify process is writing to this folder."""


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED
        if handle:
            ctypes.windll.kernel32.CloseHandle(handle)
            return True
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _lock_file_pid(path: str) -> int | None:
    with contextlib.suppress(OSError, ValueError), open(path, encoding="utf-8") as fh:
        return int(fh.read().strip())
    return None


def read_lock_pid(folder: str) -> int | None:
    """Pid of the live process holding folder's lock, or None."""
    pid = _lock_file_pid(os.path.join(folder, LOCK_FILENAME))
    return pid if pid is not None and _pid_alive(pid) else None


# a lock with no pid yet is a process mid-claim, not a stale lock, until it's this old
_LOCK_CLAIM_GRACE_S = 5


@contextlib.contextmanager
def folder_lock(folder: str):
    """Hold folder for this process; a lock left by a dead process is claimed."""
    path = os.path.join(folder, LOCK_FILENAME)
    for _ in range(2):
        try:
            # O_EXCL makes the claim atomic, so two processes starting together can't both win
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            holder = _lock_file_pid(path)
            if holder is not None and holder != os.getpid() and _pid_alive(holder):
                raise FolderLockedError(
                    f"another Sunnify download (pid {holder}) is already writing to {folder}; "
                    f"if none is running, delete {LOCK_FILENAME} there"
                ) from None
            if holder is None:
                with contextlib.suppress(OSError):
                    if time.time() - os.path.getmtime(path) < _LOCK_CLAIM_GRACE_S:
                        raise FolderLockedError(
                            f"another Sunnify download is already writing to {folder}"
                        ) from None
            with contextlib.suppress(OSError):
                os.remove(path)
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(str(os.getpid()))
        break
    else:
        raise FolderLockedError(f"another Sunnify download is already writing to {folder}")
    try:
        yield
    finally:
        if read_lock_pid(folder) == os.getpid():
            with contextlib.suppress(OSError):
                os.remove(path)


@contextlib.contextmanager
def keep_awake():
    """Hold off sleep from inactivity, which Windows 11 starts after 5 minutes."""
    helper = None
    if sys.platform == "win32":
        import ctypes

        execution_state = ctypes.windll.kernel32.SetThreadExecutionState
        execution_state(0x80000001)  # ES_CONTINUOUS | ES_SYSTEM_REQUIRED, for this thread
    elif sys.platform == "darwin":
        with contextlib.suppress(OSError):
            helper = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())])
    try:
        yield
    finally:
        if sys.platform == "win32":
            execution_state(0x80000000)
        if helper:
            helper.terminate()
            helper.wait()


@contextlib.contextmanager
def _work_folder(parent: str):
    """A folder for one download, next to where the song goes, gone afterwards."""
    path = os.path.join(parent or ".", f"{WORK_FOLDER_PREFIX}{uuid.uuid4().hex[:8]}")
    os.makedirs(path)  # mkdtemp's is private to the user on windows, and a song moved out stays so
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def _clear_work_folders(parent: str, older_than_s: float = 0) -> None:
    """Remove what killed runs left behind."""
    with contextlib.suppress(OSError):
        for entry in os.scandir(parent):
            if (
                entry.name.startswith(WORK_FOLDER_PREFIX)
                and time.time() - entry.stat().st_mtime >= older_than_s
            ):
                shutil.rmtree(entry.path, ignore_errors=True)


def _move_into_place(made: str, final: str) -> None:
    """os.replace, waiting out a virus scanner that holds a new file on Windows."""
    for wait in (0.1, 0.3, 1, 3):
        try:
            os.replace(made, final)
            return
        except PermissionError:
            time.sleep(wait)
    os.replace(made, final)


def cut_off(path: str) -> bool:
    """Up to 2.10.1 a song's source lay beside it until the song was whole."""
    try:
        with open(f"{os.path.splitext(path)[0]}.webm", "rb") as source:
            return not re.search(rb"V_(VP|AV)", source.read(4096))  # a video is the user's own
    except OSError:
        return False


def _remove_source(path: str) -> None:
    """Remove what 2.10.1 left of a song's source, now that the song is whole."""
    base = os.path.splitext(path)[0]
    leftovers = glob.glob(f"{glob.escape(base)}.webm.*")
    if cut_off(path):
        leftovers.append(f"{base}.webm")
    for leftover in leftovers:
        with contextlib.suppress(OSError):
            os.remove(leftover)


def _song_path(folder: str, filename: str) -> str:
    path = os.path.join(folder, cap_filename(filename))
    if sys.platform != "win32" or os.path.exists(path):
        return path
    # windows refuses a path of 260 characters; the id that tells two songs apart stays
    stem, tail = re.fullmatch(r"(.*?)((?: \[\w{22}\])?\.\w+)", os.path.basename(path)).groups()
    over = len(os.path.abspath(path).encode("utf-16-le")) // 2 - 259
    if over > 0:
        path = os.path.join(folder, stem[: max(len(stem) - over, 1)].rstrip(" .") + tail)
    return path


def _config_dir() -> str:
    """Return the per-user config directory, creating it if needed."""
    import json as _json  # noqa: F401 (used by load/save)

    if sys.platform == "win32":
        base = os.environ.get("APPDATA", os.path.expanduser("~"))
    elif sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME", os.path.join(os.path.expanduser("~"), ".config"))
    path = os.path.join(base, "Sunnify")
    os.makedirs(path, exist_ok=True)
    return path


def _log_dir() -> str:
    """Return the per-user log directory path (does not create it).

    Pure path computation, no filesystem side effects, so callers that only
    need the string (e.g. a settings tooltip) don't create stray folders;
    setup_logging() and _open_logs() create the dir when they actually use it.

    Uses each platform's conventional spot for app logs (not config), so the
    files are where a user (or a support request) would expect them:
      windows -> %LOCALAPPDATA%\\Sunnify\\logs
      macOS   -> ~/Library/Logs/Sunnify
      linux   -> $XDG_STATE_HOME/sunnify/logs (defaults to ~/.local/state)
    """
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA", os.path.expanduser("~"))
        path = os.path.join(base, "Sunnify", "logs")
    elif sys.platform == "darwin":
        path = os.path.join(os.path.expanduser("~"), "Library", "Logs", "Sunnify")
    else:
        base = os.environ.get(
            "XDG_STATE_HOME", os.path.join(os.path.expanduser("~"), ".local", "state")
        )
        path = os.path.join(base, "sunnify", "logs")
    return path


def log_file_path() -> str:
    """Absolute path of the current log file (used by the 'open logs' action)."""
    return os.path.join(_log_dir(), "sunnify.log")


class _LogFormatter(logging.Formatter):
    """Writes the home folder as ~: its path holds the account name, and logs get shared."""

    def __init__(self, fmt: str, datefmt: str) -> None:
        super().__init__(fmt, datefmt)
        parts = re.split(r"[\\/]+", os.path.expanduser("~").rstrip("\\/"))
        # any run of separators: a repr doubles backslashes, and qt writes C:/ on windows
        home = r"[\\/]+".join(map(re.escape, parts)) + r"(?!\w|\.\w)"
        # windows can give the temp folder by its short name, as in C:\Users\JONATH~1.DOE
        home += r"|[a-z]:[\\/]+users[\\/]+[^\\/\s]+~\d+(?:\.\w+)?"
        # a lone part is a root folder or no home at all
        self._home = re.compile(home, re.IGNORECASE) if len(parts) > 1 else None

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        return self._home.sub("~", line) if self._home else line


def setup_logging() -> str:
    """Configure file logging once; return the log file path.

    Rotating handler caps disk use at ~6MB total (1MB x 5 backups) so logs are
    diagnostic, never bloat. Idempotent: safe to call more than once. The line
    format is deliberately dense (timestamp, level, function:line) so a single
    log pasted into an issue is enough to pinpoint where a download went wrong.
    A session header records the environment every launch.
    """
    if any(getattr(h, "_sunnify", False) for h in log.handlers):
        return log_file_path()

    path = log_file_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    handler = RotatingFileHandler(
        path, maxBytes=1_000_000, backupCount=5, encoding="utf-8", delay=True
    )
    handler._sunnify = True  # tag so we don't double-attach on re-call
    handler.setFormatter(
        _LogFormatter(
            "%(asctime)s %(levelname)-7s [%(funcName)s:%(lineno)d] %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    # default INFO stays lean (scales with failures, not track count); set
    # SUNNIFY_DEBUG=1 to get the full per-track + yt-dlp trail for hard cases.
    level = logging.DEBUG if os.environ.get("SUNNIFY_DEBUG") else logging.INFO
    log.setLevel(level)
    log.addHandler(handler)
    log.propagate = False

    try:
        ytdlp_ver = __import__("yt_dlp").version.__version__
    except Exception:
        ytdlp_ver = "?"
    log.info("==== sunnify session start ====")
    log.info(
        "version=%s platform=%s python=%s yt-dlp=%s",
        __version__,
        f"{sys.platform}-{platform.machine()}",
        platform.python_version(),
        ytdlp_ver,
    )
    log.info("ffmpeg=%s", get_ffmpeg_path() or "(not found)")
    log.info("logs=%s level=%s", path, logging.getLevelName(level))
    _install_crash_handlers()
    return path


def _config_path() -> str:
    return os.path.join(_config_dir(), "config.json")


def load_config() -> dict:
    """Load persisted user config. Missing or corrupt file returns defaults.

    Every user setting is validated through the SETTINGS registry;
    star_prompt_shown is internal state, not a setting."""
    import json

    defaults = {s.key: s.default for s in SETTINGS}
    defaults["version"] = 1
    defaults["star_prompt_shown"] = False
    try:
        # as bytes: json works out utf-8 with a bom and utf-16, which windows editors write
        with open(_config_path(), "rb") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return defaults
        for s in SETTINGS:
            if s.key in data:
                defaults[s.key] = s.coerce(data[s.key])
        if isinstance(data.get("star_prompt_shown"), bool):
            defaults["star_prompt_shown"] = data["star_prompt_shown"]
        return defaults
    except OSError:
        return defaults
    except ValueError as exc:  # not json, or in an encoding json does not allow
        log.warning("config.json is unreadable, using the defaults: %s", exc)
        return defaults


def save_config(config: dict) -> bool:
    """Persist user config to disk; False when it could not be written."""
    import json

    tmp = None
    try:
        path = _config_path()
        # written beside the target and swapped in, so a crash or a full disk
        # mid-write leaves the previous file rather than half of a new one
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix="config-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=2)
        os.replace(tmp, path)
        return True
    except (OSError, TypeError, ValueError) as exc:
        log.warning("could not save config: %s", exc)
        if tmp:
            with contextlib.suppress(OSError):
                os.remove(tmp)
        return False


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
    if scale not in SUPPORTED_UI_SCALES or scale == "100":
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


GITHUB_REPO = "sunnypatell/sunnify-spotify-downloader"
_LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
_RELEASES_PAGE = f"https://github.com/{GITHUB_REPO}/releases/latest"


def _parse_version(s: str) -> tuple:
    """'v2.0.13' / '2.0.13' / '2.0.13-beta' -> (2, 0, 13). Stops at the first non-int part."""
    parts = []
    for chunk in (s or "").strip().lstrip("vV").split("."):
        num = ""
        for ch in chunk:
            if ch.isdigit():
                num += ch
            else:
                break
        if not num:
            break
        parts.append(int(num))
    return tuple(parts)


def _is_newer_version(latest: str, current: str) -> bool:
    """True if latest is a strictly newer release than current (numeric, not lexical)."""
    lv, cv = _parse_version(latest), _parse_version(current)
    return bool(lv) and lv > cv


def _check_for_update(current: str, timeout: int = 5):
    """Return (latest_version, release_url) if a newer release exists, else None.

    Fail-silent (returns None) on any network/parse error so launch is never
    blocked or crashed by the check.
    """
    try:
        r = requests.get(
            _LATEST_RELEASE_API,
            timeout=timeout,
            headers={"Accept": "application/vnd.github+json"},
        )
        if r.status_code != 200:
            log.debug("update check: github api returned %s", r.status_code)
            return None
        data = r.json()
        tag = data.get("tag_name") or ""
        url = data.get("html_url")
        # the toast hands this to the browser: only ever a page of this repository
        if not (isinstance(url, str) and url.startswith(f"https://github.com/{GITHUB_REPO}/")):
            url = _RELEASES_PAGE
        if _is_newer_version(tag, current):
            return (tag.lstrip("vV"), url)
        log.debug("update check: on latest (%s, newest %s)", current, tag or "?")
        return None
    except Exception as exc:  # network/parse must never disrupt launch
        log.debug("update check skipped: %s", exc)
        return None


class UpdateCheckThread(QThread):
    """Runs _check_for_update off the UI thread and signals if a release is newer."""

    update_available = pyqtSignal(str, str)  # (latest_version, release_url)

    def __init__(self, current_version: str):
        super().__init__()
        self._current = current_version

    def run(self):
        result = _check_for_update(self._current)
        if result:
            self.update_available.emit(result[0], result[1])


# asked together on the one retry: youtube refuses clients one by one. ios_producer is the
# only one here that needs neither a js runtime nor a po token, which most runs don't have
_RETRY_CLIENTS = ("android", "ios", "ios_producer", "tv", "web_safari")


def _retry_player_clients() -> tuple[str, ...]:
    """_RETRY_CLIENTS filtered to the clients yt-dlp still ships.

    YouTube retires client names and yt-dlp follows; naming a dead one is a
    hard extractor error, so unknown names are dropped with a warning that
    says which. Everything dropping out means the retry falls back to
    yt-dlp's maintained defaults, which is degraded but never broken.
    """
    try:
        from yt_dlp.extractor.youtube._base import INNERTUBE_CLIENTS
    except Exception:
        # table moved: our names are still the best guess we have
        log.debug("yt-dlp client table not introspectable; using retry clients unvalidated")
        return _RETRY_CLIENTS
    live = tuple(name for name in _RETRY_CLIENTS if name in INNERTUBE_CLIENTS)
    retired = [name for name in _RETRY_CLIENTS if name not in INNERTUBE_CLIENTS]
    if retired:
        log.warning("retry clients no longer shipped by yt-dlp, dropped: %s", retired)
    if not live:
        log.warning("no retry clients survive; retry now uses yt-dlp's defaults")
    return live


# arabic-script letter forms that spell the same word but survive NFKD (hamza seats
# don't: NFKD already splits those). ref: lucene's ArabicNormalizer and PersianNormalizer
_ARABIC_SCRIPT_FOLDS = str.maketrans(
    {
        "\u0671": "\u0627",  # alef wasla -> alef
        "\u0649": "\u064a",  # alef maksura -> yeh
        "\u06cc": "\u064a",  # farsi yeh -> yeh
        "\u06d2": "\u064a",  # yeh barree -> yeh
        "\u0629": "\u0647",  # teh marbuta -> heh
        "\u06c0": "\u0647",  # heh with yeh above -> heh
        "\u06c1": "\u0647",  # heh goal -> heh
        "\u06a9": "\u0643",  # keheh -> kaf
        "\u0640": None,  # tatweel
    }
)


# words that make an upload a different recording of the song it is titled after. one
# only counts against a candidate when the spotify title and artists don't use it themselves
_OTHER_CUT_WORDS = (
    "instrumental|inst|karaoke|off vocal|acapella|a cappella|cover|remix|mashup|"
    "live|ao vivo|en vivo|en directo|concert|acoustic|acustic[oa]|unplugged|piano|"
    "sped up|speed up|slowed|nightcore|reverb|8d|\\d+d audio|bass ?boosted|reaction|tutorial|"
    "(?:chinese|english|japanese|korean|spanish) ver(?:sion)?"
)
_OTHER_CUT_RE = re.compile(rf"(?<!\w)(?:{_OTHER_CUT_WORDS})(?!\w)")
# spellings of one marker, so "Ao Vivo" on spotify and "(Live)" on youtube agree
_OTHER_CUT_ALIASES = {
    "inst": "instrumental",
    "a cappella": "acapella",
    "ao vivo": "live",
    "en vivo": "live",
    "en directo": "live",
    "acustico": "acoustic",
    "acustica": "acoustic",
    "speed up": "sped up",
}


class MusicScraper(QThread):
    PlaylistCompleted = pyqtSignal(str)
    PlaylistID = pyqtSignal(str)
    song_Album = pyqtSignal(str)
    song_meta = pyqtSignal(dict)
    add_song_meta = pyqtSignal(dict)
    count_updated = pyqtSignal(int)
    dlprogress_signal = pyqtSignal(int)
    Resetprogress_signal = pyqtSignal(int)
    resume_skipped = pyqtSignal(int)  # manifest-resumed tracks never reach song_meta
    error_signal = pyqtSignal(str)  # Signal for error messages to UI
    status_signal = pyqtSignal(str)  # what the run is busy with, when nothing is wrong

    # Max concurrent track downloads. 4 is the measured sweet spot:
    # linear speedup through 4, diminishing returns past 6 (CPU-bound ffmpeg).
    MAX_WORKERS = 4

    def __init__(
        self,
        cancel_event: threading.Event | None = None,
        *,
        audio_format: str = "mp3",
        audio_quality: str = "192",
        include_track_number: bool = False,
        artist_first: bool = False,
        title_only: bool = False,
        sample_rate: str = "auto",
        loose_match: bool = False,
        fetch_lyrics: bool = False,
        cookies_file: str | None = None,
        cover_size: str = "640",
        write_tags: bool = True,
    ):
        super().__init__()
        self.counter = 0  # Initialize counter to zero
        self.session = requests.Session()
        self.spotifydown_api = None
        self._cancel_event = cancel_event or threading.Event()
        self._failed_tracks: list[str] = []  # Track failed downloads
        # (title, artists, track id, reason) for the failed list in the playlist folder
        self._failure_notes: list[tuple[str, str, str, str]] = []
        self.failed_list_path: str | None = None
        self.short_listing = ""  # set when spotify listed only part of the playlist
        # titles this run saved from a closest result instead of a confident match
        self._closest_titles: list[str] = []
        self.closest_list_path: str | None = None
        # Output options. audio_format must be a key of SUPPORTED_FORMATS;
        # audio_quality only applies to lossy formats (mp3/m4a/opus).
        self.audio_format = audio_format if audio_format in SUPPORTED_FORMATS else "mp3"
        self.audio_quality = audio_quality if audio_quality in SUPPORTED_QUALITIES else "192"
        self.include_track_number = bool(include_track_number)
        self.artist_first = bool(artist_first)
        self.title_only = bool(title_only)
        self.sample_rate = sample_rate if sample_rate in SUPPORTED_SAMPLE_RATES else "auto"
        # opt-in: when strict title/artist matching fails, fall back to the
        # duration-closest youtube result (recovers cross-script matches);
        # off by default so the wrong-audio safeguard (#52) stays the default.
        self.loose_match = bool(loose_match)
        # opt-in: artist + title are sent to lrclib.net to embed the lyrics
        self.fetch_lyrics = bool(fetch_lyrics)
        self.cover_size = cover_size if cover_size in SUPPORTED_COVER_SIZES else "640"
        self.cookies_file = os.path.expanduser(cookies_file) if cookies_file else None
        self._cookies_text = None
        self._js_runtime = None
        if self.cookies_file:
            # read once here, on the caller's thread: loading redirects stderr
            try:
                self._cookies_text = _cookies_text(self.cookies_file)
                self._js_runtime = find_js_runtime()
                log.info("youtube cookies: on, js runtime: %s", self._js_runtime)
            except Exception as exc:
                log.error("youtube cookies unreadable, running without them: %s", exc)
                self.cookies_file = None
        self._counter_lock = threading.Lock()
        self._failed_lock = threading.Lock()
        self._filename_lock = threading.Lock()
        self._manifest_lock = threading.Lock()
        self._manifest_path: str | None = None
        self._manifest_owners: dict[str, str] = {}
        self._manifest_files: dict[str, str] = {}
        self.write_tags = write_tags
        # track id -> file, for songs an interrupted run left without tags
        self._untagged: dict[str, str] = {}
        # file name -> closest-result record, for the folder's files that came from one
        self._closest_records: dict[str, dict] = {}
        # the closest-result pick behind the track this thread is on; workers run one track each
        self._pick = threading.local()
        # youtube blocks per-IP, so it hits every track at once; say it once
        # rather than 300 times, and say what it actually means
        self._network_blocked = False
        self._rate_limit_noted = False
        self._block_notice = ""  # what was said, for the closing line
        self._refused = 0  # songs lost to it
        self._in_flight_files: set[str] = set()
        self._total_tracks = 0

    def is_cancelled(self) -> bool:
        """Check if cancellation has been requested."""
        return self._cancel_event.is_set()

    @contextlib.contextmanager
    def _youtube(self, opts: dict):
        """YoutubeDL for one request, with the user's cookies when set."""
        # in a terminal yt-dlp colours its errors even for a logger, and we show and save them
        opts = {**opts, "color": "never"}
        if not self.cookies_file:
            # no js runtime: anonymous requests keep yt-dlp's js-less client set
            with YoutubeDL({**opts, "js_runtimes": {}}) as ydl:
                yield ydl
            return
        # yt-dlp rewrites its cookie file on close and workers run in parallel,
        # so each request gets a private copy and the user's file is only read
        fd, copy = tempfile.mkstemp(prefix=_cookies_copy_prefix(), suffix=".txt")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(self._cookies_text)
            name, path = self._js_runtime or ("deno", None)
            runtimes = {name: {"path": path}} if path else {name: {}}
            with YoutubeDL({**opts, "cookiefile": copy, "js_runtimes": runtimes}) as ydl:
                yield ydl
        finally:
            with contextlib.suppress(OSError):
                os.remove(copy)

    @staticmethod
    def _is_bot_check(reason: str) -> bool:
        """True for YouTube's "confirm you're not a bot" refusal and its captcha, which are
        applied to a network. The age gate opens with the same words as the first and is
        about one upload."""
        text = (reason or "").lower()
        return (
            "not a bot" in text
            or "captcha challenge" in text
            or ("sign in to confirm" in text and "your age" not in text)
        )

    @staticmethod
    def _is_rate_limit(reason: str) -> bool:
        """True for YouTube's hourly limit on a session, in its words or in yt-dlp's."""
        text = (reason or "").lower().replace("\u2019", "'")
        return "rate-limited by youtube" in text or "isn't available, try again later" in text

    # yt-dlp's wording for a failure of this one upload (region block, removal, private,
    # members-only, age gate), where another result for the same song may still play
    _GONE_MARKERS = (
        "unavailable",
        "not available",
        "isn't available",
        "in your country",
        "private video",
        "removed",
        "members-only",
        "confirm your age",
    )
    _MAX_GONE_UPLOADS = 3

    @classmethod
    def _upload_is_gone(cls, reason: str) -> bool:
        text = (reason or "").lower().replace("\u2019", "'")
        # both can read "isn't available" or "unavailable", and no other upload escapes them
        if cls._is_rate_limit(text) or cls._is_bot_check(text):
            return False
        return any(marker in text for marker in cls._GONE_MARKERS)

    def _say_blocked(self, notice: str) -> None:
        self._block_notice = notice
        self.error_signal.emit(notice)

    def _note_rate_limited(self) -> None:
        """Say once that YouTube has stopped serving this session for a while."""
        with self._failed_lock:
            self._refused += 1
            if self._rate_limit_noted:
                return
            self._rate_limit_noted = True
        log.error("youtube rate-limited this session; downloads are refused until it lifts")
        who = "the account your cookies belong to" if self.cookies_file else "this session"
        self._say_blocked(
            f"YouTube has rate-limited {who} for up to an hour and is refusing downloads "
            "until that lifts. Wait, then run the same link again into the same folder: "
            "tracks already saved are skipped."
        )

    def _note_if_network_blocked(self, reason: str) -> None:
        """Emit one plain-language notice the first time YouTube gates us.

        The gate is applied to the whole network, so it is said once instead of
        once per track. Called for a track that the gate left with nothing saved.
        """
        if not self._is_bot_check(reason):
            return
        with self._failed_lock:
            self._refused += 1
            if self._network_blocked:
                return
            self._network_blocked = True
        if self.cookies_file:
            log.error("youtube is gating this network even with cookies; they are likely stale")
            self._say_blocked(
                "YouTube is still asking this network to prove it isn't a bot with your "
                "cookies loaded, which usually means they have expired. Export them again."
            )
            return
        log.error("youtube is gating this network (bot check); downloads cannot proceed")
        self._say_blocked(
            "YouTube is asking this network to prove it isn't a bot, so downloads are "
            "being refused. This is applied to your IP, not to Sunnify: try another "
            "network or connection, wait a few hours, or use YouTube cookies (see the docs)."
        )

    def _get_user_friendly_error(self, error: Exception, track_title: str = "") -> str:
        """Convert exception to user-friendly error message."""
        if isinstance(error, RateLimitError):
            return "Rate limited by Spotify - waiting..."
        if isinstance(error, NetworkError):
            return "Network error - retrying..."
        if isinstance(error, ContentUnavailableError):
            return str(error)
        if isinstance(error, ExtractionError):
            return f"Could not access '{track_title}' - may be unavailable"
        if self._is_bot_check(str(error)):
            return f"YouTube blocked this network - '{track_title}' skipped"
        if self._is_rate_limit(str(error)):
            return f"YouTube rate limit - '{track_title}' skipped"
        if "on YouTube but not saved" in str(error):
            return f"'{track_title}' is {error}"
        if "HTTP Error 429" in str(error):
            return "YouTube rate limit - waiting..."
        error_text = str(error).lower()
        if "no answer from youtube" in error_text:
            return f"YouTube did not answer - '{track_title}' skipped"
        if (
            "no video formats" in error_text
            or "no playable audio source" in error_text
            or "unavailable" in error_text
        ):
            return f"'{track_title}' not found on YouTube"
        return f"Error: {str(error)[:50]}"

    def ensure_spotifydown_api(self):
        if self.spotifydown_api is None:
            self.spotifydown_api = PlaylistClient(session=self.session)
        return self.spotifydown_api

    def sanitize_text(self, text):
        """Sanitize text for filename usage."""
        return sanitize_filename(text, allow_spaces=True)

    def _compose_filename(self, sanitized_title, sanitized_artists, track_num=None, disambig=None):
        """Filename from the naming settings (#77, #91). Parts arrive
        sanitized, so composition can't change path safety. disambig is a
        track id appended when two tracks resolve to the same name."""
        if self.title_only:
            # a title that sanitizes to nothing falls back rather than yield ".mp3"
            stem = sanitized_title or sanitized_artists or "track"
        elif self.artist_first:
            stem = f"{sanitized_artists} - {sanitized_title}"
        else:
            stem = f"{sanitized_title} - {sanitized_artists}"
        if disambig:
            # capped here so a very long title cannot push the id out of the name
            stem = f"{cap_filename(stem, 200)} [{disambig}]"
        fmt = self.audio_format if self.audio_format in SUPPORTED_FORMATS else "mp3"
        ext = SUPPORTED_FORMATS[fmt]["ext"]
        if self.include_track_number and track_num is not None:
            return f"{track_num:02d}. {stem}.{ext}"
        return f"{stem}.{ext}"

    def format_playlist_name(self, metadata: PlaylistInfo):
        owner = metadata.owner or "Spotify"
        return f"{metadata.name} - {owner}".strip(" -")

    def prepare_playlist_folder(self, base_folder, playlist_name):
        os.makedirs(base_folder, exist_ok=True)
        # Same cross-platform sanitizer as track files (windows reserved
        # chars/device names, posix rules - see sanitize_filename's doc refs).
        safe_name = sanitize_filename(playlist_name)
        if not safe_name or safe_name == "Unknown":
            safe_name = "Sunnify Playlist"
        playlist_folder = os.path.join(base_folder, safe_name)
        # If the ascii-allowlist-era folder name ("Name  Owner") exists, keep
        # using it so re-runs resume there instead of orphaning the manifest (#40).
        legacy_name = "".join(
            ch for ch in playlist_name if ch.isalnum() or ch in (" ", "_")
        ).strip()
        legacy_folder = os.path.join(base_folder, legacy_name)
        if legacy_name and legacy_name != safe_name and os.path.isdir(legacy_folder):
            playlist_folder = legacy_folder
        try:
            os.makedirs(playlist_folder, exist_ok=True)
        except OSError:
            log.error("could not create playlist folder %r", playlist_folder, exc_info=True)
            raise
        return playlist_folder

    @staticmethod
    def _widen_search(search_query: str) -> str:
        """Search several YouTube results instead of only the top hit.

        A track's #1 result can be region-locked or removed; `ytsearch1`
        fails the whole download in that case (closes #42). Widening to
        `ytsearch5` lets yt-dlp skip unavailable results and download the
        first one that actually plays.
        """
        if search_query.startswith("ytsearch1:"):
            return "ytsearch5:" + search_query[len("ytsearch1:") :]
        return search_query

    @staticmethod
    def _simplify_search(search_query: str) -> str:
        """Strip parenthetical/bracketed qualifiers for a looser fallback.

        Hyper-specific titles (classical works like `(Wiegenlied, Op. 49,
        No. 4)`, tone tracks like `(528 Hz)`) can return zero YouTube
        matches. Dropping the qualifiers widens the net on a second attempt.
        Returns the original query unchanged if there is nothing to strip.
        """
        _, sep, terms = search_query.partition(":")
        if not sep:
            terms = search_query
        stripped = re.sub(r"[\(\[\{].*?[\)\]\}]", " ", terms)
        stripped = re.sub(r"\s+", " ", stripped).strip()
        if not stripped or stripped == terms.strip():
            return search_query
        return f"ytsearch5:{stripped}"

    # Max spotify-vs-youtube length gap to count as the same recording; the
    # top hit is often the music video or an extended cut.
    _DURATION_TOLERANCE_S = 7

    # Wider bound for the title+duration combined check: right title but >30s
    # off means remix/live/extended - fail loudly rather than ship it.
    _DURATION_TOLERANCE_S_WIDE = 30

    @staticmethod
    def _normalize_title(s: str | None) -> str:
        """Lowercase, strip diacritics, drop bracketed segments + `feat./ft.`
        tails, collapse to word characters + spaces (any script). Used on
        BOTH sides of title comparison.

        Critically: this does NOT split on ` - ` because YouTube titles
        commonly use the `Artist - Song` convention; splitting would turn
        "The Weeknd - Blinding Lights" into just "The Weeknd" and lose the
        song name. Spotify-side variant stripping (`Title - Remastered`)
        is handled separately in `_spotify_title_core`.
        """
        if not s:
            return ""
        import unicodedata

        s = s.translate(_ARABIC_SCRIPT_FOLDS)
        # NFKD + drop combining marks: "Café" -> "Cafe", "أ" -> "ا"
        s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
        # every script's decimal digits compare as ascii: "٢٠٢٦", "۲۰۲۶", "२०२६" -> "2026"
        s = "".join(
            str(unicodedata.decimal(c)) if c.isdecimal() and not c.isascii() else c for c in s
        )
        s = s.lower()
        s = re.sub(r"\([^)]*\)", " ", s)  # "Hello (Remix)" -> "Hello "
        s = re.sub(r"\[[^\]]*\]", " ", s)  # "Hello [Edit]" -> "Hello "
        s = re.sub(r"\b(feat\.?|ft\.?)\s+.*$", "", s, flags=re.IGNORECASE)
        # Strip apostrophes BEFORE the general punctuation->space step so
        # "I'm" becomes "im" not "i m".
        s = s.replace("'", "").replace("’", "")
        # Keep letters/digits/marks from ANY script (#77). Category M is
        # load-bearing: indic/thai vowel signs are combining-class-0 marks,
        # and dropping them collapses distinct words ("दिल"/"दाल").
        s = "".join(
            ch if (ch.isspace() or unicodedata.category(ch)[0] in "LNM") else " " for ch in s
        )
        s = re.sub(r"\s+", " ", s).strip()
        return s

    @staticmethod
    def _spotify_title_core(s: str | None) -> str:
        """Drop the ` - Variant` suffix Spotify adds to differentiate releases.

        Examples:
            "Bohemian Rhapsody - Remastered 2011" -> "Bohemian Rhapsody"
            "Hello - Live"                        -> "Hello"
            "Sweet Disposition - Remix Edit"      -> "Sweet Disposition"
            "Take-Off"                            -> "Take-Off" (literal hyphen, no spaces)
            "Mi Gente"                            -> "Mi Gente"

        Only applied to the Spotify-side title before fuzzy comparison so
        a YouTube upload titled just "Bohemian Rhapsody" still matches.
        Don't apply this to YouTube titles - they use ` - ` for
        `Artist - Song` and the strip would lose the song name.
        """
        if not s:
            return ""
        return s.split(" - ", 1)[0]

    @staticmethod
    def _other_cut_words(text: str | None) -> set[str]:
        """The other-cut markers a title carries, brackets included ("(Inst.)" -> {"inst"})."""
        import unicodedata

        folded = "".join(
            c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c)
        ).lower()
        found = _OTHER_CUT_RE.findall(re.sub(r"[\W_]+", " ", folded))
        return {_OTHER_CUT_ALIASES.get(word, word) for word in found}

    @classmethod
    def _names_other_cut(
        cls, yt_title: str | None, expected_title: str | None, expected_artists: str | None
    ) -> bool:
        """True when the upload says it is a cover, live take, instrumental, sped-up edit
        or the like and the Spotify track does not. Such an upload shares the title, the
        artist and often the exact length, so nothing after this gate can tell it apart."""
        own = cls._other_cut_words(f"{expected_title or ''} {expected_artists or ''}")
        return bool(cls._other_cut_words(yt_title) - own)

    @classmethod
    def _channel_is_artist(cls, entry: dict, artist_tokens: list[str]) -> bool:
        """True when the upload's channel is one of the track's artists.

        Art tracks ("Artist - Topic") and an artist's own channel title an
        upload with the song name alone, so the title can't carry the artist.
        Whole names only: the channel's words must contain the artist's words
        in order, or equal them with the spaces dropped ("johnlennon",
        "TheWeekndVEVO"). A substring would let "sia" match "asia music".
        """
        words = cls._normalize_title(entry.get("channel") or entry.get("uploader")).split()
        squeezed = "".join(words).removesuffix("vevo")
        for artist in artist_tokens:
            name = artist.split()
            if not name:
                continue
            if any(words[i : i + len(name)] == name for i in range(len(words) - len(name) + 1)):
                return True
            if "".join(name) == squeezed:
                return True
        return False

    @classmethod
    def _title_plausibly_matches(cls, yt_title: str | None, expected_title: str | None) -> bool:
        """True when the YouTube candidate's title could reasonably be the
        Spotify track. The Spotify side gets its variant suffix dropped
        first so "Hello - Live" matches a plain "Hello" upload; the YouTube
        side is normalized as-is (its ` - ` is usually `Artist - Song`).
        Substring match for titles >= 4 chars, word-boundary match for
        shorter ones (so a single-letter song name like "i" doesn't match
        every YouTube video)."""
        core = cls._spotify_title_core(expected_title)
        target = cls._normalize_title(core)
        if not target:
            # "(sic)" is the title itself, but "Song (sic)" is still another song
            yt_title, core = (
                re.sub(r"(^|[-\u2013\u2014:|])\s*[(\[]([^)\]]*)[)\]]", r"\1 \2 ", text or "")
                for text in (yt_title, core)
            )
            target = cls._normalize_title(core)
            # "Shooter Interlude" is not "(Interlude)", so the words must fill a whole part
            sep = r"(?:\s[-\u2013\u2014:|]|[-\u2013\u2014:|]\s)(?![^(\[]*[)\]])"
            parts = re.split(sep, yt_title)
            return bool(target) and target in map(cls._normalize_title, parts)
        yt = cls._normalize_title(yt_title)
        if not yt:
            return False
        if len(target) >= 4:
            return target in yt
        return target in yt.split()

    def _select_youtube_match(
        self,
        search_query,
        expected_duration_s,
        expected_title=None,
        expected_artists=None,
        exclude=(),
        loose=None,
    ):
        """Return the best YouTube watch URL for a search, or None.

        Selection policy (closes #52):
          1. Filter to candidates whose title plausibly matches the Spotify
             track title (substring / word match on a normalized form) and
             does not name another cut of it (cover, live, instrumental...).
             Rules out the failure mode where YouTube's top hit is a
             DIFFERENT track by the SAME artist with a similar duration -
             e.g. searching "Mi Gente DJ Goja audio" returns "Dj Goja -
             Mi Chico" at the top, only ~2s off the real Mi Gente, and the
             prior pure-duration matcher would happily pick it and write
             Mi Gente metadata onto Mi Chico audio.
          2. Require an artist too, in the YouTube title or as the channel
             that uploaded it, and return None if none does. Artists written
             only in non-latin script skip this gate, since YouTube usually
             romanizes them.
          3. Among the resulting pool, pick the duration-closest if duration
             is known, but reject the whole result if even the best
             candidate's duration is >30s off the Spotify track - that means
             the closest title-matching upload is a remix / live cover /
             extended edit, and shipping a 5-minute remix under a 2-minute
             track's metadata still corrupts the library.
          4. If no candidate's title passes, return None. The caller treats
             that as "not found on YouTube" - strictly better than shipping
             the wrong audio under the right cover. With `loose` (loose_match
             unless given), the None of steps 2, 3 and 4 becomes _loose_pick's
             duration-closest result (#146).

        `expected_title` + `expected_artists` are optional so legacy callers
        that haven't been updated still work via the older trust-the-top-
        hit-unless-duration-is-clearly-off policy.
        """
        self._pick.closest = None
        loose = self.loose_match if loose is None else loose
        select_opts = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "extract_flat": True,
            "ignoreerrors": True,
            "retries": 5,
            "socket_timeout": 15,
            "concurrent_fragment_downloads": 4,
        }
        log.debug(
            "yt search: query=%r title=%r artists=%r dur=%ss",
            search_query,
            expected_title,
            expected_artists,
            expected_duration_s,
        )
        ytlog = _YtdlpLog()
        try:
            with self._youtube({**select_opts, "logger": ytlog}) as ydl:
                info = ydl.extract_info(search_query, download=False)
        except Exception as exc:
            log.warning("yt search raised %s: %s", type(exc).__name__, str(exc)[:300])
            return None
        entries = [e for e in (info or {}).get("entries", []) if e and e.get("id")]
        if entries or not ytlog.last_error:
            self._pick.answered = True
        if exclude:
            # uploads that already proved unplayable here; nothing left is not a search failure
            entries = [e for e in entries if e["id"] not in exclude]
            if not entries:
                return None
        if not entries:
            # distinct from "found results but filtered out"
            log.warning(
                "yt search returned 0 entries for %r: %s",
                search_query,
                (ytlog.last_error or "no error reported by yt-dlp")[:300],
            )
            return None
        log.debug("yt search returned %d entries", len(entries))

        if expected_title:
            title_ok = [
                e
                for e in entries
                if self._title_plausibly_matches(e.get("title"), expected_title)
                and not self._names_other_cut(e.get("title"), expected_title, expected_artists)
            ]
            if not title_ok:
                log.info(
                    "title filter rejected all %d candidates for %r (e.g. %r)",
                    len(entries),
                    expected_title,
                    (entries[0].get("title") if entries else None),
                )
                if loose:
                    return self._loose_pick(entries, expected_duration_s)
                return None

            # Require an artist alongside the song name, in the YouTube title
            # or as the channel that uploaded it: rejects right-title-wrong-
            # uploader remixes. Prefer not-found over wrong audio (#52).
            # Title-only when no artists are known.
            pool = title_ok
            if expected_artists:
                # Split on collaboration separators BEFORE normalizing -
                # normalization eats commas, which would collapse the
                # multi-artist string into one unmatchable token.
                raw_tokens = re.split(
                    r"[,&]+|\s+(?:feat\.?|ft\.?)\s+",
                    expected_artists,
                    flags=re.IGNORECASE,
                )
                artist_tokens = [self._normalize_title(t) for t in raw_tokens]
                artist_tokens = [t for t in artist_tokens if t]
                if artist_tokens:
                    pool = [
                        e
                        for e in title_ok
                        if any(
                            artist in self._normalize_title(e.get("title") or "")
                            for artist in artist_tokens
                        )
                        or self._channel_is_artist(e, artist_tokens)
                    ]
                    if not pool and not any(re.search(r"[a-z0-9]", t) for t in artist_tokens):
                        # Native-script artists usually appear romanized on
                        # YouTube, so an all-non-latin token set would reject
                        # everything; fall back to title-only.
                        log.info(
                            "artist gate skipped: no latin token in %r, falling back to title-only",
                            expected_artists,
                        )
                        pool = title_ok
                    if not pool:
                        log.info(
                            "artist filter rejected all %d title-matches (artists=%r)",
                            len(title_ok),
                            expected_artists,
                        )
                        if loose:
                            return self._loose_pick(title_ok, expected_duration_s)
                        return None

            chosen = pool[0]
            if expected_duration_s:
                timed = [e for e in pool if e.get("duration")]
                if timed:
                    chosen = min(timed, key=lambda e: abs(e["duration"] - expected_duration_s))
                    # Right title+artist but wildly wrong duration = live
                    # cover / extended mix; still the wrong audio to ship.
                    off = abs(chosen["duration"] - expected_duration_s)
                    if off > self._DURATION_TOLERANCE_S_WIDE:
                        log.info(
                            "closest candidate duration off by %.0fs (>%ss), rejecting",
                            off,
                            self._DURATION_TOLERANCE_S_WIDE,
                        )
                        if loose:
                            # the right length may sit under another spelling of the title
                            return self._loose_pick(entries, expected_duration_s)
                        return None
            log.debug("selected youtube video %s", chosen["id"])
            return f"https://www.youtube.com/watch?v={chosen['id']}"

        # Legacy path - kept for any caller that hasn't been updated yet.
        chosen = entries[0]
        if expected_duration_s:
            top_duration = chosen.get("duration")
            top_off = top_duration is None or (
                abs(top_duration - expected_duration_s) > self._DURATION_TOLERANCE_S
            )
            if top_off:
                timed = [e for e in entries if e.get("duration")]
                if timed:
                    chosen = min(timed, key=lambda e: abs(e["duration"] - expected_duration_s))
        return f"https://www.youtube.com/watch?v={chosen['id']}"

    def _loose_pick(self, candidates, expected_duration_s):
        """Opt-in fallback (Settings: "use closest result if no match").

        When strict title/artist matching finds nothing, return the
        duration-closest candidate (or the top result if durations are
        missing). Recovers cross-script matches the ascii title filter can
        never make - e.g. a Latin Spotify title vs a Greek/Cyrillic/CJK
        youtube title. Trades the never-grab-the-wrong-audio guarantee for
        coverage, which is why the caller only reaches here when loose_match
        is on (off by default). The pick is noted for the thread's track so
        the song can be listed for checking.
        """
        if not candidates:
            return None
        chosen = candidates[0]
        if expected_duration_s:
            timed = [e for e in candidates if e.get("duration")]
            if timed:
                chosen = min(timed, key=lambda e: abs(e["duration"] - expected_duration_s))
        url = f"https://www.youtube.com/watch?v={chosen['id']}"
        log.warning(
            "loose match (no confident title/artist match): selected %s %r",
            chosen["id"],
            chosen.get("title"),
        )
        self._pick.closest = {
            "url": url,
            "upload": chosen.get("title") or "",
            "duration": chosen.get("duration"),
        }
        return url

    def download_track_audio(
        self,
        search_query,
        destination,
        expected_duration_s=None,
        expected_title=None,
        expected_artists=None,
    ):
        # Check for FFmpeg first
        ffmpeg_path = get_ffmpeg_path()
        if not ffmpeg_path:
            if sys.platform == "win32":
                instructions = "Install via: winget install Gyan.FFmpeg or choco install ffmpeg"
            elif sys.platform == "darwin":
                instructions = "Install via: brew install ffmpeg (macOS)"
            else:
                instructions = "Install via: apt install ffmpeg (Linux)"
            raise RuntimeError(f"FFmpeg not found! {instructions}")

        fmt = self.audio_format if self.audio_format in SUPPORTED_FORMATS else "mp3"
        ext = SUPPORTED_FORMATS[fmt]["ext"]
        is_lossy = SUPPORTED_FORMATS[fmt]["lossy"]

        base, _ = os.path.splitext(destination)
        postprocessor = {
            "key": "FFmpegExtractAudio",
            "preferredcodec": fmt,
        }
        if is_lossy:
            postprocessor["preferredquality"] = self.audio_quality

        ydl_opts = {
            "format": "bestaudio/best",
            "quiet": True,
            "no_warnings": True,
            "ffmpeg_location": ffmpeg_path,
            "retries": 5,
            "socket_timeout": 15,
            "concurrent_fragment_downloads": 4,
            "ignoreerrors": True,
            "postprocessors": [postprocessor],
        }
        # yt-dlp reports ffmpeg's last line, which is "Conversion failed!" unless it only says errors
        convert = ["-loglevel", "error"]
        if fmt == "flac":
            # 24 bit otherwise: twice the size for a source that has no such detail
            convert += ["-sample_fmt", "s16"]
        if self.sample_rate != "auto" and fmt in ("mp3", "flac", "wav"):
            # "extractaudio" is the only key yt-dlp matches for this PP.
            # opus excluded (libopus is 48 kHz-only); m4a excluded (may
            # stream-copy aac, where ffmpeg silently drops -ar).
            convert += ["-ar", self.sample_rate]
        ydl_opts["postprocessor_args"] = {"extractaudio": convert}

        expected_path = base + "." + ext

        # Success = an audio file actually on disk, so an empty search fails loudly.
        queries = [self._widen_search(search_query)]
        # "audio" favours the song over its video, but it can push a little-played
        # upload out of the results altogether, so the last search goes without (#158)
        for query in (self._simplify_search(queries[0]), queries[0].removesuffix(" audio")):
            if query not in queries:
                queries.append(query)
        searches = [(query, False) for query in queries]
        if self.loose_match:
            # a closest result only once no search has a confident match
            searches += [(query, True) for query in queries]

        # yt-dlp's maintained defaults first, then a different client family:
        # youtube bot-challenges per-IP and per-client, so a second family is
        # worth one retry. Never a pinned list - see _retry_player_clients.
        fallback_opts = dict(ydl_opts)
        retry_clients = _retry_player_clients()
        if retry_clients:
            fallback_opts["extractor_args"] = {"youtube": {"player_client": list(retry_clients)}}
        attempts = [("default", ydl_opts), ("fallback", fallback_opts)]

        # uploads that turned out to be blocked or removed for this user; the same
        # search usually holds another acceptable one
        gone: set[str] = set()
        bot_check = ""
        rate_limited = False
        refused = False
        why = ""
        self._pick.answered = False
        for query, loose in searches:
            if loose and refused:
                break  # there was a confident match; youtube just didn't serve it
            while len(gone) < self._MAX_GONE_UPLOADS:
                video_url = self._select_youtube_match(
                    query,
                    expected_duration_s,
                    expected_title=expected_title,
                    expected_artists=expected_artists,
                    exclude=gone,
                    loose=loose,
                )
                if not video_url:
                    break
                upload_gone = False
                for label, opts in attempts:
                    # per-attempt bridge captures yt-dlp's own error even when
                    # ignoreerrors swallows it (no exception, no file)
                    ytlog = _YtdlpLog()
                    reason = ""
                    saved = False
                    try:
                        with _work_folder(os.path.dirname(destination)) as work:
                            # a folder name is literal text, not a template
                            # ref: https://github.com/yt-dlp/yt-dlp#output-template
                            template = os.path.join(work, "audio").replace("%", "%%") + ".%(ext)s"
                            with self._youtube(
                                {**opts, "outtmpl": template, "logger": ytlog}
                            ) as ydl:
                                info = ydl.extract_info(video_url, download=True)
                            made = os.path.join(work, f"audio.{ext}")
                            # a conversion that failed half way leaves a file too, but
                            # yt-dlp then still names the one it started from
                            ended = (info or {}).get("requested_downloads") or [{}]
                            ended_as = os.path.basename(ended[0].get("filepath") or "")
                            if ended_as == f"audio.{ext}" and os.path.exists(made):
                                _move_into_place(made, expected_path)
                                _remove_source(expected_path)
                                saved = True
                    except Exception as exc:
                        reason = str(exc)
                        log.warning(
                            "download attempt (%s) failed for %s: %s",
                            label,
                            video_url,
                            reason[:300],
                        )
                    else:
                        if not saved:
                            # the silent case: yt-dlp produced no file without
                            # raising; the bridge holds the real reason
                            reason = (ytlog.last_error or "no error reported by yt-dlp").strip()
                            log.warning(
                                "download attempt (%s) produced no file for %s: %s",
                                label,
                                video_url,
                                reason[:300],
                            )
                    if saved:
                        if label != "default":
                            log.info("recovered via %s player clients", label)
                        return expected_path
                    if self._is_bot_check(reason):
                        bot_check = reason
                    rate_limited = rate_limited or self._is_rate_limit(reason)
                    upload_gone = upload_gone or self._upload_is_gone(reason)
                    why = reason
                if not upload_gone:
                    refused = True
                    break
                gone.add(video_url.rsplit("=", 1)[-1])
                log.info("%s is not playable here, trying the next acceptable result", video_url)
            if rate_limited:
                # a second search only spends more requests against the limit
                break

        log.debug("no playable audio landed for query set %r", queries)
        if bot_check:
            # said only for a track nothing saved: the retry clients often pass a check
            # the default ones met
            self._note_if_network_blocked(bot_check)
            raise RuntimeError("YouTube asked this network to confirm it's not a bot")
        if rate_limited:
            self._note_rate_limited()
            raise RuntimeError("this session has been rate-limited by YouTube")
        if why:
            why = re.sub(r"^ERROR:\s+(\[download\] |\[\w+\] \S+: )?", "", why)
            # ffmpeg names the part that spoke; stopped early it leaves only its banner
            why = re.sub(r"(conversion failed: )(?:\[[^\]]* @ \w+\] )+", r"\1", why)
            why = re.sub(r"(conversion failed):\s+lib\w+ .*", r"\1", why)
            # the first sentence is the reason, the rest is advice for yt-dlp's own command line
            why = re.split(r"[.;] |\n", why)[0]
            raise RuntimeError(f"on YouTube but not saved: {why[:100]}")
        if not self._pick.answered:
            raise RuntimeError("no answer from YouTube")
        raise RuntimeError("no playable audio source found on YouTube for this track")

    def _download_one_track(
        self, track, playlist_folder_path, default_cover_url, track_num=0, album_artist=""
    ):
        """Download a single track. Runs inside a ThreadPoolExecutor worker.

        Returns None on success, the track title on failure (for _failed_tracks).
        Qt signals emitted here cross thread boundaries via queued connections,
        which is safe.

        track_num (1-based) is passed through to song_meta so the ID3 TRCK
        frame can be populated for playlist ordering. album_artist is set for
        album links only.
        """
        if self.is_cancelled():
            return None

        if getattr(track, "stand_in", False):
            try:
                named = self.ensure_spotifydown_api().get_track(track.id)
            except Exception as exc:
                # without a title there is nothing to search youtube for
                reason = f"Spotify gave no details for this song: {exc}"
                self.error_signal.emit(f"'{track.title}' skipped: {reason}")
                log.warning("track failed: '%s': %s", track.title, reason[:200])
                self._record_failure(track, reason)
                self._finish_track_ui()
                return track.title
            named.album = track.album or named.album
            track = named

        track_title = track.title
        artists = track.artists
        sanitized_title = self.sanitize_text(track_title)
        sanitized_artists = self.sanitize_text(artists)

        # already here, whatever it would be called today; only its tags are missing
        untagged = self._untagged.get(track.id)
        filename = self._compose_filename(sanitized_title, sanitized_artists, track_num)
        filepath = (
            os.path.join(playlist_folder_path, untagged)
            if untagged
            else _song_path(playlist_folder_path, filename)
        )

        # Collision guard: distinct tracks can resolve to the same name
        # (always possible, likely under title_only), and parallel workers
        # racing os.path.exists would clobber each other. Claim under a lock;
        # if taken in-flight, on a case-folding filesystem, or on disk owned
        # by a different track per the manifest, suffix the track id.
        with self._filename_lock:
            claim = filepath.casefold()
            if not untagged and (
                claim in self._in_flight_files or self._file_belongs_to_other(filepath, track.id)
            ):
                log.info(
                    "filename collision: %r already claimed, suffixing track id %s",
                    os.path.basename(filepath),
                    track.id,
                )
                filename = self._compose_filename(
                    sanitized_title, sanitized_artists, track_num, disambig=track.id
                )
                filepath = _song_path(playlist_folder_path, filename)
                claim = filepath.casefold()
            self._in_flight_files.add(claim)

        # Per-track enrichment: the playlist embed carries no per-track cover
        # url (the "all 300 songs have the same cover" report) and no album
        # at all (#104), so fetch /embed/track/{id} when any of them is
        # missing. ~100-300ms per track, overlapped by other workers in
        # parallel mode.
        cover_url = self._cover_for(getattr(track, "cover_sizes", None), track.cover_url)
        album_name = track.album or ""
        release_date = track.release_date or ""
        if (
            (not cover_url or not album_name or not release_date)
            and track.id
            and self.spotifydown_api is not None
            and not self.is_cancelled()
        ):
            try:
                enriched = self.spotifydown_api.get_track(track.id)
                if enriched:
                    if enriched.cover_url:
                        cover_url = self._cover_for(
                            getattr(enriched, "cover_sizes", None), enriched.cover_url
                        )
                    if not album_name and enriched.album:
                        album_name = enriched.album
                    if not release_date and enriched.release_date:
                        release_date = enriched.release_date
            except Exception as exc:  # optional details, and no reason to lose the song
                log.debug("track enrichment failed for '%s': %s", track_title, exc)

        cover_url = cover_url or default_cover_url

        song_meta = {
            "title": track_title,
            "artists": artists,
            "album": album_name,
            "albumArtist": album_artist,
            "releaseDate": release_date,
            "cover": cover_url or "",
            "file": filepath,
            "trackNumber": track_num,
            "wantLyrics": self.fetch_lyrics,
        }

        # Preview panel shows whichever track most recently started; the
        # worker race is fine (better than a blank panel).
        self.song_meta.emit(dict(song_meta))

        try:
            if os.path.exists(filepath) and not cut_off(filepath):
                if not untagged:  # its record may say it came from a closest result
                    self._record_in_manifest(track.id, filepath)
                self.add_song_meta.emit(song_meta)
                self._finish_track_ui()
                return None

            search_query = f"ytsearch1:{track_title} {artists} audio"
            expected_dur = (track.duration_ms / 1000) if track.duration_ms else None
            try:
                final_path = self.download_track_audio(
                    search_query,
                    filepath,
                    expected_duration_s=expected_dur,
                    expected_title=track_title,
                    expected_artists=artists,
                )
            except Exception as error_status:
                error_msg = self._get_user_friendly_error(error_status, track_title)
                self.error_signal.emit(error_msg)
                # concise reason at WARNING (the per-attempt yt-dlp reason is
                # already logged above); full traceback only when verbose
                log.warning("track failed: '%s': %s", track_title, str(error_status)[:200])
                log.debug("track failure traceback for '%s'", track_title, exc_info=True)
                self._record_failure(track, error_msg)
                self._finish_track_ui()
                return track_title

            if not final_path or not os.path.exists(final_path):
                self.error_signal.emit(f"'{track_title}' - download failed")
                log.warning(
                    "track produced no audio file (no confident match or blocked): '%s'",
                    track_title,
                )
                self._record_failure(
                    track, "no confident match on YouTube, or the upload was blocked"
                )
                self._finish_track_ui()
                return track_title

            self._record_in_manifest(
                track.id, final_path, self._take_closest_pick(track, expected_dur)
            )
            song_meta["file"] = final_path
            self.add_song_meta.emit(song_meta)
            self._finish_track_ui()
            return None
        finally:
            with self._filename_lock:
                self._in_flight_files.discard(filepath.casefold())

    def _cover_for(self, sizes, widest: str | None) -> str | None:
        """The cover to embed: the widest, or the widest within the chosen size."""
        if self.cover_size == "640" or not isinstance(sizes, dict) or not sizes:
            return widest
        return pick_image(sizes, int(self.cover_size)) or widest

    def _record_failure(self, track, reason: str) -> None:
        with self._failed_lock:
            self._failed_tracks.append(track.title)
            self._failure_notes.append((track.title, track.artists, track.id or "", reason))

    def _take_closest_pick(self, track, expected_duration_s) -> dict | None:
        """The record of a track just saved from a closest result; None after a confident match."""
        pick = getattr(self._pick, "closest", None)
        self._pick.closest = None
        if not pick:
            return None
        note = {
            "title": track.title,
            "artists": track.artists,
            "url": pick["url"],
            "upload": pick["upload"],
            "saved": time.strftime("%Y-%m-%d"),
        }
        if pick.get("duration") and expected_duration_s:
            note["off_s"] = round(pick["duration"] - expected_duration_s)
        with self._failed_lock:
            self._closest_titles.append(track.title)
        log.warning(
            "closest result saved, not a confident match: '%s' from %s %r",
            track.title,
            pick["url"],
            pick["upload"],
        )
        return note

    def _write_closest_list(self, folder: str, playlist_name: str) -> str | None:
        """List the folder's songs that came from a closest result, newest first.

        Built from the manifest, so it covers earlier runs and drops a song once
        its file is gone. A list the user deleted only returns when a run adds to it.
        """
        path = os.path.join(folder, CLOSEST_LIST_FILENAME)
        with self._manifest_lock:
            records = sorted(
                self._closest_records.values(), key=lambda r: str(r.get("saved", "")), reverse=True
            )
        with self._failed_lock:
            added = bool(self._closest_titles)
        try:
            if not records:
                with contextlib.suppress(FileNotFoundError):
                    os.remove(path)
                return None
            if not added and not os.path.exists(path):
                return None
            count = len(records)
            lines = [
                f"Sunnify saved {count} track{'s' if count != 1 else ''} in "
                f'"{playlist_name}" from the closest result by length, not a confident match '
                f"({time.strftime('%Y-%m-%d %H:%M')}).",
                "Play each one to check it is the right song. "
                "A track leaves this list once its file is deleted.",
            ]
            for record in records:
                title, artists = _one_line(record.get("title")), _one_line(record.get("artists"))
                lines += ["", f"{title} - {artists}" if artists else title]
                saved = _one_line(record.get("saved"))
                name = _one_line(record["file"])
                lines.append(f"    {name}" + (f" (saved {saved})" if saved else ""))
                upload = _one_line(record.get("upload"))
                if upload:
                    lines.append(f"    from: {upload}{_length_gap(record.get('off_s'))}")
                if record.get("url"):
                    lines.append(f"    {_one_line(record['url'])}")
                if record.get("id"):
                    lines.append(f"    https://open.spotify.com/track/{record['id']}")
            tmp = f"{path}.tmp"
            with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
                handle.write("\n".join(lines) + "\n")
            os.replace(tmp, path)
            return path
        except OSError as exc:
            log.warning("could not write the closest results list in %s: %s", folder, exc)
            return None

    def _write_failed_list(
        self, folder: str, playlist_name: str, resumed: bool = False
    ) -> str | None:
        """List this run's failures next to the songs, or remove a list a clean run made stale.

        Returns the list's path when one was written. Only a run that tried every track
        calls this: a stopped run leaves the previous list alone.
        """
        path = os.path.join(folder, FAILED_LIST_FILENAME)
        with self._failed_lock:
            notes = list(self._failure_notes)
        try:
            if not notes:
                if not self.short_listing:  # songs past the listed ones were not tried
                    with contextlib.suppress(FileNotFoundError):
                        os.remove(path)
                return None
            count = len(notes)
            # a resumed run only lists the songs that were missing, so it has no total
            of = "" if resumed else f" of {self._total_tracks}"
            total = count if resumed else self._total_tracks
            lines = [
                f"Sunnify could not download {count}{of} track{'s' if total != 1 else ''} "
                f'from "{playlist_name}" ({time.strftime("%Y-%m-%d %H:%M")}).',
                "Run the same link again to retry them: tracks already saved are skipped.",
            ]
            if not self.loose_match and any("not found on YouTube" in note[3] for note in notes):
                lines += [
                    'A song that was "not found on YouTube" had no upload that passed the checks, '
                    "and trying again rarely changes that.",
                    '"Use closest result if no match" in Settings (--loose-match) saves the '
                    "closest upload instead, for you to check by ear.",
                ]
            for title, artists, track_id, reason in notes:
                lines += ["", f"{title} - {artists}" if artists else title, f"    {reason}"]
                if track_id:
                    lines.append(f"    https://open.spotify.com/track/{track_id}")
            tmp = f"{path}.tmp"
            with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
                handle.write("\n".join(lines) + "\n")
            os.replace(tmp, path)
            return path
        except OSError as exc:
            log.warning("could not write the failed list in %s: %s", folder, exc)
            return None

    def _finish_track_ui(self) -> None:
        """Update counter + progress bar after a track completes or fails."""
        self.increment_counter()
        if self._total_tracks > 0:
            pct = int(self.counter / self._total_tracks * 100)
            self.dlprogress_signal.emit(min(pct, 100))

    def _load_manifest(self, folder: str) -> set:
        """Load the set of track IDs already downloaded into `folder`.

        The manifest is a JSON-lines file inside the folder; each line is a
        `{"id", "file"}` record. Entries whose file is missing are ignored so
        a track the user deleted re-downloads. Returns the set of valid IDs
        and arms `_manifest_path` for incremental appends during this run.
        """
        import json

        path = os.path.join(folder, MANIFEST_FILENAME)
        self._manifest_path = path
        self._manifest_owners = {}
        self._manifest_files = {}
        self._closest_records = {}
        done: set[str] = set()
        if not os.path.exists(path):
            return done
        try:
            with open(path, encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        record = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(record, dict):
                        continue
                    track_id = record.get("id")
                    filename = record.get("file")
                    if not isinstance(filename, str) or not filename:
                        continue
                    saved = os.path.join(folder, filename)
                    if not os.path.exists(saved) or cut_off(saved):
                        continue
                    # the file's latest record decides: a confident re-download clears the note
                    closest = record.get("closest")
                    if isinstance(closest, dict):
                        self._closest_records[filename.casefold()] = {
                            **closest,
                            "file": filename,
                            "id": track_id if isinstance(track_id, str) else "",
                        }
                    else:
                        self._closest_records.pop(filename.casefold(), None)
                    if track_id:
                        done.add(track_id)
                        self._manifest_owners[filename.casefold()] = track_id
                        self._manifest_files[track_id] = filename
        except OSError:
            return set()
        return done

    def _find_untagged(self, folder: str) -> dict[str, str]:
        songs = self._manifest_files
        with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
            tagged = pool.map(lambda name: has_tags(os.path.join(folder, name)), songs.values())
            return {song: songs[song] for song, ok in zip(songs, tagged, strict=True) if not ok}

    def _file_belongs_to_other(self, filepath: str, track_id) -> bool:
        """True when a file already at this path is a different track's per
        the manifest - a title collision across runs, not a resume hit (#91).
        An unmapped existing file stays a resume hit so crash recovery
        (files present, manifest lost) keeps skipping instead of re-downloading."""
        if not track_id or not os.path.exists(filepath):
            return False
        owner = self._manifest_owners.get(os.path.basename(filepath).casefold())
        return owner is not None and owner != track_id

    def _record_in_manifest(self, track_id, filepath: str, closest: dict | None = None) -> None:
        """Append a completed track to the manifest (thread-safe).

        Append-only JSON-lines so recording a track is O(1) regardless of how
        large the playlist is. Failures are swallowed: the manifest is an
        optimization for resuming, never a hard dependency of a download.
        `closest` marks a file saved from a closest result; it is recorded even
        for a track without an id, which resume then ignores.
        """
        if not self._manifest_path or not (track_id or closest):
            return
        import json

        name = os.path.basename(filepath)
        entry = {"id": track_id or "", "file": name}
        if closest:
            entry["closest"] = closest
        record = json.dumps(entry)
        with self._manifest_lock:
            if track_id:
                # keep the ownership map live so a same-title track later in this
                # run suffixes instead of mistaking the finished file for its own
                self._manifest_owners.setdefault(name.casefold(), track_id)
            if closest:
                self._closest_records[name.casefold()] = {
                    **closest,
                    "file": name,
                    "id": track_id or "",
                }
            else:
                self._closest_records.pop(name.casefold(), None)
            try:
                with open(self._manifest_path, "a", encoding="utf-8") as handle:
                    handle.write(record + "\n")
            except OSError:
                pass

    def scrape_playlist(self, spotify_playlist_link, music_folder):
        # Reset mutable state so repeat invocations on the same scraper
        # instance don't carry stale counters or failure lists.
        with self._counter_lock:
            self.counter = 0
        with self._failed_lock:
            self._failed_tracks.clear()
            self._failure_notes.clear()
            self._closest_titles.clear()
            self._refused = 0
        with self._filename_lock:
            self._in_flight_files.clear()
        self._total_tracks = 0
        self.failed_list_path = None
        self.closest_list_path = None
        self.short_listing = ""

        # A playlist or an album both flow through here. detect_spotify_url_type
        # returns ("playlist"|"album", id); albums reuse the same embed-parsing
        # path with the album embed endpoint (closes #38).
        content_type, playlist_id = detect_spotify_url_type(spotify_playlist_link)
        if content_type not in ("playlist", "album"):
            raise ValueError("Expected a playlist or album URL")
        self.PlaylistID.emit(playlist_id)

        # Bail before network work if stop was already clicked.
        if self.is_cancelled():
            self.PlaylistCompleted.emit("Download cancelled")
            return

        try:
            spotify_api = self.ensure_spotifydown_api()
        except SpotifyDownAPIError as exc:
            raise RuntimeError(str(exc)) from exc

        metadata = spotify_api.get_playlist_metadata(playlist_id, content_type=content_type)
        playlist_display_name = self.format_playlist_name(metadata)
        self.song_Album.emit(playlist_display_name)

        playlist_folder_path = self.prepare_playlist_folder(music_folder, playlist_display_name)
        with folder_lock(playlist_folder_path), keep_awake():
            # Resume support: skip tracks already downloaded in a previous run of
            # this folder before fetching their (rate-limited) metadata, so a huge
            # playlist can be finished across multiple sessions (closes #40).
            _clear_work_folders(playlist_folder_path)
            already_done = self._load_manifest(playlist_folder_path)
            if self.write_tags:
                self._untagged = self._find_untagged(playlist_folder_path)
                already_done -= self._untagged.keys()
            other_format = ""
            if already_done:
                skipping = f"Resuming: skipping {len(already_done)} already-downloaded track(s)"
                fmt = self.audio_format
                if not any(name.endswith(f".{fmt}") for name in self._manifest_owners):
                    other_format = (
                        f"The songs saved here are not {fmt}: use another folder for {fmt}"
                    )
                    skipping += f". {other_format}"
                self.resume_skipped.emit(len(already_done))
                self.status_signal.emit(skipping)
            if self._untagged:
                log.info("%d saved songs have no tags, adding them", len(self._untagged))

            expected_total = metadata.track_count or 0
            # an estimate: songs saved earlier may have left the playlist since
            self._total_tracks = max(expected_total - len(already_done), 0)
            log.info(
                "%s scrape: name=%r id=%s tracks=%d (resume-skipped %d) fmt=%s/%s naming=%s",
                content_type,
                playlist_display_name,
                playlist_id,
                expected_total,
                len(already_done),
                self.audio_format,
                self.audio_quality,
                "title-only"
                if self.title_only
                else ("artist-first" if self.artist_first else "default"),
            )
            self.Resetprogress_signal.emit(0)
            default_cover = self._cover_for(
                getattr(metadata, "cover_sizes", None), metadata.cover_url
            )
            # players tell albums apart by this tag, or by the song's artists when it is missing
            album_artist = ""
            if content_type == "album" and metadata.owner:
                album_artist = " ".join(metadata.owner.split())

            def on_total(total: int) -> None:
                self._total_tracks = total
                if total >= 10:
                    self.status_signal.emit(f"Downloading {total} tracks...")

            futures: list = []
            tracks: dict = {}  # future -> track
            seen: set[str] = set()
            with concurrent.futures.ThreadPoolExecutor(max_workers=self.MAX_WORKERS) as executor:
                try:
                    for track in spotify_api.iter_playlist_tracks(
                        playlist_id,
                        content_type=content_type,
                        skip_ids=already_done,
                        on_total=on_total,
                    ):
                        # past the first page each song costs requests, and all of them at
                        # once is what gets a long playlist throttled (#40)
                        if len(futures) >= 100:
                            concurrent.futures.wait([futures[-20]])
                        if self.is_cancelled():
                            break
                        # a song listed twice is one file, unless its place is in the name
                        if track.id in seen and not self.include_track_number:
                            continue
                        if track.id:
                            seen.add(track.id)
                        futures.append(
                            executor.submit(
                                self._download_one_track,
                                track,
                                playlist_folder_path,
                                default_cover,
                                # position over listing order: a resumed run lists only what is
                                # missing, and each track keeps its place in the playlist (#51)
                                getattr(track, "position", None) or len(futures) + 1,
                                album_artist,
                            )
                        )
                        tracks[futures[-1]] = track
                except ShortListingError as exc:
                    self.short_listing = str(exc)
                    self.error_signal.emit(self.short_listing)
                if not self.is_cancelled():
                    self._total_tracks = len(futures)
                log.info("listed %d tracks to download", len(futures))
                for future in concurrent.futures.as_completed(futures):
                    if self.is_cancelled():
                        # Cancel remaining futures that haven't started yet. In-flight
                        # downloads check is_cancelled at their own top and return early.
                        for f in futures:
                            f.cancel()
                        break
                    try:
                        future.result()
                    except Exception as exc:
                        # _download_one_track handles its own errors; this is
                        # only framework-level fallout (a worker crashed hard).
                        log.error("unexpected worker error", exc_info=exc)
                        self.error_signal.emit(f"Unexpected worker error: {exc}")
                        self._record_failure(tracks[future], f"Unexpected error: {exc}")
                        self._finish_track_ui()

            if self.is_cancelled():
                log.info("scrape cancelled by user (%d done before cancel)", self.counter)
                if self._closest_titles:
                    self.closest_list_path = self._write_closest_list(
                        playlist_folder_path, playlist_display_name
                    )
                self.PlaylistCompleted.emit("Download cancelled")
                return

            # Report completion with failed track count
            ok = max(self._total_tracks - len(self._failed_tracks), 0)
            self.failed_list_path = self._write_failed_list(
                playlist_folder_path, playlist_display_name, resumed=bool(already_done)
            )
            self.closest_list_path = self._write_closest_list(
                playlist_folder_path, playlist_display_name
            )
            closest = len(self._closest_titles)
            to_check = f"{closest} closest result{'s' if closest != 1 else ''} to check"
            lists = [
                f'"{name}"'
                for name, written in (
                    (FAILED_LIST_FILENAME, self.failed_list_path),
                    (CLOSEST_LIST_FILENAME, closest and self.closest_list_path),
                )
                if written
            ]
            where = f", listed in {' and '.join(lists)} in the playlist folder" if lists else ""
            if closest:
                log.info("closest results: %s", " | ".join(self._closest_titles))
            if self._failed_tracks:
                log.info("scrape done: %d ok, %d failed", ok, len(self._failed_tracks))
                log.info("failed tracks: %s", " | ".join(self._failed_tracks))
                failed = len(self._failed_tracks)
                message = f"Done! {failed} track{'s' if failed != 1 else ''} failed"
                if closest:
                    message += f" and {to_check}"
                # the reason and what to do replace the file names: the window has room for one
                if self._refused * 10 >= self._total_tracks and self._block_notice:
                    message += f". {self._block_notice}"
                else:
                    message += where or f". {self._failure_notes[-1][3]}"
            else:
                log.info("scrape done: %d ok, 0 failed", self._total_tracks)
                message = "Done!" if self.short_listing else "Download Complete!"
                if not futures and not already_done and not self.short_listing:
                    message = f"No songs found in this {content_type}"
                if closest:
                    message += f" {to_check}{where}"
                elif other_format:
                    message += f" {other_format}"
            if self.short_listing:
                message += f"{'' if message.endswith(('!', '.')) else '.'} {self.short_listing}"
            self.PlaylistCompleted.emit(message)

    def scrape_track(self, spotify_track_link, music_folder):
        """Download a single track from Spotify."""
        url_type, track_id = detect_spotify_url_type(spotify_track_link)
        if url_type != "track":
            raise ValueError("Expected a track URL")

        try:
            spotify_api = self.ensure_spotifydown_api()
        except SpotifyDownAPIError as exc:
            raise RuntimeError(str(exc)) from exc

        track = spotify_api.get_track(track_id)
        log.info(
            "single-track scrape: %r by %r id=%s fmt=%s/%s",
            track.title,
            track.artists,
            track_id,
            self.audio_format,
            self.audio_quality,
        )
        self.song_Album.emit("Single Track Download")

        if not os.path.exists(music_folder):
            os.makedirs(music_folder)
        # no lock on this folder: another song may be in the making right now
        _clear_work_folders(music_folder, older_than_s=24 * 3600)

        self.Resetprogress_signal.emit(0)

        track_title = track.title
        artists = track.artists
        sanitized_title = self.sanitize_text(track_title)
        sanitized_artists = self.sanitize_text(artists)
        filename = self._compose_filename(sanitized_title, sanitized_artists)
        filepath = _song_path(music_folder, filename)
        if self.title_only:
            # two songs can share a title; the record says whose file this is
            self._load_manifest(music_folder)
            if self._file_belongs_to_other(filepath, track_id):
                filename = self._compose_filename(
                    sanitized_title, sanitized_artists, disambig=track_id
                )
                filepath = _song_path(music_folder, filename)

        album_name = track.album or ""
        release_date = track.release_date or ""
        cover_url = self._cover_for(getattr(track, "cover_sizes", None), track.cover_url)

        song_meta = {
            "title": track_title,
            "artists": artists,
            "album": album_name,
            "releaseDate": release_date,
            "cover": cover_url or "",
            "file": filepath,
            "trackNumber": 1,
            "wantLyrics": self.fetch_lyrics,
        }

        self.song_meta.emit(dict(song_meta))

        if os.path.exists(filepath) and not cut_off(filepath):
            self._record_in_manifest(track_id, filepath)
            self.add_song_meta.emit(song_meta)
            self.increment_counter()
            self.PlaylistCompleted.emit("Track already exists!")
            return

        # Download via YouTube search
        search_query = f"ytsearch1:{track_title} {artists} audio"
        expected_dur = (track.duration_ms / 1000) if track.duration_ms else None
        try:
            final_path = self.download_track_audio(
                search_query,
                filepath,
                expected_duration_s=expected_dur,
                expected_title=track_title,
                expected_artists=artists,
            )
        except Exception as error_status:
            error_msg = self._get_user_friendly_error(error_status, track_title)
            log.error("single-track download failed: '%s'", track_title, exc_info=True)
            # record it: the CLI derives its failure count and exit code from
            # this list, and a silent single-track failure exited 0 with no file
            self._record_failure(track, error_msg)
            self.error_signal.emit(error_msg)  # the cli has no closing line to read it from
            self.PlaylistCompleted.emit(self._block_notice or error_msg)
            return

        if not final_path or not os.path.exists(final_path):
            log.warning("single-track produced no audio file: '%s'", track_title)
            self._record_failure(track, "no confident match on YouTube, or the upload was blocked")
            self.PlaylistCompleted.emit("Download failed - no audio file produced")
            return

        closest = self._take_closest_pick(track, expected_dur)
        self._record_in_manifest(track_id, final_path)
        song_meta["file"] = final_path
        self.add_song_meta.emit(song_meta)
        self.increment_counter()
        self.dlprogress_signal.emit(100)
        if closest:
            self.PlaylistCompleted.emit(
                "Download Complete! Saved from the closest result, not a confident match: "
                "play it to check it is the right song"
            )
        else:
            self.PlaylistCompleted.emit("Download Complete!")

    def increment_counter(self):
        with self._counter_lock:
            self.counter += 1
            current = self.counter
        self.count_updated.emit(current)  # Emit the signal with the updated count


# Scraper Thread
class ScraperThread(QThread):
    progress_update = pyqtSignal(str)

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
        self.scraper = MusicScraper(cancel_event=self._cancel_event, **scraper_opts)

    def request_cancel(self):
        """Request cancellation of the download."""
        self._cancel_event.set()

    def run(self):
        self.progress_update.emit("Scraping started...")
        try:
            # Detect URL type and handle accordingly
            url_type, _ = detect_spotify_url_type(self.spotify_link)
            if url_type == "track":
                self.scraper.scrape_track(self.spotify_link, self.music_folder)
            else:
                self.scraper.scrape_playlist(self.spotify_link, self.music_folder)
        except Exception as e:
            log.exception("scrape failed for %s", self.spotify_link)
            self.progress_update.emit(f"{e}")


def _fetch_cover_bytes(url: str) -> bytes | None:
    """Download cover image bytes, returning None on any failure."""
    if not url:
        return None
    try:
        resp = requests.get(url, timeout=15)
        if resp.status_code == 200 and resp.content:
            return resp.content
    except (requests.RequestException, OSError) as exc:
        log.debug("cover fetch failed: %s", exc)
    return None


def _detect_image_mime(data: bytes) -> str:
    """Return the MIME string for image bytes, sniffed from magic numbers.

    Spotify currently serves JPEG covers; this function exists so a future
    switch to PNG (or a mid-flight content-type change) doesn't silently
    produce broken cover-art frames mis-tagged as JPEG.

    ref: JPEG magic ff d8 ff (any JFIF/Exif variant), per ISO/IEC 10918-1
    ref: PNG signature 89 50 4e 47 0d 0a 1a 0a, per W3C PNG spec section 5.2
    """
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    return "image/jpeg"  # safe default; Spotify has served JPEG since 2015


def _write_metadata_mp3(filename: str, tags: dict, cover_bytes: bytes | None) -> None:
    """Write ID3 tags + embedded cover art to an MP3.

    Tags and the APIC cover frame are written as ID3v2.3 with UTF-16 text
    encoding instead of mutagen's v2.4 / UTF-8 default. v2.3 + UTF-16 is the
    lowest common denominator that's understood by older iTunes, Windows
    Media Player, most car head-units, and stock Android players, none of
    which read v2.4 APIC frames reliably (closes #46).

    ref: ID3v2.3 spec section 3.3 (only encoding values $00 ISO-8859-1
         and $01 Unicode UTF-16+BOM are defined) https://id3.org/id3v2.3.0
    ref: ID3v2.4 spec adds $02 UTF-16BE and $03 UTF-8 (which is what
         mutagen writes by default) https://id3.org/id3v2.4.0-frames
    ref: mutagen `update_to_v23()` downgrades any UTF-8 frames to UTF-16
         before saving as v2.3 https://mutagen.readthedocs.io/en/latest/api/id3.html
    """
    audio = EasyID3(filename)
    audio["title"] = tags.get("title", "")
    audio["artist"] = tags.get("artists", "")
    audio["album"] = tags.get("album", "")
    if tags.get("albumArtist"):
        audio["albumartist"] = tags["albumArtist"]
    audio["date"] = tags.get("releaseDate", "")
    track_num = tags.get("trackNumber") or 0
    if track_num:
        audio["tracknumber"] = str(track_num)
    # EasyID3.save() defaults to v2.4 + UTF-8. Passing v2_version=3 tells
    # mutagen to downgrade text frames to a v2.3-allowed encoding (UTF-16
    # with BOM for non-ASCII, Latin-1 for ASCII) before writing.
    audio.save(v2_version=3)
    lyrics = tags.get("lyrics")
    if cover_bytes or lyrics:
        id3 = ID3(filename)
        if cover_bytes:
            mime = _detect_image_mime(cover_bytes)
            # encoding=1 (UTF-16+BOM) is the only Unicode encoding v2.3 defines.
            # type=3 is "Cover (front)" per the v2.3 APIC enum.
            id3.add(APIC(encoding=1, mime=mime, type=3, desc="Cover", data=cover_bytes))
        if lyrics:
            # USLT is unique per (lang, desc); clear first so a re-tag replaces our text.
            # ref: ID3v2.3 section 4.9 https://id3.org/id3v2.3.0
            id3.delall("USLT")
            id3.add(USLT(encoding=1, lang="XXX", desc="", text=lyrics))
        id3.update_to_v23()
        id3.save(v2_version=3)


def _write_metadata_m4a(filename: str, tags: dict, cover_bytes: bytes | None) -> None:
    """Write iTunes atom tags + embedded cover art to an M4A/MP4.

    iTunes atoms (`covr`, `\xa9nam`, etc.) are a stable, version-less spec
    used by every MP4-aware player. The only knob worth getting right is
    the cover-art image format, which we sniff so a future PNG cover from
    Spotify doesn't get mis-tagged as JPEG.

    ref: mutagen MP4Tags atom keys (`\xa9nam`/`\xa9ART`/`\xa9alb`/`aART`/`\xa9day`/
         `trkn`/`covr`) and MP4Cover.FORMAT_JPEG/PNG, which is the spec we
         write against https://mutagen.readthedocs.io/en/latest/api/mp4.html
    """
    from mutagen.mp4 import MP4, MP4Cover

    audio = MP4(filename)
    audio["\xa9nam"] = tags.get("title", "")
    audio["\xa9ART"] = tags.get("artists", "")
    audio["\xa9alb"] = tags.get("album", "")
    if tags.get("albumArtist"):
        audio["aART"] = tags["albumArtist"]
    date = tags.get("releaseDate", "")
    if date:
        audio["\xa9day"] = date
    track_num = tags.get("trackNumber") or 0
    if track_num:
        audio["trkn"] = [(int(track_num), 0)]
    if cover_bytes:
        mime = _detect_image_mime(cover_bytes)
        fmt = MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG
        audio["covr"] = [MP4Cover(cover_bytes, imageformat=fmt)]
    if tags.get("lyrics"):
        audio["\xa9lyr"] = tags["lyrics"]
    audio.save()


def _write_metadata_flac(filename: str, tags: dict, cover_bytes: bytes | None) -> None:
    """Write Vorbis comments + embedded cover art to a FLAC.

    FLAC's Picture block carries an explicit MIME string, so we sniff the
    image type and pass it through. Vorbis comments are always UTF-8 and
    universally supported, so nothing else is version-sensitive here.

    ref: FLAC METADATA_BLOCK_PICTURE format spec
         https://xiph.org/flac/format.html#metadata_block_picture
    """
    from mutagen.flac import FLAC, Picture

    audio = FLAC(filename)
    audio["title"] = tags.get("title", "")
    audio["artist"] = tags.get("artists", "")
    audio["album"] = tags.get("album", "")
    if tags.get("albumArtist"):
        audio["albumartist"] = tags["albumArtist"]
    date = tags.get("releaseDate", "")
    if date:
        audio["date"] = date
    track_num = tags.get("trackNumber") or 0
    if track_num:
        audio["tracknumber"] = str(track_num)
    if cover_bytes:
        # add_picture() appends; clear first so a re-tag doesn't stack duplicate covers
        audio.clear_pictures()
        pic = Picture()
        pic.type = 3  # Front cover
        pic.mime = _detect_image_mime(cover_bytes)
        pic.desc = "Cover"
        pic.data = cover_bytes
        audio.add_picture(pic)
    if tags.get("lyrics"):
        audio["lyrics"] = tags["lyrics"]
    audio.save()


def _write_metadata_opus(filename: str, tags: dict, cover_bytes: bytes | None) -> None:
    """Write Vorbis comments + embedded cover art to an Ogg Opus file.

    Ogg has no picture block of its own: the cover is a base64 FLAC picture
    block inside a METADATA_BLOCK_PICTURE comment.

    ref: https://wiki.xiph.org/VorbisComment#METADATA_BLOCK_PICTURE
    ref: opus comment header, RFC 7845 section 5.2
    """
    import base64

    from mutagen.flac import Picture
    from mutagen.oggopus import OggOpus

    audio = OggOpus(filename)
    audio["title"] = tags.get("title", "")
    audio["artist"] = tags.get("artists", "")
    audio["album"] = tags.get("album", "")
    if tags.get("albumArtist"):
        audio["albumartist"] = tags["albumArtist"]
    date = tags.get("releaseDate", "")
    if date:
        audio["date"] = date
    track_num = tags.get("trackNumber") or 0
    if track_num:
        audio["tracknumber"] = str(track_num)
    if cover_bytes:
        pic = Picture()
        pic.type = 3  # Front cover
        pic.mime = _detect_image_mime(cover_bytes)
        pic.desc = "Cover"
        pic.data = cover_bytes
        audio["metadata_block_picture"] = [base64.b64encode(pic.write()).decode("ascii")]
    if tags.get("lyrics"):
        audio["lyrics"] = tags["lyrics"]
    audio.save()


def _write_metadata_wav(filename: str, tags: dict, cover_bytes: bytes | None) -> None:
    """Write ID3v2.3 tags + cover art into a WAV file's "id3 " chunk.

    RIFF readers skip chunks they don't know, so the audio plays everywhere;
    players that read tags from wav at all read this chunk. v2.3 and UTF-16
    for the same reason as mp3.

    ref: https://mutagen.readthedocs.io/en/latest/api/wave.html
    """
    from mutagen.id3 import TALB, TDRC, TIT2, TPE1, TPE2, TRCK
    from mutagen.wave import WAVE

    audio = WAVE(filename)
    if audio.tags is None:
        audio.add_tags()
    id3 = audio.tags
    id3.setall("TIT2", [TIT2(encoding=1, text=tags.get("title", ""))])
    id3.setall("TPE1", [TPE1(encoding=1, text=tags.get("artists", ""))])
    id3.setall("TALB", [TALB(encoding=1, text=tags.get("album", ""))])
    if tags.get("albumArtist"):
        id3.setall("TPE2", [TPE2(encoding=1, text=tags["albumArtist"])])
    if tags.get("releaseDate"):
        id3.setall("TDRC", [TDRC(encoding=1, text=tags["releaseDate"])])
    track_num = tags.get("trackNumber") or 0
    if track_num:
        id3.setall("TRCK", [TRCK(encoding=1, text=str(track_num))])
    if cover_bytes:
        mime = _detect_image_mime(cover_bytes)
        id3.setall("APIC", [APIC(encoding=1, mime=mime, type=3, desc="Cover", data=cover_bytes)])
    if tags.get("lyrics"):
        id3.setall("USLT", [USLT(encoding=1, lang="XXX", desc="", text=tags["lyrics"])])
    id3.update_to_v23()
    audio.save(v2_version=3)


_METADATA_WRITERS = {
    ".mp3": _write_metadata_mp3,
    ".m4a": _write_metadata_m4a,
    ".flac": _write_metadata_flac,
    ".opus": _write_metadata_opus,
    ".wav": _write_metadata_wav,
}


def has_tags(path: str) -> bool:
    """Whether a song carries a title. One that can't be read is left alone, so it counts."""
    from mutagen import File

    try:
        return bool({"TIT2", "\xa9nam", "title"} & set((File(path).tags or {}).keys()))
    except Exception:
        return True


class WritingMetaTagsThread(QThread):
    tags_success = pyqtSignal(str)
    # a song that is twice in a playlist has two of these, and two writers ruin the file
    _one_writer = threading.Lock()

    def __init__(self, tags, filename):
        super().__init__()
        self.tags = tags
        self.filename = filename

    def run(self):
        """Write tags + cover art synchronously, dispatching on file extension.

        Each container uses a different tag system: ID3 for mp3 and wav,
        iTunes atoms for m4a, Vorbis comments for flac and opus.
        """
        try:
            log.info("writing tags: %s", self.filename)
            ext = os.path.splitext(self.filename)[1].lower()
            writer = _METADATA_WRITERS.get(ext)
            if writer is None:
                self.tags_success.emit("Tags skipped (unsupported container)")
                return

            cover_bytes = _fetch_cover_bytes(self.tags.get("cover", ""))
            tags = dict(self.tags)
            if tags.get("wantLyrics"):
                # opt-in lookup; None (not found / offline) just leaves the file without lyrics
                tags["lyrics"] = fetch_lyrics(
                    tags.get("title", ""), tags.get("artists", ""), app_version=__version__
                )
                log.info("lyrics %s: %s", "found" if tags["lyrics"] else "not found", self.filename)
            with self._one_writer:
                writer(self.filename, tags, cover_bytes)
            self.tags_success.emit("Tags added successfully")
        except Exception:
            log.error("tag write failed: %s", self.filename, exc_info=True)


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


class SettingsDialog(QDialog):
    """Download folder + audio format + quality in one dialog."""

    def __init__(self, parent, config: dict):
        super().__init__(parent)
        self.setWindowTitle("Sunnify Settings")
        self.setModal(True)
        # min width so long macOS paths fit; height is sized at the end once hints exist
        self.setMinimumWidth(560)
        self._config = dict(config)

        from PyQt6.QtWidgets import QLabel, QLineEdit

        # Read-only QLineEdit: long paths scroll instead of truncating;
        # tooltip carries the full value.
        self._folder_label = QLineEdit(self._config.get("download_path") or "(not set)")
        self._folder_label.setReadOnly(True)
        self._folder_label.setFrame(False)
        self._folder_label.setCursorPosition(0)
        self._folder_label.setToolTip(self._folder_label.text())
        self._folder_label.setStyleSheet("QLineEdit { background: transparent; padding: 0; }")
        browse = QPushButton("Choose folder")
        browse.clicked.connect(self._choose_folder)

        folder_row = QHBoxLayout()
        folder_row.addWidget(self._folder_label, 1)
        folder_row.addWidget(browse)

        self._format_cb = WheelSafeComboBox()
        for key in SUPPORTED_FORMATS:
            self._format_cb.addItem(key)
        self._format_cb.setCurrentText(self._config.get("format", "mp3"))
        self._format_cb.currentTextChanged.connect(self._on_format_change)

        self._quality_cb = WheelSafeComboBox()
        for q in SUPPORTED_QUALITIES:
            self._quality_cb.addItem(f"{q} kbps")
        current_q = self._config.get("quality", "192")
        self._quality_cb.setCurrentText(f"{current_q} kbps")

        self._include_track_number_cb = QCheckBox()
        self._include_track_number_cb.setChecked(self._config.get("include_track_number", False))

        # the three naming shapes are mutually exclusive, so they present as
        # one pick-one control; underneath they map to the artist_first and
        # title_only config booleans the engine and CLI flags already use
        self._filename_style_cb = WheelSafeComboBox()
        self._filename_style_cb.addItems(["Song - Artist", "Artist - Song", "Song only"])
        if self._config.get("title_only", False):
            self._filename_style_cb.setCurrentText("Song only")
        elif self._config.get("artist_first", False):
            self._filename_style_cb.setCurrentText("Artist - Song")

        self._filename_preview = QLabel()
        self._filename_preview.setStyleSheet("font-weight: 600;")
        self._format_cb.currentTextChanged.connect(self._update_filename_preview)
        self._include_track_number_cb.toggled.connect(self._update_filename_preview)
        self._filename_style_cb.currentTextChanged.connect(self._update_filename_preview)

        # display text <-> stored value; stored value is what ffmpeg -ar gets
        self._sample_rate_labels = {
            "auto": "auto (keep source)",
            "44100": "44.1 kHz",
            "48000": "48 kHz",
        }
        self._sample_rate_cb = WheelSafeComboBox()
        for value in SUPPORTED_SAMPLE_RATES:
            self._sample_rate_cb.addItem(self._sample_rate_labels[value])
        current_sr = self._config.get("sample_rate", "auto")
        if current_sr not in SUPPORTED_SAMPLE_RATES:
            current_sr = "auto"
        self._sample_rate_cb.setCurrentText(self._sample_rate_labels[current_sr])

        self._loose_match_cb = QCheckBox()
        self._loose_match_cb.setChecked(self._config.get("loose_match", False))

        self._cover_size_labels = {"640": "640 px (sharpest)", "300": "300 px (older players)"}
        self._cover_size_cb = WheelSafeComboBox()
        for value in SUPPORTED_COVER_SIZES:
            self._cover_size_cb.addItem(self._cover_size_labels[value])
        current_cover = self._config.get("cover_size", "640")
        if current_cover not in SUPPORTED_COVER_SIZES:
            current_cover = "640"
        self._cover_size_cb.setCurrentText(self._cover_size_labels[current_cover])

        self._lyrics_cb = QCheckBox()
        self._lyrics_cb.setChecked(self._config.get("lyrics", False))

        self._ui_scale_labels = {value: f"{value}%" for value in SUPPORTED_UI_SCALES}
        self._ui_scale_cb = WheelSafeComboBox()
        for value in SUPPORTED_UI_SCALES:
            self._ui_scale_cb.addItem(self._ui_scale_labels[value])
        current_scale = self._config.get("ui_scale", "100")
        if current_scale not in SUPPORTED_UI_SCALES:
            current_scale = "100"
        self._ui_scale_cb.setCurrentText(self._ui_scale_labels[current_scale])
        self._disable_scales_larger_than_screen()

        # initial enable/disable sync needs every dependent combo to exist
        self._on_format_change(self._format_cb.currentText())
        self._update_filename_preview()

        # Each setting owns its height as a QFrame+QVBoxLayout block:
        # QFormLayout computes row height from the label column and clips
        # word-wrapped hints, this lets every hint take the lines it needs.
        from PyQt6.QtGui import QFontMetrics, QPalette
        from PyQt6.QtWidgets import QFrame, QSizePolicy

        # one list so the label column is measured from the longest label, not a magic width
        _settings = [
            (
                "Download folder:",
                folder_row,
                "Each playlist or album becomes its own folder inside this directory.",
            ),
            (
                "Window size:",
                self._ui_scale_cb,
                "Scales the whole window, text and buttons included, on top of your "
                "system's display scaling. Sizes that would not fit this screen are "
                "greyed out. Takes effect when Sunnify next opens.",
            ),
            (
                "Audio format:",
                self._format_cb,
                "mp3 plays everywhere. m4a is smaller at the same quality. "
                "flac and wav keep the source audio with nothing further lost (much larger files).",
            ),
            (
                "Audio quality:",
                self._quality_cb,
                "Applies to mp3, m4a and opus. The source is YouTube's ~128 kbps audio, "
                "so higher settings lose less of it but can't add to it.",
            ),
            (
                "Track number in filename:",
                self._include_track_number_cb,
                'Off → "Song - Artist.mp3".   On → "01. Song - Artist.mp3".   '
                "Files sort in playlist order in your file manager.",
            ),
            (
                "Filename style:",
                self._filename_style_cb,
                '"Song only" keeps the artist out of the filename; every tag '
                "(artist, album, art) is still written, and two different songs "
                "with the same title get a short id suffix instead of "
                "overwriting each other. Applies to new downloads; files "
                "already on disk keep their names.",
            ),
            (
                "Filename preview:",
                self._filename_preview,
                "",
            ),
            (
                "Sample rate:",
                self._sample_rate_cb,
                "auto keeps the source rate (48 or 44.1 kHz). "
                "44.1 kHz matches CDs and older players. "
                "Applies to mp3, flac and wav; opus and m4a keep their source rate.",
            ),
            (
                "Use closest result if no match:",
                self._loose_match_cb,
                "Off (default): skips a track rather than risk the wrong audio. "
                "On: falls back to the closest result by length, which recovers "
                "songs whose YouTube title is in another script (Greek, Cyrillic, "
                "Korean) but may let an occasional cover or remix slip through.",
            ),
            (
                "Cover art size:",
                self._cover_size_cb,
                "640 px looks sharpest on phones and computers. Choose 300 px if an "
                "older MP3 player, Walkman or car stereo shows no cover art. "
                "Applies to new downloads.",
            ),
            (
                "Embed lyrics:",
                self._lyrics_cb,
                "Off (default). On: looks up each song's lyrics on lrclib.net and "
                "writes them into the file's tags. The artist and title are sent to "
                "that service. Songs without a confident match stay without lyrics. "
                "Needs 'Add Meta Tags' to be on.",
            ),
        ]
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
        open_logs.setToolTip(log_file_path())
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

    def _open_logs(self):
        """Reveal the log folder in the OS file manager."""
        from PyQt6.QtCore import QUrl
        from PyQt6.QtGui import QDesktopServices

        log_dir = _log_dir()
        with contextlib.suppress(OSError):
            os.makedirs(log_dir, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(log_dir))

    def _choose_folder(self):
        start = (
            self._folder_label.text()
            if os.path.isdir(self._folder_label.text())
            else os.path.expanduser("~")
        )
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
            self._folder_label.setText(chosen)
            self._folder_label.setCursorPosition(0)
            self._folder_label.setToolTip(chosen)

    def _on_format_change(self, fmt: str) -> None:
        """Lossless formats (flac/wav) ignore the bitrate selector. The
        sample-rate selector only applies to formats that always transcode
        (mp3/flac/wav): opus is 48 kHz-only and m4a may stream-copy."""
        is_lossy = SUPPORTED_FORMATS.get(fmt, {}).get("lossy", True)
        self._quality_cb.setEnabled(is_lossy)
        self._sample_rate_cb.setEnabled(fmt in ("mp3", "flac", "wav"))

    def _disable_scales_larger_than_screen(self) -> None:
        """Grey out sizes at which the window would not fit this screen.

        The window is WINDOW_W x WINDOW_H at the factor in effect now, so a
        candidate size changes it in proportion to that factor."""
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        current = _current_ui_factor()
        model = self._ui_scale_cb.model()
        for i, value in enumerate(SUPPORTED_UI_SCALES):
            factor = int(value) / 100 / current
            fits = WINDOW_W * factor <= avail.width() and WINDOW_H * factor <= avail.height()
            model.item(i).setEnabled(fits)

    def _update_filename_preview(self) -> None:
        style = self._filename_style_cb.currentText()
        stem = "Song" if style == "Song only" else style
        prefix = "01. " if self._include_track_number_cb.isChecked() else ""
        ext = SUPPORTED_FORMATS[self._format_cb.currentText()]["ext"]
        self._filename_preview.setText(f"{prefix}{stem}.{ext}")

    def result_config(self) -> dict:
        self._config["download_path"] = self._folder_label.text()
        self._config["format"] = self._format_cb.currentText()
        self._config["quality"] = self._quality_cb.currentText().split()[0]
        self._config["include_track_number"] = self._include_track_number_cb.isChecked()
        style = self._filename_style_cb.currentText()
        self._config["title_only"] = style == "Song only"
        if style == "Song only":
            # keep the stored order preference so switching back remembers it
            self._config.setdefault("artist_first", False)
        else:
            self._config["artist_first"] = style == "Artist - Song"
        label_to_value = {v: k for k, v in self._sample_rate_labels.items()}
        self._config["sample_rate"] = label_to_value.get(self._sample_rate_cb.currentText(), "auto")
        self._config["loose_match"] = self._loose_match_cb.isChecked()
        cover_label_to_value = {v: k for k, v in self._cover_size_labels.items()}
        self._config["cover_size"] = cover_label_to_value.get(
            self._cover_size_cb.currentText(), "640"
        )
        self._config["lyrics"] = self._lyrics_cb.isChecked()
        scale_label_to_value = {v: k for k, v in self._ui_scale_labels.items()}
        self._config["ui_scale"] = scale_label_to_value.get(self._ui_scale_cb.currentText(), "100")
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

        self._url = f"https://github.com/{GITHUB_REPO}"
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
        self._update_thread = UpdateCheckThread(__version__)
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
        log.info("update available: %s -> %s; showing notifier", __version__, latest)
        UpdateNotifier(self, __version__, latest, url).exec()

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
        with contextlib.suppress(OSError, ValueError), open(_config_path(), "rb") as f:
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
        self._config = load_config()
        self.download_path = self._config.get("download_path") or self._get_default_download_path()
        self._download_path_set = bool(self._config.get("download_path"))

    def _save_config(self, **changes):
        """Save these settings and leave the others as the file has them now."""
        self._read_config()
        self._config.update(changes)
        if changes.get("download_path"):
            self.download_path = changes["download_path"]
            self._download_path_set = True
        save_config(self._config)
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
            chosen = {s.key: s.coerce(new.get(s.key, s.default)) for s in SETTINGS}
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

        links = self.PlaylistLink.text().split()
        if not links:
            self.statusMsg.setText("Please enter a Spotify URL")
            return

        if not get_ffmpeg_path():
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
        problem = cookies_problem(os.path.expanduser(cookies)) if cookies else None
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
        bad = []
        for link in links:
            try:
                url_type, item_id = detect_spotify_url_type(link)
            except ValueError:
                url_type, item_id = "unknown", None
            if url_type == "unknown" or not item_id:
                bad.append(link)
        return bad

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
            url_type, _ = detect_spotify_url_type(spotify_url)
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
                **scraper_kwargs_from(self._config),
            )
            self.scraper_thread.progress_update.connect(self.update_progress)
            self.scraper_thread.finished.connect(self.thread_finished)
            self.scraper_thread.scraper.song_Album.connect(self.update_AlbumName)
            self.scraper_thread.scraper.song_meta.connect(self.update_song_META)
            self.scraper_thread.scraper.add_song_meta.connect(self.add_song_META)
            self.scraper_thread.scraper.dlprogress_signal.connect(self.update_song_progress)
            self.scraper_thread.scraper.Resetprogress_signal.connect(self.Reset_song_progress)
            self.scraper_thread.scraper.PlaylistCompleted.connect(self._settle_status)
            self.scraper_thread.scraper.error_signal.connect(self.update_progress)
            self.scraper_thread.scraper.status_signal.connect(self.update_progress)

            # Connect the count_updated signal to the update_counter slot
            self.scraper_thread.scraper.count_updated.connect(self.update_counter)
            # after update_counter so the label reads "1" before the prompt opens
            self.scraper_thread.scraper.count_updated.connect(self._maybe_show_star_prompt)

            self.scraper_thread.start()
            self._update_queue_hint()

        except ValueError as e:
            self.statusMsg.setText(str(e))
            self._is_downloading = False
            self.DownloadBtn.setText("Download")

    def _stop_download(self):
        """Stop the current download gracefully using cooperative cancellation."""
        dropped = len(self._queue)
        self._queue.clear()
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
        kind, item_id = detect_spotify_url_type(self._current_link)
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
    # including a bare double-click - is the GUI, byte-identical to before. The
    # alias makes the frozen binary's __main__ and `import Spotify_Downloader`
    # the same module.
    _cli_commands = ("download", "info", "status", "config", "doctor", "help")
    _arg1 = sys.argv[1] if len(sys.argv) > 1 else ""
    _flag_first = _arg1.startswith("-") and any(a in _cli_commands for a in sys.argv[2:])
    if _arg1 in (*_cli_commands, "--version", "-V", "--help", "-h") or _flag_first:
        sys.modules.setdefault("Spotify_Downloader", sys.modules[__name__])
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
        setup_logging()

    # sigint/sigterm: log WHICH signal killed us, then re-raise under
    # SIG_DFL. A default-action signal skips atexit and every hook (why
    # signal deaths never left a log line); this keeps instant-kill
    # semantics with no event-loop dependence, plus one forensic line.
    def _fatal_signal(sig, _frame):
        with contextlib.suppress(Exception):
            log.info("terminated by signal %s (ctrl+c or external)", signal.Signals(sig).name)
            logging.shutdown()
        _drop_cookie_copies()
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
        apply_ui_scale(load_config().get("ui_scale", "100"))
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
