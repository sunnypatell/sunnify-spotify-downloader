# Sunnify CLI

The macOS and Linux apps are also a headless CLI: run one with a command and it
never opens a window; run it with no arguments and you get the desktop app. On
Windows the CLI is a second file, `Sunnify-Windows-CLI.exe`, because the app
there can't print to a terminal. Both faces share one engine: the same YouTube
matcher, file naming, tag writer, resume manifest, and `config.json`. A download
scripted at 2 AM behaves exactly like one clicked in the GUI.

On Linux the binary needs no display libraries, so it runs on a server or in a
container as downloaded, on x86_64 with glibc 2.38 or newer (Ubuntu 24.04,
Debian 13, Fedora 39). Installed from source, the `sunnify` command never
loads Qt, so a minimal image needs nothing but FFmpeg.

```
sunnify download "https://open.spotify.com/playlist/..."
```

## Install

On macOS and Linux the CLI is inside the app you already have; on Windows the
script below installs it as a second file. Getting `sunnify` on PATH:

| Platform | Command |
| :--- | :--- |
| **macOS (Homebrew)** | `brew tap sunnypatell/sunnify https://github.com/sunnypatell/sunnify-spotify-downloader && brew install --cask sunnypatell/sunnify/sunnify` |
| **macOS / Linux (script)** | `curl -fsSL https://raw.githubusercontent.com/sunnypatell/sunnify-spotify-downloader/main/scripts/install.sh \| sh` |
| **Windows (PowerShell)** | `iwr -useb https://raw.githubusercontent.com/sunnypatell/sunnify-spotify-downloader/main/scripts/install.ps1 \| iex` |
| **Any OS (pipx/uv, from source)** | `pipx install git+https://github.com/sunnypatell/sunnify-spotify-downloader` |

Install notes, by design:

- **No prompts, no elevation.** Everything is user-scope (`~/Applications` +
  `~/.local/bin` on macOS/Linux, `%LOCALAPPDATA%\Sunnify` + user PATH on
  Windows). No sudo, no UAC dialog, nothing that blocks an automated shell.
