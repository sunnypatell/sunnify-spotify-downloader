"""Sunnify headless CLI - the GUI's engine with a terminal face.

Same matcher, same naming, same tag writer, same config file as the desktop
app: the CLI constructs the GUI's own MusicScraper and drives it without a
QApplication, so behavior can never drift between the two.

Design contract (stable for scripts and AI agents):
- subcommands: download, info, status, config, doctor
- `--json` emits NDJSON events on stdout for download, one JSON document for
  the others (schema in docs/CLI.md); human output otherwise
- exit codes: 0 success, 1 some tracks failed/stopped/not listed, 2 usage error,
  3 environment/fatal error
- never interactive: no prompts, sane defaults, everything overridable
- defaults come from the GUI's saved settings (config.json), flags override
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import signal
import sys
import threading
import time

import Spotify_Downloader as app
from spotifydown_api import PlaylistClient, ShortListingError, SpotifyEmbedAPI

EXIT_OK = 0
EXIT_PARTIAL = 1
EXIT_USAGE = 2  # argparse's own code for bad usage
EXIT_FATAL = 3

# the linux binary's launcher repeats the terminal's ^C, a few ms later or more on a busy machine
_SAME_PRESS_S = 0.5
_LAUNCHER_REPEATS = sys.platform == "linux" and getattr(sys, "frozen", False)

_COOKIES_DOC = "https://github.com/sunnypatell/sunnify-spotify-downloader/blob/main/docs/CLI.md#youtube-cookies"


def _ensure_windows_console() -> None:
    """Make stdout/stderr usable and utf-8 on Windows, in every launch mode.

    Two Windows-only failure modes, both fatal to a CLI, neither present on
    posix (which this leaves untouched):
    - a /SUBSYSTEM:WINDOWED build has no console when launched bare, so stdio
      is None; the console-subsystem CLI binary avoids this, but the
      AttachConsole path stays as a fallback for the windowed exe.
    - valid streams (a redirected pipe, or the console binary on a western
      locale) sit on a legacy code page (cp1252) that can't encode the CLI's
      ✓/»/→ glyphs, raising UnicodeEncodeError; force utf-8 so output degrades
      to '?' at worst and never crashes.
    refs: https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html ,
    https://peps.python.org/pep-0528/
    """
    if sys.platform != "win32":
        return
    try:
        broken = sys.stdout is None or sys.stdout.fileno() < 0
    except (AttributeError, OSError, ValueError):
        broken = True
    if broken:
        # windowed exe launched bare: no console at all, so stdio is None
        import ctypes

        if ctypes.windll.kernel32.AttachConsole(-1):  # ATTACH_PARENT_PROCESS
            sys.stdout = open("CONOUT$", "w", buffering=1, encoding="utf-8", errors="replace")  # noqa: SIM115
            sys.stderr = open("CONOUT$", "w", buffering=1, encoding="utf-8", errors="replace")  # noqa: SIM115
        else:
            # no console anywhere: keep streams valid so prints never crash
            sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
            sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
        return
    # valid streams but possibly a legacy code page (cp1252): force utf-8 so the
    # unicode glyphs the CLI prints can never raise (real consoles use WriteConsoleW)
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(Exception):
            stream.reconfigure(encoding="utf-8", errors="replace")


def _json(payload, **kwargs) -> str:
    # powershell decodes a program's output with the old oem code page, which garbles utf-8
    return json.dumps(payload, ensure_ascii=sys.platform == "win32", **kwargs)


class _Emitter:
    """Thread-safe progress output: human lines or NDJSON events."""

    def __init__(self, as_json: bool, quiet: bool = False):
        self.as_json = as_json
        self.quiet = quiet
        self._lock = threading.Lock()

    def event(self, name: str, **fields) -> None:
        with self._lock:
            if self.as_json:
                print(_json({"event": name, **fields}), flush=True)
            elif not self.quiet:
                self._human(name, fields)
            elif name == "warning":  # it can be the only reason given for exit code 1
                print(f"  ! {fields['message']}", file=sys.stderr, flush=True)

    def error(self, message: str, code: str = "error", hint: str | None = None) -> None:
        """Typed error envelope: agents branch on `code`, humans read the hint."""
        if self.as_json:
            self.event("error", code=code, message=message, hint=hint)
        else:
            print(f"error: {message}", file=sys.stderr, flush=True)
            if hint:
                print(f"  hint: {hint}", file=sys.stderr, flush=True)

    def _human(self, name: str, f: dict) -> None:
        if name == "run_started":
            print(f"» {f['url']}  ->  {f['folder']}  [{f['format']}]", flush=True)
        elif name == "track_done":
            print(f"  ✓ {os.path.basename(f['file'])}", flush=True)
        elif name == "track_skipped":
            print(f"  = {os.path.basename(f['file'])} (already on disk)", flush=True)
        elif name == "progress":
            print(f"  · {f['message']}", flush=True)
        elif name == "warning":
            print(f"  ! {f['message']}", flush=True)
        elif name == "run_summary":
            print(
                f"done: {f['landed']} landed, {f['skipped']} already present, "
                f"{f['failed']} failed in {f['elapsed_s']}s -> {f['folder']}",
                flush=True,
            )


def _resolve_out_dir(out_arg: str | None, cfg: dict) -> str:
    out = (
        out_arg
        or cfg.get("download_path")
        or os.path.join(os.path.expanduser("~"), "Music", "Sunnify")
    )
    return os.path.abspath(os.path.expanduser(out))


class _RunState:
    """Collects per-track outcomes from the scraper's signals.

    song_meta fires before the exists-check result is acted on, so the
    pre-existing test here (before download starts) cleanly separates
    "skipped, was already on disk" from "landed this run".
    """

    def __init__(self, emitter: _Emitter):
        self.emitter = emitter
        self.landed: list[str] = []
        self.skipped: list[str] = []
        self.resume_skipped = 0
        self._preexisting: set[str] = set()
        self._lock = threading.Lock()

    def on_resume_skipped(self, count: int) -> None:
        self.resume_skipped = int(count)

    def on_song_meta(self, meta: dict) -> None:
        path = meta.get("file", "")
        if path and os.path.exists(path) and not app.cut_off(path):
            with self._lock:
                self._preexisting.add(path)

    def on_add_song_meta(self, meta: dict) -> None:
        path = meta.get("file", "")
        with self._lock:
            pre = path in self._preexisting
        if pre:
            if not app.has_tags(path):
                app.WritingMetaTagsThread(meta, path).run()
            self.skipped.append(path)
            self.emitter.event("track_skipped", title=meta.get("title", ""), file=path)
            return
        # same tag writer the GUI uses, run synchronously (no thread started)
        app.WritingMetaTagsThread(meta, path).run()
        if os.path.exists(path):
            self.landed.append(path)
            self.emitter.event(
                "track_done",
                title=meta.get("title", ""),
                artists=meta.get("artists", ""),
                file=path,
                bytes=os.path.getsize(path),
            )

    def on_status(self, message: str) -> None:
        self.emitter.event("progress", message=str(message))

    def on_error(self, message: str) -> None:
        self.emitter.event("warning", message=str(message))


def _resolve_settings(args, cfg: dict) -> dict:
    """flags > saved config > defaults, driven entirely by the registry."""
    resolved = dict(cfg)
    for s in app.SETTINGS:
        if s.cli_flag is None:
            continue
        flag_value = getattr(args, s.cli_flag.lstrip("-").replace("-", "_"), None)
        if flag_value is not None:
            resolved[s.key] = flag_value
    # an order asked for now beats saved names that have none
    if getattr(args, "artist_first", None) and getattr(args, "title_only", None) is None:
        resolved["title_only"] = False
    resolved["add_meta_tags"] = True
    return resolved


def _build_scraper(args, cfg: dict, cancel_event: threading.Event) -> app.MusicScraper:
    return app.MusicScraper(
        cancel_event=cancel_event, **app.scraper_kwargs_from(_resolve_settings(args, cfg))
    )


def cmd_download(args) -> int:
    cfg = app.load_config()
    out_dir = _resolve_out_dir(args.out, cfg)
    emitter = _Emitter(args.json, args.quiet)

    # explicit flags only: --title-only with a saved artist_first config is
    # an override, not a conflict (the gui can't express the pair at all)
    if getattr(args, "title_only", None) and getattr(args, "artist_first", None):
        emitter.error(
            "--title-only and --artist-first conflict: a title-only filename has no order",
            code="conflicting_flags",
            hint="pass one of the two; either one alone also overrides the other when it is saved",
        )
        return EXIT_USAGE

    try:
        url_type, item_id = app.detect_spotify_url_type(args.url)
    except ValueError:
        url_type, item_id = "unknown", None
    if url_type == "unknown" or not item_id:
        emitter.error(
            f"not a spotify playlist/album/track url: {args.url}",
            code="invalid_url",
            hint="expected https://open.spotify.com/{playlist,album,track}/... or a spotify: uri",
        )
        return EXIT_FATAL
    try:
        os.makedirs(out_dir, exist_ok=True)
    except OSError as exc:
        emitter.error(
            f"cannot create output folder {out_dir}: {exc}",
            code="out_dir_unusable",
            hint="pass a writable folder with --out",
        )
        return EXIT_FATAL
    if not os.access(out_dir, os.W_OK):
        emitter.error(
            f"output folder is not writable: {out_dir}",
            code="out_dir_unusable",
            hint="pass a writable folder with --out",
        )
        return EXIT_FATAL
    if app.get_ffmpeg_path() is None:
        emitter.error(
            "ffmpeg not found",
            code="ffmpeg_missing",
            hint=(
                "the prebuilt sunnify binaries bundle ffmpeg; source installs need it on PATH "
                "(brew install ffmpeg / apt install ffmpeg / winget install ffmpeg)"
            ),
        )
        return EXIT_FATAL
    cookies = _resolve_settings(args, cfg).get("cookies_file")
    problem = app.cookies_problem(os.path.expanduser(cookies)) if cookies else None
    if problem:
        problem_code, message = problem
        emitter.error(
            message,
            code=problem_code,
            hint=(
                "install deno (https://docs.deno.com/runtime/getting_started/installation/) "
                "or node 22+ (https://nodejs.org/)"
                if problem_code == "deno_missing"
                else f"export youtube cookies as a netscape cookies.txt ({_COOKIES_DOC}), "
                "or pass --cookies '' to run without them"
            ),
        )
        return EXIT_FATAL

    cancel_event = threading.Event()
    scraper = _build_scraper(args, cfg, cancel_event)
    state = _RunState(emitter)
    # workers emit from pool threads; with no qt event loop running, queued
    # (auto) connections are never delivered, so force direct delivery
    from PyQt6.QtCore import Qt

    direct = Qt.ConnectionType.DirectConnection
    scraper.song_meta.connect(state.on_song_meta, type=direct)
    scraper.add_song_meta.connect(state.on_add_song_meta, type=direct)
    scraper.resume_skipped.connect(state.on_resume_skipped, type=direct)
    scraper.status_signal.connect(state.on_status, type=direct)
    scraper.error_signal.connect(state.on_error, type=direct)

    # graceful ^C: first stops after in-flight tracks, second is immediate
    first_press = 0.0

    def _sigint(_sig, _frame):
        nonlocal first_press
        if cancel_event.is_set():
            if _LAUNCHER_REPEATS and time.monotonic() - first_press < _SAME_PRESS_S:
                return
            app._drop_cookie_copies()
            os._exit(130)  # the folder lock is left behind, and the next run claims it
        first_press = time.monotonic()
        cancel_event.set()
        emitter.error("stopping after in-flight tracks finish (^C again to force quit)")

    with contextlib.suppress(Exception):
        signal.signal(signal.SIGINT, _sigint)

    emitter.event(
        "run_started",
        url=args.url,
        type=url_type,
        folder=out_dir,
        format=scraper.audio_format,
        quality=scraper.audio_quality,
        sample_rate=scraper.sample_rate,
        artist_first=scraper.artist_first,
        title_only=scraper.title_only,
        track_numbers=scraper.include_track_number,
        loose_match=scraper.loose_match,
        lyrics=scraper.fetch_lyrics,
        cookies=bool(scraper.cookies_file),
        cover_size=scraper.cover_size,
    )
    t0 = time.monotonic()
    code = None
    try:
        if url_type == "track":
            scraper.scrape_track(args.url, out_dir)
        else:
            scraper.scrape_playlist(args.url, out_dir)
    except app.FolderLockedError as exc:
        emitter.error(
            str(exc),
            code="folder_locked",
            hint="wait for the other run to finish; a different playlist can run alongside it",
        )
        code = EXIT_FATAL
    except Exception as exc:
        emitter.error(f"download run failed: {exc}", code="run_failed", hint="run `sunnify doctor`")
        code = EXIT_FATAL

    failed = list(scraper._failed_tracks)
    closest = list(scraper._closest_titles)
    stopped = cancel_event.is_set()
    if code is None:
        code = EXIT_PARTIAL if (failed or stopped or scraper.short_listing) else EXIT_OK
    # once run_started is out, run_summary always ends the stream
    emitter.event(
        "run_summary",
        landed=len(state.landed),
        skipped=len(state.skipped) + state.resume_skipped,
        failed=len(failed),
        failed_titles=failed,
        failed_list=scraper.failed_list_path,
        closest_titles=closest,
        closest_list=scraper.closest_list_path,
        stopped=stopped,
        elapsed_s=round(time.monotonic() - t0, 1),
        folder=out_dir,
        exit_code=code,
    )
    if failed and not args.json:
        for title in failed:
            print(f"  failed: {title}", file=sys.stderr)
        if scraper.failed_list_path:
            print(f"  listed in: {scraper.failed_list_path}", file=sys.stderr)
    if closest and not args.json:
        for title in closest:
            print(f"  closest result, check it is the right song: {title}", file=sys.stderr)
        if scraper.closest_list_path:
            print(f"  listed in: {scraper.closest_list_path}", file=sys.stderr)
    return code


def cmd_info(args) -> int:
    emitter = _Emitter(args.json)
    try:
        url_type, item_id = app.detect_spotify_url_type(args.url)
    except ValueError:
        url_type, item_id = "unknown", None
    if url_type == "unknown" or not item_id:
        emitter.error(
            f"not a spotify playlist/album/track url: {args.url}",
            code="invalid_url",
            hint="expected https://open.spotify.com/{playlist,album,track}/... or a spotify: uri",
        )
        return EXIT_FATAL
    warning = None
    try:
        if url_type == "track":
            track = SpotifyEmbedAPI().get_track(item_id)
            payload = {
                "type": "track",
                "id": track.spotify_id,
                "title": track.title,
                "artists": track.artists,
                "album": track.album or "",
                "release_date": track.release_date or "",
                "duration_ms": track.duration_ms or 0,
            }
        else:
            client = PlaylistClient()
            meta = client.get_playlist_metadata(item_id, content_type=url_type)
            tracks, unnamed = [], 0
            try:
                for t in client.iter_playlist_tracks(item_id, content_type=url_type):
                    tracks.append(
                        {
                            "id": t.spotify_id,
                            "title": t.title,
                            "artists": t.artists,
                            "duration_ms": t.duration_ms or 0,
                        }
                    )
                    unnamed += getattr(t, "stand_in", False)
            except ShortListingError as exc:
                warning = str(exc)
            if unnamed:
                gaps = (
                    f"Spotify gave no details for {unnamed} of the {len(tracks)} songs, "
                    'listed here as "Unknown Artist"'
                )
                warning = f"{warning}. {gaps}" if warning else gaps
            payload = {
                "type": url_type,
                "id": item_id,
                "name": meta.name,
                "owner": meta.owner or "",
                "track_count": len(tracks),
                "warning": warning,
                "tracks": tracks,
            }
    except Exception as exc:
        emitter.error(
            f"could not fetch metadata: {exc}",
            code="metadata_fetch_failed",
            hint="check the url is public and reachable; `sunnify doctor` tests upstream health",
        )
        return EXIT_FATAL

    if args.json:
        print(_json(payload, indent=2))
    elif payload["type"] == "track":
        print(f"{payload['title']} - {payload['artists']}  [track]")
    else:
        print(f"{payload['name']}  [{payload['type']}, {payload['track_count']} tracks]")
        for t in payload["tracks"]:
            print(f"  {t['title']} - {t['artists']}")
        if warning:
            print(f"  ! {warning}", file=sys.stderr)
    return EXIT_PARTIAL if warning else EXIT_OK


def cmd_status(args) -> int:
    cfg = app.load_config()
    folder = os.path.abspath(os.path.expanduser(args.folder or _resolve_out_dir(None, cfg)))
    manifest = os.path.join(folder, app.MANIFEST_FILENAME)
    entries: list[dict] = []
    if os.path.exists(manifest):
        with contextlib.suppress(OSError), open(manifest, encoding="utf-8") as fh:
            for line in fh:
                with contextlib.suppress(ValueError):
                    record = json.loads(line)
                    if isinstance(record, dict):
                        entries.append(record)
    # manifest records store basenames relative to their folder; most single
    # songs are not recorded, so count real audio files too
    on_disk = [e for e in entries if os.path.exists(os.path.join(folder, e.get("file", "")))]
    # a song saved again under another name is not missing; a record can have no id
    have = {e["id"] for e in on_disk if e.get("id")}
    missing = [e for e in entries if e not in on_disk and e.get("id") not in have]
    exts = tuple(f".{spec['ext']}" for spec in app.SUPPORTED_FORMATS.values())
    contents: list[os.DirEntry] = []
    with contextlib.suppress(OSError), os.scandir(folder) as it:
        contents = sorted(it, key=lambda e: e.name)
    audio_files = [e.name for e in contents if e.name.lower().endswith(exts)]
    # a playlist run locks its own folder, one level below the download folder
    places = [folder, *(e.path for e in contents if not e.is_file(follow_symlinks=False))]
    # a lock with this very pid is a dead run's: each container starts counting pids again
    idle = (None, os.getpid())
    active = {place: pid for place in places if (pid := app.read_lock_pid(place)) not in idle}
    active_pid = next(iter(active.values()), None)
    payload = {
        "folder": folder,
        "audio_files": len(audio_files),
        "manifest_entries": len(entries),
        "recorded_but_missing": len(missing),
        "download_in_progress": active_pid is not None,
        "active_pid": active_pid,
        "active_folders": list(active),
    }
    if args.json:
        print(_json(payload, indent=2))
    else:
        running = [
            f"(pid {pid})" if place == folder else f"in {os.path.basename(place)} (pid {pid})"
            for place, pid in active.items()
        ]
        state = f"downloading now {', '.join(running)}" if running else "idle"
        print(
            f"{folder}: {len(audio_files)} audio files, {len(missing)} recorded but missing, {state}"
        )
    return EXIT_OK


def _settings_problem() -> str | None:
    """Why the saved settings are not in use; load_config falls back without a word."""
    try:
        path = app._config_path()  # makes the settings folder when it is missing
        if os.path.exists(path):
            with open(path, "rb") as fh:
                json.load(fh)
        return None
    except OSError as exc:
        reason = str(exc)  # names the path itself
    except ValueError as exc:
        reason = f"{path}: {exc}"
    return f"the settings could not be read, so the defaults are used: {reason}"


def cmd_config(args) -> int:
    cfg = app.load_config()
    if problem := _settings_problem():
        print(f"  ! {problem}", file=sys.stderr)
    registry = {s.key: s for s in app.SETTINGS}
    if args.set:
        for pair in args.set:
            key, sep, value = pair.partition("=")
            setting = registry.get(key)
            if not sep or setting is None:
                print(
                    f"error: --set expects key=value with a known key "
                    f"(valid: {', '.join(sorted(registry))}), got {pair!r}",
                    file=sys.stderr,
                )
                return EXIT_USAGE
            if setting.kind == "bool":
                if value.lower() not in ("true", "false"):
                    print(f"error: {key} must be true or false", file=sys.stderr)
                    return EXIT_USAGE
                cfg[key] = value.lower() == "true"
            elif setting.kind == "choice":
                if value not in setting.choices:
                    print(
                        f"error: {key} must be one of: {', '.join(setting.choices)}",
                        file=sys.stderr,
                    )
                    return EXIT_USAGE
                cfg[key] = value
            else:
                value = setting.coerce(value)
                # the window and later runs start in other folders than this shell
                cfg[key] = os.path.abspath(value) if value else value
        if not app.save_config(cfg):
            _Emitter(args.json).error(
                "the settings could not be saved",
                code="config_not_saved",
                hint="check that the settings folder is writable (`sunnify doctor` shows it) "
                "and that the disk is not full",
            )
            return EXIT_FATAL
    visible = {k: v for k, v in cfg.items() if k not in ("version", "star_prompt_shown")}
    if args.json:
        print(_json(visible, indent=2))
    else:
        for key in sorted(visible):
            print(f"{key} = {visible[key]}")
    return EXIT_OK


_PYPI_YTDLP = "https://pypi.org/pypi/yt-dlp/json"
_DOCTOR_VIDEO = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"  # never gonna give you up


def _newer_engine(installed: str) -> str | None:
    """A yt-dlp release newer than the installed one; None when there is none or pypi can't say."""
    try:
        r = app.requests.get(_PYPI_YTDLP, timeout=5)
        latest = r.json()["info"]["version"] if r.status_code == 200 else ""
    except Exception:
        return None
    return latest if app._is_newer_version(latest, installed) else None


