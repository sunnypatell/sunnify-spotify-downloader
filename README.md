<div align="center">

<img src="./readmeAssets/social-preview.png" alt="Sunnify Spotify Playlist Downloader: download Spotify playlists, albums, and tracks to local MP3s with artwork and tags" width="860" />

<h1>Sunnify &middot; Spotify Playlist Downloader</h1>

<p><strong>Download Spotify playlists, albums, and tracks to local MP3s with embedded artwork and tags.</strong><br/>
Free, open source, cross-platform. Point-and-click desktop app with a built-in headless CLI, and an Android app. No account, no subscription.</p>

<a href="https://github.com/sunnypatell/sunnify-spotify-downloader/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/sunnypatell/sunnify-spotify-downloader?style=flat-square&logo=github&label=download&color=8B2BE6&labelColor=0d1117"></a>
<a href="https://github.com/sunnypatell/sunnify-spotify-downloader/releases"><img alt="Total downloads" src="https://img.shields.io/github/downloads/sunnypatell/sunnify-spotify-downloader/total?style=flat-square&label=downloads&color=1ED760&labelColor=0d1117"></a>
<a href="https://github.com/sunnypatell/sunnify-spotify-downloader/stargazers"><img alt="GitHub stars" src="https://img.shields.io/github/stars/sunnypatell/sunnify-spotify-downloader?style=flat-square&logo=github&label=stars&color=eac54f&labelColor=0d1117"></a>
<img alt="Runs on macOS, Windows, Linux, and Android" src="https://img.shields.io/badge/runs%20on-macOS%20%7C%20Windows%20%7C%20Linux%20%7C%20Android-555?style=flat-square&labelColor=0d1117">
<a href="https://github.com/sunnypatell/sunnify-spotify-downloader/actions/workflows/tests.yml"><img alt="Tests status" src="https://img.shields.io/github/actions/workflow/status/sunnypatell/sunnify-spotify-downloader/tests.yml?branch=main&style=flat-square&logo=githubactions&logoColor=white&label=tests&labelColor=0d1117"></a>
<a href="LICENSE"><img alt="License" src="https://img.shields.io/badge/license-Custom-8B2BE6?style=flat-square&labelColor=0d1117"></a>

<br/><br/>

<strong><a href="#download">Download</a> &nbsp;&middot;&nbsp; <a href="#features">Features</a> &nbsp;&middot;&nbsp; <a href="#how-to-use">How to use</a> &nbsp;&middot;&nbsp; <a href="#build-from-source">Build from source</a> &nbsp;&middot;&nbsp; <a href="#legal-disclaimer">Disclaimer</a></strong>

</div>