- **Verified downloads.** The scripts fetch official release assets and check
  their SHA256 against the release's `checksums.txt` before installing;
  these are the same assets covered by the project's
  [SLSA build provenance](../SECURITY.md#release-integrity).
- **Re-running updates in place.** Both scripts are idempotent.

## Updating

The GUI shows a banner when a newer release exists. Headless runs never
phone home, so the CLI reports it only when asked: `sunnify doctor` includes
a `version` check with the release page URL when you are behind. To update,
run `brew upgrade --cask sunnypatell/sunnify/sunnify` if Homebrew owns the
install (the full name works even where Homebrew has not been told to trust
the tap yet), or re-run the install one-liner above; both are prompt-free,
so agents can run them too.

## Commands

| Command | What it does |
| :--- | :--- |
| `sunnify download <url>` | Download a playlist, album, or track |
| `sunnify info <url>` | Fetch metadata only (no downloads, no FFmpeg needed) |
| `sunnify status [folder]` | Audio files present, manifest state, and the pid of a download writing there or to a playlist folder inside it |
| `sunnify config [--set k=v]` | Show or persist settings (the same `config.json` the GUI uses) |
| `sunnify doctor` | Self-check: FFmpeg, config, Spotify reachability, yt-dlp and whether a newer one is out, YouTube cookies, a real YouTube stream resolved the way a download does it, and whether a newer release exists |
| `sunnify --version` / `--help` | You know these (`sunnify help [command]` works too) |

A mistyped command errors with a suggestion (`did you mean 'download'?`)
instead of launching the app, and so does a link without `download` in front
of it.

### download

```
sunnify download <url> [--out DIR] [--format mp3|m4a|opus|flac|wav]
                       [--quality 128|192|256|320] [--sample-rate auto|44100|48000]
                       [--track-numbers | --no-track-numbers]
                       [--artist-first | --no-artist-first]
                       [--title-only | --no-title-only]
                       [--cover-size 640|300]
                       [--loose-match | --no-loose-match]
                       [--lyrics | --no-lyrics]
                       [--cookies FILE]
                       [--json] [--quiet]
```

- `<url>`, here and in `info`, is a playlist, album, or track link or its
  `spotify:` URI. Short links from the phone app (`spotify.link` and
  `spotify.app.link`) work too: Sunnify first asks Spotify for the full link,
  which is the one it then reports.
- Defaults come from your saved settings; flags override per run. `--help`
  always shows the current effective defaults.
- Tracks already on disk are skipped, so re-running a playlist **resumes** it.
  A playlist or album skips them in whatever format they were saved; with
  another `--out` folder it is saved again in the new one.
- Each playlist or album folder is locked while it downloads, across the
  desktop app and every terminal, so two runs never write the same folder;
  different playlists can download side by side. A lock left by a crashed run
  is reclaimed automatically.
- To queue several links, run them one after another:
  `for u in "$A" "$B"; do sunnify download "$u"; done` (PowerShell:
  `foreach ($u in $A, $B) { sunnify download $u }`).
- First `Ctrl+C` finishes in-flight tracks and exits cleanly; a second one
  force-quits.
- `--quiet` hides the progress; warnings and errors still print, on stderr.
  With `--json` it changes nothing.
- `--cookies FILE` is only for networks YouTube gates; see
  [YouTube cookies](#youtube-cookies).
- `--cover-size 300` embeds Spotify's 300 px cover instead of the 640 px one,
  for older players that show no art at 640 px (some Walkmans and car
  stereos). Persist it with `sunnify config --set cover_size=300`.
- When a playlist or album run ends with failures, the tracks it could not
  save are listed in `Failed downloads.txt` in the playlist folder, each with
  the reason and its Spotify link. A later run that saves everything removes
  the file; a stopped run leaves it as it was.
- `--loose-match` saves a track that has no confident match from the closest
  result by length instead of skipping it. Those tracks are listed in
  `Closest results.txt` in the playlist folder, each with the upload it came
  from, so they can be checked by ear. The list follows the files: a track
  leaves it once its file is deleted, and if you delete the list it only
  returns when a run adds to it.
- `--lyrics` embeds each song's plain-text lyrics from [LRCLIB](https://lrclib.net)
  in every format. It is off by default because the artist and title are sent
  to that service. A song without a confident title and
  artist match keeps its normal tags. Persist it with
  `sunnify config --set lyrics=true`.

### Exit codes

| Code | Meaning |
| :--- | :--- |
| `0` | Everything requested is on disk |
| `1` | Run completed but some tracks failed, the run was stopped, Spotify listed only the first 100 tracks of a playlist or album, or `info` got no details for some songs (a `warning` says so for the last two) |
| `2` | Usage error (bad flag/argument) |
| `3` | Environment or fatal error (bad URL, no FFmpeg, locked folder, ...) |

## Machine-readable output (`--json`)

`download --json` emits NDJSON: one event per line. Once `run_started` is
out, the stream always ends with `run_summary`, even when the run fails
(`exit_code` 3); an error before that (bad URL, missing FFmpeg, a short link
that could not be looked up) is a single error envelope:

```json
{"event": "run_started", "url": "...", "type": "playlist", "folder": "...", "format": "mp3", "quality": "320", "sample_rate": "auto", "artist_first": false, "title_only": false, "track_numbers": true, "loose_match": false, "lyrics": false, "cookies": false, "cover_size": "640"}
{"event": "progress", "message": "Downloading 150 tracks..."}
{"event": "track_done", "title": "...", "artists": "...", "file": "/path/file.mp3", "bytes": 4823041}
{"event": "track_skipped", "title": "...", "file": "/path/file.mp3"}
{"event": "warning", "message": "..."}
{"event": "run_summary", "landed": 12, "skipped": 3, "failed": 1, "failed_titles": ["..."], "failed_list": "/path/Failed downloads.txt", "closest_titles": ["..."], "closest_list": "/path/Closest results.txt", "stopped": false, "elapsed_s": 94.2, "folder": "...", "exit_code": 1}
```

`progress` says what a run is busy with before its first track; `warning` is
kept for what went wrong, such as a track that failed.

`closest_titles` names the tracks this run saved from a closest result
(`--loose-match`); they count as landed, not failed. `closest_list` is the
playlist folder's list of every such track, earlier runs included, or `null`
when there is none. `failed_list` is `null` when nothing failed.

Errors are typed envelopes; branch on `code`, not on message text:

```json
{"event": "error", "code": "ffmpeg_missing", "message": "ffmpeg not found", "hint": "..."}
```

Current codes: `invalid_url`, `conflicting_flags`, `out_dir_unusable`,
`ffmpeg_missing`, `cookies_unusable`, `deno_missing`, `folder_locked`,
`metadata_fetch_failed`, `run_failed`, `config_not_saved`, and plain `error`
when `Ctrl+C` stops the run.
(`conflicting_flags` fires on explicit `--title-only --artist-first`; a
title-only filename has no order, so pass one or the other. Either flag alone
also overrides the other one when it is saved in the settings.)

A short link that leads to no playlist, album, or track is an `invalid_url`.
When Spotify can't be asked what it stands for, `download` answers with
`run_failed` and `info` with `metadata_fetch_failed`, the codes a full link
gets there too.

`info`, `status`, `config`, and `doctor` print a single JSON document with
`--json`. For a playlist or album, `info` sets `warning` when Spotify listed
only the first 100 tracks or gave no details for some songs (those appear as
`Unknown Artist`), and `null` when the list is complete.

`status` lists every folder being written to in `active_folders`: the one you
asked about, or a playlist folder directly inside it.

When the settings file cannot be read, Sunnify runs with the defaults: `doctor`
fails its `config` check and `config` warns on stderr. The next setting saved
replaces the file.

On Windows the JSON is plain ASCII, with every other character written as an
escape (`\u00e9`) that any JSON parser turns back. PowerShell reads what a
program prints in the old OEM code page, which garbles accents and non-Latin
titles. The same goes for text output you capture there, so switch the console
to UTF-8 first: `[Console]::OutputEncoding = [Text.UTF8Encoding]::new()`.

## YouTube cookies

YouTube sometimes asks a whole network to prove it isn't a bot, and then
refuses every download from it. Sunnify says so once, in plain words, instead
of failing each track separately. Switching networks usually clears it. Where
that isn't an option, you can give Sunnify the cookies of your own logged-in
YouTube session. Without this setting, nothing about how Sunnify talks to
YouTube changes.

You need two things:

1. **A Netscape-format `cookies.txt`** with your youtube.com cookies. The
   [yt-dlp wiki](https://github.com/yt-dlp/yt-dlp/wiki/Extractors#exporting-youtube-cookies)
   shows how to export one. Use a dedicated browser profile or a private
   window, ideally with a secondary account. YouTube can flag an account used
   this way, and the file should be treated like a password.
2. **A JavaScript runtime** (the Android app has one built in):
   [Deno](https://docs.deno.com/runtime/getting_started/installation/),
   [Node.js](https://nodejs.org/) 22 or later, or
   [QuickJS](https://github.com/quickjs-ng/quickjs). A logged-in session only gets
   YouTube player variants that require solving a JavaScript challenge, and
   yt-dlp runs the solver (bundled with Sunnify) in that runtime's sandbox.
   Sunnify looks on your `PATH` and in the usual install locations, takes the
   first of them in that order (yt-dlp's own), and skips any version yt-dlp
   doesn't support.

Turn it on for one run with `--cookies ~/youtube-cookies.txt`, or for every run
(desktop app included) with `sunnify config --set cookies_file=~/youtube-cookies.txt`.
`--cookies ''` skips a saved file for one run, and
`sunnify config --set cookies_file=` turns it off.

Sunnify only ever reads the file: each request gets a private temporary copy
of its valid cookies that is deleted afterwards, so your file is never
modified, and its contents never reach the logs or the terminal. A missing or
malformed file stops the run with `cookies_unusable`, and no supported runtime
with `deno_missing`; `sunnify doctor` checks both and names the runtime in use.
If YouTube still refuses the network with cookies loaded, they have usually
expired; export them again.

## For AI agents

This CLI is designed to be driven autonomously (per the
[command line interface guidelines](https://clig.dev/)):

- Nothing is interactive: no command ever waits for input or elevates
  privileges, and the installers follow the same rule.
- `--json` output is a stable contract; `run_summary` is the stream
  terminator.
- Long playlist? Run it in the background; `sunnify status <playlist folder>`
  reports progress from another shell (files land incrementally, the lock pid
  tells you it's still running).
- Parallel runs are fine for different playlists. Each one makes its own
  requests from your IP, which is what YouTube's bot check watches, so a
  queue (one after another) is the gentler default.
- Something failing? `sunnify doctor --json` says which dependency or
  upstream is broken, with hints. Its `youtube` check resolves a real stream,
  cookies included, so it fails when downloads would.

## Where things live

| Thing | Location |
| :--- | :--- |
| Settings | One shared `config.json`: `sunnify config --set` and the GUI's settings panel read and write the same file, so a choice made in either face applies to both. Flags override it per run. `ui_scale` (75 to 200, percent) sizes the desktop window and nothing else, which makes `sunnify config --set ui_scale=100` the way back if a size left the window larger than the screen. `add_meta_tags` is the desktop window's Add Meta Tags box; the CLI always writes tags. |
| Logs | Same rotating session log as the app (`sunnify doctor` shows the dir; "Open logs folder" in the GUI) |
| Resume manifest | `.sunnify-manifest.jsonl` inside each playlist folder; with title-only names, single songs get one in their folder too |
| Run lock | `.sunnify.lock` inside each playlist folder while it downloads, shared by the desktop app and the CLI |