def _youtube_check(cookies_file: str | None, newer_engine: str | None) -> dict:
    """Resolve one known video's audio the way a download does, cookies included.

    Every other check can pass while downloads fail, because youtube changes what
    it accepts and an older yt-dlp stops being able to answer.
    """
    bridge = app._YtdlpLog()
    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "format": "bestaudio/best",
        "logger": bridge,
        "socket_timeout": 15,
    }
    info, detail = None, ""
    try:
        scraper = app.MusicScraper(cookies_file=cookies_file)
        with scraper._youtube(opts) as ydl:
            info = ydl.extract_info(_DOCTOR_VIDEO, download=False)
    except Exception as exc:
        detail = str(exc)
    if info and (info.get("url") or info.get("requested_formats")):
        # the engine drops a cookies file it cannot read
        how = "with your cookies" if scraper.cookies_file else "without cookies"
        return {"check": "youtube", "ok": True, "detail": f"audio stream resolved {how}"}
    detail = (detail or bridge.last_error or "no audio stream came back").strip()[:300]
    if app.MusicScraper._is_bot_check(detail):
        if scraper.cookies_file:
            detail = (
                "youtube still asks this network to prove it isn't a bot with your cookies "
                f"loaded; they have usually expired, export them again ({_COOKIES_DOC})"
            )
        else:
            detail = (
                "youtube is asking this network to prove it isn't a bot; try another network, "
                f"wait a few hours, or use cookies ({_COOKIES_DOC})"
            )
    elif newer_engine:
        fix = "update Sunnify" if getattr(sys, "frozen", False) else "pip install -U yt-dlp"
        detail += f" | yt-dlp {newer_engine} is out and may fix this: {fix}"
    return {"check": "youtube", "ok": False, "detail": detail}


