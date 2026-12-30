"""The engine as the Android app sees it: plain calls in, JSON strings out.

Nothing in here is Android's own, so the normal test suite runs all of it. The app calls
start() once per process before anything else, and never from its main thread.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading

import spotifydown_api

engine = None  # sunnify_engine, imported once its folders are known

_TOOLS = ("ffmpeg", "ffprobe", "qjs")
_tools_folder = ""
_cookies = ""
_current = None
_saving = threading.Lock()  # settings are read, changed and written back from several threads


def start(files_dir: str, cache_dir: str, native_dir: str) -> None:
    global engine, _tools_folder, _cookies
    # not in the cache, which android and the user may empty in the middle of a run
    temp = os.path.join(files_dir, "tmp")
    # a killed run leaves cookie copies here
    shutil.rmtree(temp, ignore_errors=True)
    os.makedirs(temp)
    tempfile.tempdir = None
    _cookies = os.path.join(files_dir, "cookies.txt")
    _tools_folder = os.path.join(files_dir, "bin")
    _link_tools(native_dir)
    path = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p and p != _tools_folder]
    os.environ.update(
        HOME=files_dir,
        TMPDIR=temp,
        XDG_CACHE_HOME=cache_dir,
        XDG_CONFIG_HOME=os.path.join(files_dir, "config"),
        XDG_STATE_HOME=os.path.join(files_dir, "state"),
        PATH=os.pathsep.join([_tools_folder, *path]),
    )
    import sunnify_engine

    # one run at a time needs no lock, and android may never allow one where it remembers another
    sunnify_engine.folder_lock = contextlib.nullcontext
    signal.signal(signal.SIGINT, _card_removed)
    with contextlib.suppress(OSError):  # a full phone still gets to see its settings
        sunnify_engine.setup_logging()
    engine = sunnify_engine
    _ask_again_for_covers()
    # android brings the settings back after a reinstall, and this file it never gets to see
    if _config()["cookies_file"] and not os.path.exists(_cookies):
        set_value("cookies_file", "")


def _ask_again_for_covers() -> None:
    """A song that lands as the network goes gets no cover, and with a title it counts as done.
    Until the cover is there it counts as untagged, and the next run adds what is missing."""
    fetch, write, tagged = engine._fetch_cover_bytes, engine.write_tags, engine.has_tags
    bare, last = set(), threading.local()

    def fetch_cover(url):
        cover = fetch(url)
        last.missed = bool(url) and not cover
        return cover

    def write_tags(meta, path):
        last.missed = False
        words = write(meta, path)
        (bare.add if last.missed else bare.discard)(path)
        return words

    engine._fetch_cover_bytes = fetch_cover
    engine.write_tags = write_tags
    engine.has_tags = lambda path: path not in bare and tagged(path)


def _link_tools(native_dir: str) -> None:
    """Give the programs their real names: Android only installs files called lib*.so, and
    only runs them from there. The folder changes with every update of the app."""
    os.makedirs(_tools_folder, exist_ok=True)
    for name in _TOOLS:
        link = os.path.join(_tools_folder, name)
        with contextlib.suppress(FileNotFoundError):
            os.remove(link)
        os.symlink(os.path.join(native_dir, f"lib{name}.so"), link)


def note(words: str, broke: bool = False) -> None:
    """What only the app knows, for the log people share."""
    (engine.log.error if broke else engine.log.info)(words)


def versions() -> str:
    import yt_dlp

    found = {
        "Sunnify": engine.__version__,
        "yt-dlp": yt_dlp.version.__version__,
        "Python": sys.version.split()[0],
    }
    for name, args, pattern in (
        ("FFmpeg", ["ffmpeg", "-version"], r"version (\S+)"),
        ("QuickJS", ["qjs", "--help"], r"version (\S+)"),
    ):
        with contextlib.suppress(OSError, subprocess.SubprocessError, AttributeError):
            told = subprocess.run(args, capture_output=True, text=True, timeout=20)
            found[name] = re.search(pattern, told.stdout + told.stderr).group(1)
    return json.dumps(found)


def _config() -> dict:
    return engine.load_config()


# the size of a window that does not exist here
_DESKTOP_ONLY = {"ui_scale"}


def form() -> str:
    """The settings screen: the engine's own rows, with every value as text."""
    values = {key: _as_text(value) for key, value in engine.form_values(_config()).items()}
    rows = [row for row in engine.settings_form() if row["key"] not in _DESKTOP_ONLY]
    return json.dumps({"rows": rows, "values": values})