> [!CAUTION]
> **Educational / student portfolio project.** Sunnify is a technical demonstration, not a piracy tool. Use it only for content you own or are permitted to download, and only where doing so is legal in your jurisdiction. See the [full legal disclaimer](#legal-disclaimer) and [DISCLAIMER.md](DISCLAIMER.md).

---

## What is Sunnify?

**Sunnify is a free, open-source Spotify playlist downloader for macOS, Windows, Linux, and Android.** Paste any Spotify playlist, album, or track link and Sunnify saves it as local audio files (MP3, M4A, FLAC, Opus, or WAV) with the cover art, title, artist, album, year, and track number written straight into the file's tags. No Spotify account, no API keys, no separate FFmpeg install, and nothing that requires a terminal unless you want one.

It is a desktop GUI built with Python and PyQt6, a headless [CLI](docs/CLI.md) for scripts, servers, and AI agents, and an [Android app](docs/ANDROID.md), all on the same engine. Metadata is read from Spotify's public pages and audio is sourced and transcoded locally, so everything runs on your own device. The one optional exception is lyrics (off by default), which are looked up on [LRCLIB](https://lrclib.net).

<div align="center">
<img src="./readmeAssets/app-window.webp" alt="Sunnify downloading an album: the main window with its counter and progress line, and the preview panel showing the track's cover art, title, artist and year" width="760" />
</div>

---

## Download

| Platform | Get it | Notes |
| :--- | :--- | :--- |
| **macOS (Apple Silicon)** | [`Sunnify-macOS.zip`](https://github.com/sunnypatell/sunnify-spotify-downloader/releases/latest) or Homebrew (below) | M-series Macs, macOS 14.4+ |
| **macOS (Intel)** | [`Sunnify-macOS-Intel.zip`](https://github.com/sunnypatell/sunnify-spotify-downloader/releases/latest) or Homebrew (below) | Intel Macs, macOS 14.4+ |
| **Windows** | [`Sunnify-Windows.exe`](https://github.com/sunnypatell/sunnify-spotify-downloader/releases/latest) | Run directly, no install |
| **Linux** | [`Sunnify-Linux`](https://github.com/sunnypatell/sunnify-spotify-downloader/releases/latest) | x86_64 with glibc 2.38+: Ubuntu 24.04, Debian 13, Fedora 39, or newer. `chmod +x Sunnify-Linux` then run |
| **Android** | [`Sunnify-Android.apk`](https://github.com/sunnypatell/sunnify-spotify-downloader/releases/latest) | Android 11 or newer, 64-bit. Not on the Play Store: [how to install it](#android) |
| **CLI (desktop systems)** | Inside the macOS and Linux apps; on Windows a file of its own, [`Sunnify-Windows-CLI.exe`](https://github.com/sunnypatell/sunnify-spotify-downloader/releases/latest) ([CLI reference](docs/CLI.md)) | [One-liners below](#command-line-headless) put `sunnify` on your PATH |

On macOS 13 to 14.3, [v2.9.0](https://github.com/sunnypatell/sunnify-spotify-downloader/releases/tag/v2.9.0) is the last version built for it: the Qt runtime in 2.9.1 and later needs macOS 14.4.

On an older Linux, such as Debian 12, run Sunnify [from source](#build-from-source).

Homebrew picks the right architecture automatically. Intel builds are made on GitHub's x86_64 runner images ([`macos-15-intel`](https://github.com/actions/runner-images/issues/13045) until August 2027, with [`macos-26-intel`](https://github.com/actions/runner-images/issues/13739) available after it), so Intel Macs stay covered.

FFmpeg is bundled inside every prebuilt app, so there is nothing else to install.

### Homebrew (macOS)

```bash
brew tap sunnypatell/sunnify https://github.com/sunnypatell/sunnify-spotify-downloader
brew install --cask sunnypatell/sunnify/sunnify
```

The cask verifies the download's checksum and clears macOS quarantine for you, so the app opens normally on first launch. It also puts the `sunnify` command on your PATH.

Use the full `sunnypatell/sunnify/sunnify` name as written. Homebrew only loads casks from third-party taps that you name explicitly, and naming it once is what lets a plain `brew upgrade` keep Sunnify current afterwards.

If `brew upgrade` ever stops finding new versions, remove and re-add it: `brew uninstall --cask sunnify && brew untap sunnypatell/sunnify`, then run the two commands above again. Your settings and downloaded music are untouched.

### Android

1. On the phone, open the [latest release](https://github.com/sunnypatell/sunnify-spotify-downloader/releases/latest) and download `Sunnify-Android.apk`.
2. Open the file. Android asks once whether your browser may install apps: allow it, go back, and tap **Install**. On a Samsung, turn off **Auto Blocker** first ([where it is](docs/ANDROID.md#install)).
3. Paste a link, or share a playlist, album or song from the Spotify app to Sunnify.

Songs are saved in **Download/Sunnify** with their tags and cover, and show up in your music player. An update installs over the old version and keeps your settings. [docs/ANDROID.md](docs/ANDROID.md) has the details: choosing another folder or an SD card, long playlists with the screen off, and what Google's rules for apps outside the Play Store mean from 2027 on.

<div align="center">
<img src="./readmeAssets/app-android.webp" alt="Sunnify on an Android phone: the start screen, an album being downloaded with its cover art and progress, and the settings" width="760" />
</div>

### Command line (headless)

The macOS and Linux apps double as a headless CLI: same engine, same settings, no window. A Windows app can't print to a terminal, so the CLI there is a second file, `Sunnify-Windows-CLI.exe`. On a Linux server or in a container [recent enough](#download) it runs as downloaded, with no display libraries to install.

```bash
# a playlist, album, or track
sunnify download "https://open.spotify.com/playlist/..."
# metadata only
sunnify info "<url>" --json
# self-check
sunnify doctor
```

Each one-liner below is a complete install: it fetches the latest release, one download that is both the app and the CLI, and puts the `sunnify` command on your PATH. No admin rights, checksum-verified, and identical to the commands in the [CLI reference](docs/CLI.md), so run them from either page. Already downloaded the app on macOS or Linux? You already have the CLI; the one-liner just adds the `sunnify` command name to your terminal.

```bash
# macOS / Linux
curl -fsSL https://raw.githubusercontent.com/sunnypatell/sunnify-spotify-downloader/main/scripts/install.sh | sh
```

```powershell
# Windows
iwr -useb https://raw.githubusercontent.com/sunnypatell/sunnify-spotify-downloader/main/scripts/install.ps1 | iex
```

Full reference (commands, flags, NDJSON output for scripts and AI agents, exit codes) in [docs/CLI.md](docs/CLI.md).

<details>
<summary><strong>macOS: opening the app from a direct download</strong></summary>

The app is ad-hoc signed but not notarized (notarization needs a paid Apple Developer account; this is an unfunded student project). The Homebrew install above is friction-free. For a direct `.zip` download from the Releases page, remove the quarantine flag once:

```bash
xattr -r -d com.apple.quarantine /Applications/Sunnify.app
```

Or use Gatekeeper's flow: double-click once, then **System Settings → Privacy & Security → Open Anyway** (macOS Sequoia and later removed the old right-click-Open shortcut).

</details>

---

## Features

- **Playlists, albums, and single tracks.** Paste a normal link, an `intl-xx` locale link, a short `spotify.link` address shared from a phone, or a `spotify:` URI copied from the desktop app. Each playlist or album downloads into its own folder.
- **Five audio formats.** MP3, M4A, Opus (lossy at 128 / 192 / 256 / 320 kbps, Opus up to 256) and FLAC / WAV (lossless conversion of the source, see [Audio quality](#audio-quality)). Your choice is remembered between sessions.
- **Optional lyrics.** Turn on **Embed lyrics** in Settings (or pass `--lyrics` on the CLI) and each song's lyrics are looked up on [LRCLIB](https://lrclib.net) and written into the file's tags, in every format. Off by default, because the artist and title are sent to that service. A song only gets lyrics when its title and artist match closely, so a different song's text never lands in your file. Lyrics are copyrighted text: Sunnify does not host or redistribute them, and what you embed is for your own use, under the same terms as the rest of the [disclaimer](DISCLAIMER.md).
- **Real metadata, written correctly.** Title, artist(s), album, year, and track number are embedded for every format, Opus and WAV included, plus the album artist for album links, with the front cover art baked in. MP3 tags are written for maximum player compatibility, so artwork and tags show up everywhere, including older car head-units, stock Android, and Windows Media Player.
- **Per-track cover art.** Each song gets its own artwork at the largest size Spotify offers (640 px), not one shared playlist cover. If an older MP3 player, Walkman or car stereo shows no art, set **Cover art size** to 300 px in Settings.
- **Parallel downloads.** Multiple songs download at once, so a playlist finishes much faster, with a cooperative Stop that takes effect immediately.
- **Resume large playlists.** A per-folder manifest records what already landed, so a playlist throttled by rate limits finishes across multiple sessions instead of starting over. A song an interrupted run left without tags gets them on the next one.
- **Filenames your way.** `Song - Artist`, `Artist - Song`, or just `Song` (the artist stays in the tags), with optional `01.` track-number prefixes so folders sort in playlist order. A live preview in Settings shows the result as you toggle.
- **Unicode-safe filenames.** Accented, CJK, and Cyrillic titles are preserved; only characters your filesystem actually rejects are stripped.
- **Accurate audio matching.** Sunnify matches on title, artist, and duration rather than grabbing the first search hit, and turns away other cuts of the same song (covers, live takes, instrumentals, sped-up and 8D edits), so you get the recording you asked for. When the best match is blocked in your country or has been removed, it moves on to the next upload that passes the same checks.
- **Bundled FFmpeg, no account.** Everything needed ships inside the app, and nothing asks you to log in.
- **A way through YouTube's bot check.** If YouTube refuses your network, Sunnify says so plainly, and you can opt in to using cookies from your own YouTube session. Sunnify only reads the file, never changes it. See [YouTube cookies](docs/CLI.md#youtube-cookies).
- **On your phone, too.** The Android app runs the same engine on the phone itself, with no server and no computer in between. Playlists keep downloading with the screen off, and the same link resumes where it stopped. See [docs/ANDROID.md](docs/ANDROID.md).
- **Headless CLI built in.** `sunnify download <url>` scripts every feature of the app: machine-readable output, meaningful exit codes, resume, and a `doctor` self-check. Made for terminals, cron jobs, and AI agents. See [docs/CLI.md](docs/CLI.md).
- **Sized for your screen and your eyes.** A Window size setting from 75% to 200% scales the whole window, text and buttons included, on top of your system's display scaling. Sizes that would not fit the screen are greyed out.

<div align="center">
<img src="./readmeAssets/app-settings.png" alt="Sunnify settings: download folder, window size, audio format and quality, filename style, sample rate, matching and lyrics" width="440" />
</div>

---

## How to use

1. **Copy a Spotify link** for a playlist, album, or track (the Share menu, or copy the URL from your browser).
2. **Paste it** into Sunnify.
3. **Pick a format and quality** in Settings, and choose where files should go (defaults to your Music folder, on Android to Download/Sunnify).
4. **Download.** Watch per-track progress; press Stop anytime.
5. **Queue more.** While a download runs, paste another link and press Enter to queue it; several links pasted at once queue together, and Stop clears the queue.

Your downloads land in a folder named after the playlist or album, tagged and ready for any music library.

---

## Build from source

Requires **Python 3.11+** (on Debian and Ubuntu, `python3-venv` as well). FFmpeg must be available (bundled in the prebuilt apps; otherwise install via Homebrew, your package manager, or PATH).

```bash
git clone https://github.com/sunnypatell/sunnify-spotify-downloader.git
cd sunnify-spotify-downloader
python3 -m venv .venv
source .venv/bin/activate
pip install -r req.txt
python Spotify_Downloader.py
```

On Windows, use Command Prompt, because Windows PowerShell blocks the activation script by default. Create the environment with `python -m venv .venv` and turn it on with `.venv\Scripts\activate`.

To produce a standalone app with [PyInstaller](https://pyinstaller.org/):

```bash
pip install pyinstaller
pyinstaller Sunnify.spec     # output in dist/
```

---

## Verify your download

Every release since 2.0.8 ships a verifiable supply-chain trail. Each binary carries **SLSA Build Level 3 provenance** binding it to the exact source commit and the isolated builder workflow, plus a CycloneDX SBOM and offline Sigstore bundles, all logged to the public Rekor transparency log.

```bash
# plain checksums, no extra tooling
sha256sum -c checksums.txt --ignore-missing

# cryptographic provenance (GitHub CLI)
gh attestation verify Sunnify-Linux --repo sunnypatell/sunnify-spotify-downloader
```

Full details and the threat model are in [SECURITY.md](SECURITY.md#release-integrity).

---

## How it works

Sunnify reads track metadata from Spotify's public embed pages (no authentication), finds the matching audio via a YouTube search through [yt-dlp](https://github.com/yt-dlp/yt-dlp), transcodes it to your chosen format with the bundled FFmpeg, and writes the tags and cover art with [Mutagen](https://mutagen.readthedocs.io/). If you turn on lyrics, it also looks each song up on [LRCLIB](https://lrclib.net). The engine is one pure-Python module ([`sunnify_engine.py`](sunnify_engine.py)) with three front ends: the PyQt6 desktop app and the CLI, packaged per platform with PyInstaller, and the Android app ([`android/`](android/)), written in Kotlin and running the same Python through [Chaquopy](https://chaquo.com/chaquopy/).

---

## Troubleshooting

These come up again and again. Each one links the issue where it was investigated in full.

### Audio quality

Every format is encoded from YouTube's best audio stream for the track: about 128 kbps AAC or Opus, with an encoder cutoff near 20 kHz. Your format and bitrate pick the conversion, not the source. A 320 kbps MP3 keeps as much of that stream as MP3 can, and FLAC or WAV keep all of it with nothing further lost (at 16 bit, since more would only make larger files), but no setting adds detail the stream never had. So a spectrogram (Spek) showing nothing above roughly 20 kHz, or Fakin' the Funk calling the file a transcode, is reading the source correctly. Sample rate is a separate setting: YouTube serves 48 or 44.1 kHz depending on the stream, and Settings can make MP3, FLAC and WAV files all one rate. See [#93](https://github.com/sunnypatell/sunnify-spotify-downloader/issues/93), [#116](https://github.com/sunnypatell/sunnify-spotify-downloader/issues/116).

### A different song was downloaded

A YouTube result is only accepted when its title matches the Spotify track, the artist appears in the title or is the channel that uploaded it, its length is within 30 seconds, and it does not name another cut of the song (a cover, live take, instrumental, remix, sped-up or 8D edit) unless the Spotify title does too; otherwise the track is skipped rather than guessed. Single tracks go through the same checks as playlists. **Use closest result if no match** in Settings trades that for coverage by falling back to the closest length, which is where covers and remixes get in. Songs saved that way are listed in `Closest results.txt` in the playlist folder, each with the upload it came from, so they can be checked by ear. A re-upload of the same recording with a voice tag over it can't be told apart by its metadata. If a song still comes down wrong with that setting off, open an issue with its Spotify link. See [#45](https://github.com/sunnypatell/sunnify-spotify-downloader/issues/45), [#52](https://github.com/sunnypatell/sunnify-spotify-downloader/issues/52), [#93](https://github.com/sunnypatell/sunnify-spotify-downloader/issues/93), [#145](https://github.com/sunnypatell/sunnify-spotify-downloader/issues/145), [#146](https://github.com/sunnypatell/sunnify-spotify-downloader/issues/146).

### Some tracks failed

The counter shows how many failed, and when a playlist or album finishes, `Failed downloads.txt` in its folder lists each one with the reason and its Spotify link (`sunnify.log`, under Settings, **Open logs folder**, or **Share log** on Android, has the full detail). Paste the same link into the same folder to retry: tracks already on disk are skipped, and the list goes away once everything is saved. See [#113](https://github.com/sunnypatell/sunnify-spotify-downloader/issues/113) and [#141](https://github.com/sunnypatell/sunnify-spotify-downloader/issues/141).

A track reported as not found on YouTube may still be there. An upload is only accepted when it passes the checks under [A different song was downloaded](#a-different-song-was-downloaded), so one whose title is spelled differently, or that runs more than 30 seconds longer or shorter than Spotify's cut, is skipped on purpose instead of guessed, and retrying rarely changes that. **Use closest result if no match** in Settings (`--loose-match` in the CLI) saves the closest upload for those tracks and lists each one in `Closest results.txt` in the playlist folder; it is off by default because the closest upload is sometimes a cover or a remix. See [#62](https://github.com/sunnypatell/sunnify-spotify-downloader/issues/62) and [#146](https://github.com/sunnypatell/sunnify-spotify-downloader/issues/146).

Two reasons are not about the song. `YouTube did not answer` means the search got nothing back: the connection dropped, or the network blocks YouTube, as many schools and offices do. `is on YouTube but not saved` means a match was found and YouTube did not hand it over; what follows is the reason it gave. Retry those later or from another network, and if every track says so, see the next section.

### Every track fails

YouTube keeps changing what it accepts, and an older copy of the engine underneath (yt-dlp) stops being able to answer. Update Sunnify: every release ships the current engine, and the release pipeline refuses to build on a stale one. `sunnify doctor` resolves a real YouTube stream the way a download does, so it tells you whether downloads work on this machine and whether a newer engine is out. From source, `pip install -U -r req.txt` does the same. See [#131](https://github.com/sunnypatell/sunnify-spotify-downloader/issues/131).

### YouTube is refusing this network

YouTube sometimes asks a whole network to prove it isn't a bot and then refuses every download from it. Another network usually clears it; otherwise use [YouTube cookies](docs/CLI.md#youtube-cookies). See [#95](https://github.com/sunnypatell/sunnify-spotify-downloader/issues/95), [#112](https://github.com/sunnypatell/sunnify-spotify-downloader/issues/112).

A rate limit is a separate refusal. After many downloads in a short time YouTube can stop serving a session for up to an hour; Sunnify says so once and lists each track left as `YouTube rate limit`. Wait, then paste the same link into the same folder: tracks already saved are skipped.

### Antivirus flags the Windows download

A few engines flag executables built with PyInstaller by how they are packaged rather than what they do, and every release is a new file to them. Compare the file's SHA256 with `checksums.txt` on the release page and check its provenance (see [Verify your download](#verify-your-download)). See [#102](https://github.com/sunnypatell/sunnify-spotify-downloader/issues/102), [#103](https://github.com/sunnypatell/sunnify-spotify-downloader/issues/103).

### A link says it's unavailable

Spotify serves an error page for private, removed, and region-locked items, and for every link in countries where it doesn't operate. Sunnify reports that instead of failing with a parser error. See [#94](https://github.com/sunnypatell/sunnify-spotify-downloader/issues/94).

### The window is too small to read, or too big for the screen

Settings has a **Window size** control from 75% to 200%. It scales the whole window, text and buttons included, on top of your system's display scaling, so a 4K monitor at 100% and a small laptop at 175% both get a card that fits and reads. Sizes that would not fit the current screen are greyed out, and a change applies the next time Sunnify opens (it offers to restart when nothing is downloading). If a size ever leaves the window larger than the screen, `sunnify config --set ui_scale=100` from a terminal puts it back. See [#64](https://github.com/sunnypatell/sunnify-spotify-downloader/issues/64), [#122](https://github.com/sunnypatell/sunnify-spotify-downloader/issues/122).

### Artist or discography links

Not supported: Spotify's public pages only list an artist's top 10 tracks. Paste each album link, or add the albums to a public playlist and paste that. See [#90](https://github.com/sunnypatell/sunnify-spotify-downloader/issues/90), [#114](https://github.com/sunnypatell/sunnify-spotify-downloader/issues/114).

---

<a name="legal-disclaimer"></a>
## Legal Disclaimer

### This is a student portfolio project, not a piracy tool

> **Sunnify was built solely as an educational demonstration of software engineering.** It exists to showcase technical skills for academic and portfolio purposes. The developer does not condone, encourage, or support copyright infringement or piracy.

It demonstrates desktop, Android and headless CLI development on one shared Python engine, public-API integration and reverse engineering, multi-threaded architecture, and a hardened CI/CD release pipeline. It is provided free of charge as an open-source educational resource, not for commercial use.

### Terms of use

By downloading, installing, or using this software, you agree that:

1. **Personal use only.** Use it for content you own, have purchased, or have explicit permission to download. Downloading copyrighted material without authorization may violate the law where you live.
2. **You are responsible for compliance** with the laws of your country, state, or region. Some jurisdictions permit personal/backup downloads; others do not.
3. **No warranty.** The software is provided "as is," without warranty of any kind.
4. **Limitation of liability.** The developer is not liable for any damages or legal consequences arising from use or misuse. You assume all risk.
5. **No endorsement of piracy.** This is a technical demonstration and must be used responsibly and legally.

### Acceptable vs. not

- ✅ Format-shifting music you have purchased elsewhere
- ✅ Personal backups of content you own
- ✅ Research into API design and audio processing, and learning software development
- ❌ Distributing copyrighted content
- ❌ Commercial use
- ❌ Any use where such downloads are prohibited

### DMCA & takedown requests

If you are a rights holder and believe this project infringes your intellectual property, email `sunnypatel124555@gmail.com` with details and I will respond promptly. This project complies with all valid takedown requests.

> **If you are looking for a tool to pirate music, this is not it.** Please support artists by purchasing their music or using authorized streaming services. Use this software responsibly and legally, or do not use it at all.

See [DISCLAIMER.md](DISCLAIMER.md) for the complete legal terms.

---

## Contributing

Contributions, ideas, and bug reports are welcome.

- Read [CONTRIBUTING.md](CONTRIBUTING.md) and the [Code of Conduct](CODE_OF_CONDUCT.md)
- Open issues with clear repro steps and logs where possible
- Keep PRs small and focused
- Security reports: see [SECURITY.md](SECURITY.md)

---

## Author

Created and maintained by **Sunny Jayendra Patel**. Questions or feedback: `sunnypatel124555@gmail.com`.

Licensed under a custom educational-use license. See [LICENSE](LICENSE).