def cmd_doctor(args) -> int:
    """Environment self-check: the command to run when downloads misbehave."""
    checks: list[dict] = []

    ffmpeg = app.get_ffmpeg_path()
    checks.append(
        {
            "check": "ffmpeg",
            "ok": ffmpeg is not None,
            "detail": ffmpeg
            or "not found (bundled in prebuilt binaries; else install via brew/apt/winget)",
        }
    )

    unread = _settings_problem()
    checks.append({"check": "config", "ok": not unread, "detail": unread or app._config_path()})
    checks.append({"check": "logs", "ok": True, "detail": app._log_dir()})

    try:
        SpotifyEmbedAPI().get_track("4uLU6hMCjMI75M1A2tKUQC")  # never gonna give you up
        checks.append(
            {"check": "spotify_metadata", "ok": True, "detail": "embed endpoint reachable"}
        )
    except Exception as exc:
        checks.append({"check": "spotify_metadata", "ok": False, "detail": str(exc)})

    newer_engine = None
    try:
        import yt_dlp

        installed = yt_dlp.version.__version__
        newer_engine = _newer_engine(installed)
        # ok stays True: an older engine that still downloads is not a problem yet
        detail = f"version {installed}" + (f" ({newer_engine} is out)" if newer_engine else "")
        checks.append({"check": "yt_dlp", "ok": True, "detail": detail})
    except Exception as exc:
        checks.append({"check": "yt_dlp", "ok": False, "detail": str(exc)})

    cookies = app.load_config().get("cookies_file")
    if cookies:
        problem = app.cookies_problem(os.path.expanduser(cookies))
        runtime = None if problem else app.find_js_runtime()
        checks.append(
            {
                "check": "youtube_cookies",
                "ok": problem is None,
                "detail": problem[1] if problem else f"on, {runtime[0]} at {runtime[1]}",
            }
        )
        if problem and problem[0] == "cookies_unusable":
            cookies = None  # so the stream below is not credited to them
    else:
        checks.append(
            {
                "check": "youtube_cookies",
                "ok": True,
                "detail": f"off (only needed on networks youtube gates: {_COOKIES_DOC})",
            }
        )

    checks.append(_youtube_check(cookies, newer_engine))

    # ok stays True either way: being behind is a nudge, not an unhealthy env
    try:
        r = app.requests.get(
            app._LATEST_RELEASE_API, timeout=5, headers={"Accept": "application/vnd.github+json"}
        )
        tag = (r.json().get("tag_name") or "").lstrip("vV") if r.status_code == 200 else ""
        if tag and app._is_newer_version(tag, app.__version__):
            detail = f"{app.__version__} installed, {tag} available: {app._RELEASES_PAGE}"
        elif tag:
            detail = f"{app.__version__} is the latest release"
        elif r.status_code in (403, 429):
            # unauthenticated github rest is 60 req/hour/ip; never worth failing over
            detail = f"{app.__version__} (release check rate-limited by github, try later)"
        else:
            detail = f"{app.__version__} (release check got http {r.status_code})"
    except Exception as exc:
        detail = f"{app.__version__} (release check unreachable: {exc})"
    checks.append({"check": "version", "ok": True, "detail": detail})

    all_ok = all(c["ok"] for c in checks)
    if args.json:
        print(_json({"ok": all_ok, "checks": checks}, indent=2))
    else:
        for c in checks:
            print(f"  {'✓' if c['ok'] else '✗'} {c['check']}: {c['detail']}")
        print("all good" if all_ok else "problems found - fix the ✗ lines above")
    return EXIT_OK if all_ok else EXIT_FATAL