def _as_text(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return value or ""


def set_value(key: str, value: str) -> str:
    """Save one setting; the answer is what the screen shows from now on."""
    with _saving:
        config = _config()
        value = {"true": True, "false": False}.get(value, value or None)
        engine.apply_form_value(config, key, value)
        if not engine.save_config(config):
            raise OSError("The setting could not be saved. The phone may be full.")
    return form()


def use_cookies(picked: str) -> str | None:
    """Keep a copy of a cookies file if YouTube can be asked with it; else say why not."""
    problem = engine.cookies_problem(picked)
    if problem:
        with contextlib.suppress(OSError):
            os.remove(picked)
        return _WORDS.get(problem[0]) or problem[1]
    os.replace(picked, _cookies)
    set_value("cookies_file", _cookies)
    return None


def drop_cookies() -> None:
    set_value("cookies_file", "")
    with contextlib.suppress(OSError):
        os.remove(_cookies)


# the engine's words name the command line or a private folder; a phone has neither
_WORDS = {
    "ffmpeg_missing": "This install of Sunnify is damaged: its audio converter does not start. "
    "Install Sunnify again.",
    "cookies_unusable": "That file has no YouTube cookies Sunnify can read. "
    "Export them from a browser as a Netscape cookies.txt file.",
    "deno_missing": "This install of Sunnify is damaged: the helper YouTube needs with cookies "
    "does not start. Install Sunnify again.",
}


def find_links(text: str) -> str:
    """The Spotify links in what was pasted or shared, each once, and the first word that is not one."""
    links, other = {}, ""
    for word in re.split(r"[\s,;]+", text):
        if found := engine.read_link(word):
            links["https://open.spotify.com/{}/{}".format(*found)] = None
        elif spotifydown_api.is_short_link(word):
            links[word] = None
        else:
            other = other or word[:100]  # it is shown, and any app can share a megabyte
    return json.dumps({"links": list(links), "other": other})


def full_link(link: str) -> str:
    """What a short link stands for, which takes a question to Spotify; other links need none."""
    full = spotifydown_api.full_link(link)
    if not engine.read_link(full):
        raise ValueError("This link leads to no Spotify playlist, album or track")
    return full


def problem(link: str, folder: str) -> str | None:
    """Why this link cannot start, or None. The code tells the app what to offer."""
    found = engine.problem_before_run(link, folder, _config())
    if not found:
        return None
    code, message = found
    return json.dumps({"code": code, "message": _WORDS.get(code) or message})


def locked_out(folder: str) -> bool:
    """Whether songs here belong to an earlier install, which Android keeps from this one.

    It hides them from a listing yet still says they exist, so saved songs are skipped by
    their names, but their records can't be read and nothing can be replaced.
    """
    with contextlib.suppress(OSError):
        for entry in filter(os.DirEntry.is_dir, os.scandir(folder)):
            try:
                open(os.path.join(entry.path, engine.MANIFEST_FILENAME), "rb").close()
            except PermissionError:
                return True
            except OSError:
                continue
    return False


def download(link: str, folder: str, listener) -> None:
    """Run one link to its end. listener.onEvent(name, json) hears the engine's events, and
    track_failed for each song that was not saved, which the engine only lists."""
    global _current
    told = 0
    telling = threading.Lock()

    def on_event(name: str, fields: dict) -> None:
        nonlocal told
        scraper = run.scraper
        if name in ("track_done", "track_skipped"):
            file = os.path.basename(fields["file"]).casefold()
            # a single song has no folder of its own to keep a record in
            closest = scraper._closest_titles if single else file in scraper._closest_records
            fields = {**fields, "closest": bool(closest)}
        elif name == "error":
            words = fields["message"].removeprefix("download run failed: ")
            fields = {**fields, "message": _WORDS.get(fields["code"]) or words}
        listener.onEvent(name, json.dumps(fields))
        with telling:
            missed = scraper._failure_notes[told:]
            told += len(missed)
        for title, artists, _id, reason in missed:
            note = {"title": title, "artists": artists, "reason": reason}
            listener.onEvent("track_failed", json.dumps(note))

    single = engine.read_link(link)[0] == "track"
    run = engine.Download(link, folder, _config(), on_event)
    _current = run
    try:
        run.run()
    except KeyboardInterrupt:
        raise OSError("The SD card was taken out") from None
    finally:
        _current = None


def cancel() -> None:
    run = _current
    if run:
        run.cancel()


def _card_removed(*_) -> None:
    """Android interrupts whoever has files open on a card that is being taken out. Python
    calls this on the thread that called start(), so that is the one to download on."""
    cancel()
    raise KeyboardInterrupt


def check_update() -> str | None:
    found = engine._check_for_update(engine.__version__, asset="Sunnify-Android.apk")
    if not found:
        return None
    version, page, apk = found
    return json.dumps({"version": version, "url": apk, "page": page})


def claim_star() -> bool:
    """True once in the life of an install: the one time the app may ask for a star."""
    with _saving:
        config = _config()
        if config["star_prompt_shown"]:
            return False
        return engine.save_config({**config, "star_prompt_shown": True})