def _in_help(path: str) -> str:
    # argparse %-formats help strings, and a folder can be called "100% Hits"
    return path.replace("%", "%%")


def build_parser() -> argparse.ArgumentParser:
    cfg = app.load_config()
    parser = argparse.ArgumentParser(
        prog="sunnify",
        description=(
            "Sunnify headless CLI: download Spotify playlists, albums, and tracks "
            "as tagged local audio files. Same engine and settings as the desktop app."
        ),
        epilog=(
            "examples:\n"
            '  sunnify download "https://open.spotify.com/playlist/..."\n'
            '  sunnify download "https://open.spotify.com/track/..." -o ~/Music -f flac --sample-rate 44100\n'
            '  sunnify download "<url>" --json           # NDJSON progress events for scripts/agents\n'
            '  sunnify info "<url>" --json               # metadata only, no download\n'
            '  sunnify status "<playlist folder>"        # songs saved there, and whether a run is going\n'
            "  sunnify config --set format=m4a           # persist a setting (shared with the GUI)\n"
            "  sunnify doctor                            # self-check when downloads misbehave\n"
            "\nfull reference: https://github.com/sunnypatell/sunnify-spotify-downloader/blob/main/docs/CLI.md"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", "-V", action="version", version=f"sunnify {app.__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")

    dl = sub.add_parser(
        "download",
        help="download a playlist, album, or track",
        description=(
            "Download every track of a Spotify playlist/album, or a single track. "
            "Tracks already in the folder are skipped, so re-running resumes automatically."
        ),
    )
    dl.add_argument("url", help="spotify playlist/album/track url (or spotify: uri)")
    dl.add_argument(
        "--out",
        "-o",
        default=None,
        help=f"output folder (default: {_in_help(cfg.get('download_path') or '~/Music/Sunnify')})",
    )
    # every scraper setting becomes a flag straight from the registry, so a
    # new app setting reaches the CLI with no changes here
    short = {"--format": "-f", "--quality": "-q"}
    for s in app.SETTINGS:
        if s.cli_flag is None:
            continue
        names = [s.cli_flag] + ([short[s.cli_flag]] if s.cli_flag in short else [])
        if s.kind == "bool":
            dl.add_argument(
                *names,
                action=argparse.BooleanOptionalAction,
                default=None,
                help=f"{s.help} (default: {cfg[s.key]})",
            )
        elif s.kind == "path":
            dl.add_argument(
                *names,
                metavar="FILE",
                default=None,
                help=f"{s.help} (default: {_in_help(cfg[s.key] or 'off')}, from saved settings)",
            )
        else:
            dl.add_argument(
                *names,
                choices=s.choices,
                default=None,
                help=f"{s.help} (default: {cfg[s.key]}, from saved settings)",
            )
    dl.add_argument("--json", action="store_true", help="emit NDJSON progress events on stdout")
    dl.add_argument(
        "--quiet",
        "-Q",
        action="store_true",
        help="suppress progress (warnings and errors still print)",
    )
    dl.set_defaults(func=cmd_download)

    info = sub.add_parser(
        "info",
        help="fetch metadata without downloading",
        description="Print playlist/album/track metadata. No downloads, no ffmpeg needed.",
    )
    info.add_argument("url", help="spotify playlist/album/track url")
    info.add_argument("--json", action="store_true", help="emit one JSON document")
    info.set_defaults(func=cmd_info)

    status = sub.add_parser(
        "status",
        help="show what a download folder contains",
        description=(
            "Read the resume manifest in a folder: tracks on disk, recorded-but-missing, "
            "and whether a download is writing there, or to a playlist folder inside it, right now."
        ),
    )
    status.add_argument(
        "folder",
        nargs="?",
        default=None,
        help="folder to inspect (default: the configured download folder)",
    )
    status.add_argument("--json", action="store_true", help="emit one JSON document")
    status.set_defaults(func=cmd_status)

    config = sub.add_parser(
        "config",
        help="show or change saved settings (shared with the GUI)",
        description="Print the effective settings, or persist changes with --set.",
    )
    config.add_argument(
        "--set",
        action="append",
        metavar="key=value",
        help="persist a setting (repeatable), e.g. --set format=flac --set artist_first=true",
    )
    config.add_argument("--json", action="store_true", help="emit one JSON document")
    config.set_defaults(func=cmd_config)

    doctor = sub.add_parser(
        "doctor",
        help="check ffmpeg, config, and upstream reachability",
        description="Self-check the environment; run this first when downloads misbehave.",
    )
    doctor.add_argument("--json", action="store_true", help="emit one JSON document")
    doctor.set_defaults(func=cmd_doctor)

    return parser


def _forensic_sigterm(sig, _frame):
    """Same signal forensics as the app: name the killer, then die normally."""
    import logging

    with contextlib.suppress(Exception):
        app.log.info("terminated by signal %s (cli)", signal.Signals(sig).name)
        logging.shutdown()
    app._drop_cookie_copies()
    signal.signal(sig, signal.SIG_DFL)
    os.kill(os.getpid(), sig)


def main(argv: list[str] | None = None) -> int:
    _ensure_windows_console()
    # same rotating session log as the GUI; never a reason to fail a run
    with contextlib.suppress(Exception):
        app.setup_logging()
        app.log.info("cli invoked: %s", " ".join(argv or sys.argv[1:]))
    with contextlib.suppress(Exception):
        signal.signal(signal.SIGTERM, _forensic_sigterm)
        # nohup has it ignored, and windows has no such signal
        if signal.getsignal(signal.SIGHUP) == signal.SIG_DFL:
            signal.signal(signal.SIGHUP, _forensic_sigterm)
    if argv is None:
        argv = sys.argv[1:]
    # git-style `help [command]` alias
    if argv[:1] == ["help"]:
        argv = [argv[1], "--help"] if len(argv) > 1 else ["--help"]
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        rc = args.func(args)
    except KeyboardInterrupt:
        rc = 130
    with contextlib.suppress(Exception):
        app.log.info("cli exit: code=%d", rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())
