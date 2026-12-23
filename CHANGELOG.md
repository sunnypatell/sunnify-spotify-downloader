# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.11.1] - 2026-12-23

### Fixed
- **a full disk is named again.** since 2.11.0 every song failed with "audio conversion failed: Conversion failed!", because only the last line of the converter was kept. it now reads "No space left on device".
- **the closing line blames YouTube only when that is what happened.** since 2.11.0 one refused song in a long playlist was enough to be told to wait a few hours or use cookies. it now takes a tenth of the songs, and otherwise the line points to `Failed downloads.txt`.
- **a double click on Download no longer stops the run it started.** the first click turns the button into Stop, so the second one ended the run as "Download cancelled" and emptied a pasted queue.
- **songs an older version cut off are fetched again.** 2.11.0 stopped making short files, but one that 2.10.1 or older left behind still passed for saved. the converter's source file next to it gives it away, and it is replaced once the whole song is there. a `.webm` that holds a video is yours and stays.
- **songs that were never tagged get their tags on the next run.** a crash, a sign-out or a forced close could leave songs without a title and cover, and later runs skipped them. the next run over the same playlist adds them without downloading anything again, in the window and in the terminal.
- **songs with very long names save on Windows.** when folder and name together passed 259 characters, which classical titles do, the song failed on every run. the name is now shortened to fit.
- **a song that is in a playlist twice is one file.** the second one was saved again under another name. with track numbers in the names each keeps its own.
- **a playlist without songs says so.** one that holds only podcast episodes ended with "Download Complete!". it now says "No songs found in this playlist".
- **asking for another format in the same folder explains itself.** songs saved as mp3 are skipped when you switch to flac, and the run ended with "Download Complete!" and nothing new. it now says to use another folder for flac.
- **the queue hints fit the link field.** "Enter" was cut off at every window size, and the old hint stayed after Stop.
- **a link you pasted stays when the queue moves on.** it was wiped when the next link started, before you had pressed Enter.
- **the preview no longer shows the previous link's song** when the next link has none to show, because it is deleted, already saved or stopped early.
- **no coloured edges at 75 and 90 percent window size.** on a normal screen the soft shadow was drawn with coloured and black lines around the window and the cards. there is no shadow there now.
- **the failed list stays when Spotify listed only the first 100 songs**, and when no list can be written the closing line gives the reason itself.
- **an error inside the app costs one song at most.** a song that failed that way was not counted as failed, and an odd optional detail from Spotify could cost a whole song.
- **a quick second ctrl+c quits again.** 2.11.0 ignored it for half a second. only the Linux binary still waits, because its launcher repeats every press.
- **no copy of your cookies stays behind.** a forced quit, a kill or a closed terminal left the run's private copy of the cookies file in the temp folder.
- **`sunnify info` says when songs have no details.** songs Spotify gave no name for were listed as "Unknown Artist" with exit code 0. it now warns and exits with 1.
- **`sunnify status` counts missing songs right.** a song that was saved again under another name was still reported as missing.
- **`sunnify doctor` recognises expired cookies.** when YouTube refused with cookies loaded, it told you to set up cookies.
- **a flag before the command is a usage error.** `sunnify --json download ...` opened the window.
- **docs/CLI.md matches the program** on progress events, formats, exit codes and error codes.
- **(web) the page gives the right reason.** a timeout in Safari read "Fetch is aborted", a link the page refuses kept the previous link's message, and tracks Spotify gives no name for are now counted under the list.

## [2.11.0] - 2026-12-23

### Added
- **a long playlist starts saving right away.** every song past the 100th costs Spotify a request, and the app read the whole list before it saved anything: about a minute for 500 songs and eight for 3,000. songs are now saved while the list is still being read, and stopping early keeps what is there. the list is read only a little ahead of the downloads, because asking for it all at once is what made Spotify refuse songs of a long playlist, which then failed or lost their album and cover.
- **albums past 100 songs are listed in full.** Spotify's album page stops at 100 songs like its playlist page, so a longer album ended there and still said "Download Complete!". the rest now comes from the service long playlists already use, in order and across discs. if that service fails, the app says the list is incomplete.
- **the computer stays awake during a playlist.** Windows 11 goes to sleep after a few minutes without input, which stopped a long playlist part way. the app now holds that off on Windows and macOS while a playlist is running, and lets go when it ends. the screen can still turn off.
- **songs from an album link carry the album's own artist.** each song only named its own artists, so many players split an album with guests into several. the album artist is now tagged in every format. playlists and single songs are tagged as before, and songs already saved are not touched.

### Fixed
- **a song that was cut off no longer passes for a saved one.** when the app was killed, or a conversion failed half way, a short file with the song's name could stay behind, and every later run skipped it as done. songs are now made in a hidden folder and only get their name once they are complete.
- **closing the window during a playlist leaves no song without tags.** the window vanished while the rest kept downloading, with no tags and no cover, and later runs skipped those songs. it now finishes the songs in progress, tags them and closes. closing it again quits right away.
- **closing right after "Download Complete!" keeps the last songs' tags.** the last few were still being tagged and could end up without. the window now waits the moment they need.
- **scrolling through settings no longer changes them.** on Windows and Linux the mouse wheel over a choice switched the format or the quality and left the page where it was. it now scrolls the page.
- **a queue says which links need a look.** a private playlist or failed songs early in a queue were hidden behind the last link's "Download Complete!". it now ends with "Done, but check 1 of 4 links" and names each one with the reason.
- **a new download starts with a clean window.** a deleted playlist, or one that was already saved, kept showing the name, song and counter of the playlist before it.
- **settings changed in the terminal count while the window is open.** the window read its settings once, at launch, so the cookies message came back after its own advice was followed, and the next change in the window could undo the one from the terminal.
- **a blocked network is explained where the run ends.** when YouTube refuses the network or the session, the closing line now says so and what to do. it only counted the failed songs.
- **a YouTube captcha is called a block, not a removed song.** every song was listed as unavailable after three uploads were tried. it now gets the same message as the bot check.
- **"could not reach Spotify" replaces a Python error.** without a connection, or behind a VPN or firewall that blocks Spotify, the app showed the raw error of its network library.
- **a single song says why Spotify did not return it.** a song link answered only "Could not fetch track" when offline, rate limited or refused. playlists already gave the reason.
- **a song Spotify fails to name is not searched as "Unknown Artist".** when the page of a song past the 100th failed, YouTube was asked for a placeholder, and "Use closest result if no match" could save whatever came back. Spotify is now asked once more, and if that fails too the song is listed with its link and Spotify's reason.
- **songs whose whole title is in brackets are found.** "(sic)" by Slipknot and "[untitled]" by Neutral Milk Hotel were always skipped, because brackets are dropped before titles are compared and nothing was left. they are now compared by the words inside, which have to be all that part of the upload's title says.
- **two single songs with the same title no longer share a file.** with "song only" names the second one was taken for already saved. it now gets its own file, as in a playlist.
- **the failed list is right after a retry.** a second run listed 3 failures "of 200" when it had tried 3. a song without a match also gets a line on the setting that can save it anyway.
- **a stopped run lists its closest results.** `Closest results.txt` was only written when a run went to its end.
- **a lyrics service that is down no longer holds up every song.** each song waited for it in turn before it got its tags. after two timeouts in a row the app leaves it alone for a minute.
- **reasons for a failure are plain text.** in a terminal they could start with colour codes such as `[0;31mERROR:`, on screen and in `Failed downloads.txt`.
- **the filename preview shows the chosen format.** it always ended in .mp3.
- **settings can be used with a screen reader.** the checkboxes and choices were read out without a name.
- **the logs folder and links open on newer Linux systems.** the app passed its own older libraries on to the file manager and the browser, which then failed without a word, on Debian 13 for example.
- **the account name stays out of the log.** `sunnify.log` wrote every folder in full, and bug reports ask for that file in public. the home folder is now written as `~`. lines already in an older log keep it.
- **a settings file saved by Notepad no longer stops the app.** in another text encoding, `config.json` kept the window from opening or was ignored without a word.
- **`~` in a saved folder means the home folder.** after `sunnify config --set download_path=~/Music/X` the window saved into a folder called "~". a relative folder or cookies file is now also saved as the full path it named.
- **a folder with a percent sign works.** saving to a folder like "100% Hits" stopped every `sunnify` command with an error, the one that changes the folder included.
- **one ctrl+c is one ctrl+c on Linux.** a single press often counted as two and quit at once, with half saved songs and no summary. it now finishes the songs in progress first. a second press still quits right away.
- **`sunnify status` sees a running playlist.** without a folder it said idle, because a playlist locks its own folder inside the download folder. it now looks there too, and the JSON lists every one in `active_folders`.
- **`--quiet` still says what went wrong.** a run could end with exit code 1 and not a word. warnings now go to stderr next to the errors.
- **`sunnify config --set` fails when nothing was saved.** it showed the new value although the file could not be written. it now ends with exit code 3 and the code `config_not_saved`.
- **`sunnify doctor` tells the truth about settings and cookies.** it called a settings file it could not read fine, stopped with an error when the settings folder could not be made, and credited cookies it had just refused.
- **`--artist-first` works with "song only" names saved.** the flag was accepted and ignored.
- **a link without `download` gets an answer.** `sunnify https://open.spotify.com/...` opened the window and forgot the link. it now shows the command to use.
- **the install script keeps a version that works.** on a system too old for the newest one, `install.sh` replaced a working Sunnify with one that cannot start. it now tries the new one first.
- **the Windows install script is faster and leaves the terminal alone.** the progress bar of Windows PowerShell slows a large download down a lot, so it is off, and that terminal no longer stops at every later error.
- **(web) long playlists load.** a playlist of a few hundred songs got no answer at all, and kept every other visitor waiting. the page now shows what it could read in 25 seconds and says that the rest is missing.
- **(web) the page says why a link failed.** everything read "Failed to process playlist". it now tells a link without a public page, a rate limit and an unreachable server apart, and no longer shows the playlist before it.
- **(web) the page works with a keyboard and a screen reader.** songs in the list only took a mouse click, and several buttons had no name.

### Changed
- **FLAC files are about half the size.** they were written at 24 bit from a lossy source, which adds nothing that can be heard. they are now 16 bit.
- **the readme says which Linux versions the download runs on.** it needs Ubuntu 24.04, Debian 13, Fedora 39 or newer. older systems can run it from source, and those steps now work on Homebrew's Python, Debian and Ubuntu, where the first one stopped with an error.
- **the Windows command line is described as the file it is.** the readme said the app itself was the command line, which prints nothing in a terminal. it now names `Sunnify-Windows-CLI.exe`.
- **the bug form asks for what can be checked.** it sent app users to a script from the source tree. it now asks for `sunnify doctor` or the log file.
- **the release build notices a Windows app that crashes at startup.** the error box kept the app running, and the check took that for a healthy start. it now reads the app's own log.

## [2.10.1] - 2026-12-22

### Fixed
- **Homebrew checks for a new enough macOS before it installs.** the app has needed macOS 14.4 since 2.9.1, and the cask asked for nothing, so on macOS 13 `brew upgrade` could replace a working older version with one that cannot start. the cask now asks for Sonoma. Homebrew compares major releases only, so 14.0 to 14.3 still install and get macOS's own message. a test holds the cask, the readme and the app to one floor.
- **a playlist over 100 tracks says when Spotify did not list the rest.** Spotify's page carries a playlist's first 100 tracks and a second service lists all of them. when that service failed, the run ended with "Download Complete!" after 100 tracks as if there were no more. it is now asked three times, and if it stays down the 100 are kept and the status line says the rest are missing. the CLI ends with exit code 1, and `sunnify info` and the web client say so too.
- **everything after track 100 is listed in playlist order.** `sunnify info` and the web client showed those tracks in the order Spotify's answers arrived. track numbers in file names were right all along.
- **a request Spotify refuses is no longer blamed on the playlist.** HTTP 403 read "playlist may be private", but a private or deleted playlist is answered differently and already has its own message. it now says Spotify refused the request, and to wait or use another network.
- **a song's artists are tagged the same whichever link it came from.** in a playlist or album, Spotify puts a no-break space between artists, and that went into the tag. "The Weeknd, Gesaffelstein" from an album and from a track link looked alike, but a music library filed them as two artists. files already saved keep the tag they have.
- **the CLI keeps `warning` for things that went wrong.** the progress of a long listing was printed with the "!" of a failure and reached scripts as a `warning`. it is now a `progress` event.
- **the line that says how a run ended stays on the window.** "Done! 1 track failed, listed in..." was gone after a tenth of a second, replaced by "Tags added successfully", because the last song's tags are written after the run ends. the same happened to the notice about closest results that 2.10.0 added.
- **the number of failed tracks is readable.** "Songs downloaded 13 of 14 (1 failed)" was a little wider than its place in the window, so the end was always cut off. a run with failures now reads "Saved 13 of 14 (1 failed)".
- **the line under the link field is back on a Mac.** macOS keeps room above a push button, and since the window was rebuilt in 2.9.0 that pushed the link field 4 px out of its row, which cut its underline off.
- **the taskbar shows Sunnify's name and icon.** the window has no title bar, so nobody saw that its name was still "MainWindow", except in Alt+Tab, in the taskbar and from a screen reader. on Windows and Linux it was never given an icon either, so those places and the settings window showed the system's blank one.
- **songs with few plays are found far more often (#158).** each search ends in the word "audio", which favours the song over its music video. YouTube matches that word too, so for a little-played song all five results could be hits titled "(Official Audio)", and the track was reported as not found on YouTube. when no result passes the checks, the app now searches for the title and artist alone. over 2,400 tracks from 29 playlists that takes matches from 77% to 94%, most of it in lofi, piano, focus and new indie playlists. what an upload has to pass is unchanged, and a track that already matched keeps the same upload. reported by [@Gerstei](https://github.com/Gerstei).
- **"Use closest result if no match" waits for every search.** it saved the closest result of the first search, even when the next one had the song itself. and when the song was found but YouTube refused to send it, a later search could save another one in its place; that track is now left for the next run.
- **the second try at a refused download works again.** when YouTube refuses a track, the app asks once more as other YouTube clients. each of those had come to need something the app does not have, so the second try saved 1 of 9 test videos, and in lower quality. with the client yt-dlp added in november it saves all 9.
- **`--json` reads right in PowerShell.** PowerShell decodes what a program prints with the old OEM code page, so a script there got "Beyonc├⌐" for a title, and a path to a file that does not exist. on Windows the JSON is now plain ASCII with everything else escaped, which any parser turns back. elsewhere it is unchanged.
- **a song YouTube did not hand over is no longer called missing.** "not found on YouTube" was the answer to nearly everything: a dropped connection, a network that blocks YouTube, an age limit, a refused download. it is now kept for songs without a match. the others read "YouTube did not answer", or that the song is on YouTube but was not saved, with the reason YouTube gave.
- **the CLI says why a single song failed.** it named the song and stopped there, in text and with `--json`. playlists already gave the reason.
- **songs no longer lose their album to a Spotify page that fails.** the album comes from the song's page, and in parts of the US that page answers with an error for about 1 in 25 songs, which were saved without an album tag. the app now asks Spotify's own record of the song when the page fails.

### Changed
- **the download engine is yt-dlp 2026.12.12.** the cookie solver stays at yt-dlp-ejs 0.9.0, the version it expects.
- **urllib3 2.8.1**, for four advisories in how it reads streamed responses and forwards proxy headers. the app sets no proxy headers and only talks to its own services over verified TLS, so 2.10.0 is not at practical risk.
- **every app is built with Python 3.14.** Python 3.13 stopped getting Windows and macOS installers in october 2026, so an app built on it would miss the next security fix.
- **every app carries FFmpeg 9.1.** they had drifted apart: a development snapshot from june on Windows and Linux, 8.1.1 on an Intel Mac and 9.0.2 on Apple Silicon. each of the 16 format and sample rate combinations was converted on all four builds.
- **`sunnify` starts faster on a Mac.** the app waited for a file-open message from macOS that it has no use for. a command now starts in 0.6 seconds instead of 0.9 on Apple Silicon, and 1.1 instead of 1.5 on Intel.
- **the release build opens the window of every app.** on Windows and Linux only the command line was tried before a release, so a window that closed at once would have shipped. the build now stops on one, the way it already did for the Mac apps.
- **(web) the web client builds on Node.js 26 and its API runs on Python 3.14.** CI reads the Node version from the same field Vercel does, so both always build on the same one.
- **the weekly upstream check downloads a real song every time.** YouTube refuses most videos to GitHub's servers, so that check had been reporting itself skipped. it now uses one YouTube does serve there, and also fetches audio through the second-try clients, which it only knew by name before. the search check beside it opened the top result, which YouTube refuses there too; it now asks for the results alone.
- **the weekly upstream check covers the latest release too.** it only looked at main, which moves ahead of what people have installed, so a break in the released app alone would have gone unseen.
- **the weekly upstream check stops failing over one refused server.** YouTube refuses some of GitHub's servers every video, which turned two of the last five weekly runs red with nothing broken. it now asks from five servers and fails only when none of them gets through. one song whose page Spotify fails to serve no longer counts as a changed page either.

## [2.10.0] - 2026-12-18

### Added
- **a list of the songs saved from a closest result (#145).** with **Use closest result if no match** on, a track with no confident match is saved from the closest result by length, and until now only the log said which ones. `Closest results.txt` in the playlist folder lists each with its file, the upload it came from, how its length compares with Spotify's, and both links, and the status line says how many there are to check. the list follows the files across runs: a song leaves it once its file is deleted, and a list you delete only returns when a run adds to it. a single track says so on the status line instead. the CLI's `run_summary` carries `closest_titles` and `closest_list`. requested by [@Gerstei](https://github.com/Gerstei).

### Fixed
- **"Use closest result if no match" covers a match of another length (#146).** when the only upload with the right title and artist was more than 30 seconds off, the track was skipped even with the option on, so the setting that promises the closest result returned nothing. it now falls back to the closest length among everything the search returned, the way it already did when no title or artist matched. with the option off nothing changes: that track is still skipped. reported by [@arg387](https://github.com/arg387).
- **a track YouTube refused with its bot check says so.** the failed list and the per-track message read "not found on YouTube" for a track that was refused, because the download loop reported every cause the same way. they now read "YouTube blocked this network", which is what happened.
- **the bot-check notice only appears when a track was actually refused.** it fired at the first sign of the check, before the second set of player clients was tried, so it could announce that downloads were being refused for a track that then saved. it now waits until a track ends with nothing saved.
- **an age-restricted upload is not announced as a bot check.** YouTube's age gate opens with the same words, "Sign in to confirm", so one age-restricted result set off the notice about the whole network. the next acceptable upload was already tried in that case; only the false notice is gone.
- **a YouTube rate limit is reported as one, and stops costing three uploads a track.** when a session passes YouTube's hourly limit, yt-dlp reports "This content isn't available, try again later" for every video. that wording matched the check for an upload that is blocked or removed, so each track left in the playlist was tried on three uploads with two client sets, six requests against the limit that had just been reached, and then listed as "not found on YouTube". the limit is now recognised in YouTube's words and in yt-dlp's: the track is tried once, the failed list reads "YouTube rate limit", and one notice says to wait and run the same link into the same folder again, where the tracks already saved are skipped.
- **the version in the corner of the window has room for a longer one.** it sat in a fixed 50 px box. that holds a version like 2.10.0 in every font measured (41 px in Arial, 46 px in DejaVu Sans, which stands in for Arial on a stock Linux), but 2.10.10 would have lost its last digit there. the label now widens when its text needs it, and nothing moves for a version that fits.

### Changed
- **the download engine is yt-dlp 2026.12.6**, with the cookie solver it expects (yt-dlp-ejs 0.9.0). the two have to move together: yt-dlp refuses a solver of another version, which would break downloads with YouTube cookies. 2026.11.23 still worked when this was written; a release carries the newest engine that has been out for a week.
- **the weekly upstream check reads a gated runner correctly.** YouTube bot-gates GitHub's runner addresses on some weeks. the real download check knows the gate and reports itself skipped, but the raw search check beside it failed, which turned the run of 2026-12-04 red with nothing wrong. it now reads the same verdict; with no gate detected, a failure still fails.
- **the release gate holds the cookie solver to the engine.** yt-dlp refuses a challenge solver (yt-dlp-ejs) of any version but the one it pins, and only downloads with YouTube cookies run it. the gate checked the yt-dlp pin alone, and the fix it printed for a stale one moved yt-dlp alone: from the lock 2.9.1 shipped, that command gives yt-dlp 2026.12.12 with the 0.8.0 solver it rejects, and the gate passed it. it now reads the solver each yt-dlp release names on PyPI, refuses a lock with another, and prints the command that pins the right one.
- **a Qt minor is no longer crossed by the monthly dependency sweep.** Qt drops operating systems in minor releases: 6.12 dropped macOS 13, which 2.9.1 shipped without saying so, and 6.13 drops Windows 10. `PyQt6` is capped below 6.13 so the next one is a decision and not a side effect, and the readme gives the macOS floor as it has been since 2.9.1 (14.4).
- **the weekly upstream check looks at what Spotify sent back.** the Spotify client fills a gap instead of failing: a missing field becomes "Unknown Track", and a playlist stops at the 100 tracks the embed page lists when the service behind longer playlists refuses it. the check passed anything that did not raise, so a renamed field or a refused token would have reached everyone with the run still green. it now fails on a placeholder title or artist, on an empty listing, and on a 150-track playlist that comes back with 100, and a truncated playlist or a lost album tag fails the run instead of only being printed.
- **the macOS build is held to the macOS it declares.** every library in the app records the oldest macOS it loads on, and the Qt runtime in 2.9.1 raised that from 13 to 14.4 with nothing in the build noticing. the app now states its floor (`LSMinimumSystemVersion`, 14.4), which is what lets an older macOS decline to open it with a message instead of the app closing at launch, and the release build reads every library in the bundle and stops when one needs a newer macOS than that. run against the published bundles it reads 13.0 for 2.9.0 and 14.4 for 2.9.1, on Apple Silicon and Intel.

### Notes
- the readme's [troubleshooting](README.md#some-tracks-failed) says why a track that is on YouTube can come back as not found, and what **Use closest result if no match** trades to get it. it is the report that keeps returning (#62, #146), and the section the bug form points at did not cover it.

## [2.9.1] - 2026-12-11

### Added
- **a list of the tracks a playlist could not download (#141).** when a playlist or album finishes with failures, `Failed downloads.txt` in its folder lists each one with the reason and its Spotify link, and the status line says where it is. running the link again retries only those tracks, and a run that saves everything removes the list. a stopped run leaves it as it was. the CLI's `run_summary` carries its path as `failed_list`. requested by [@puntagaming](https://github.com/puntagaming).
- **a cover art size setting (#142).** Settings has **Cover art size**: 640 px, the default since 2.9.0, or 300 px, which is what Sunnify embedded before 2.9.0. some older players, Walkmans among them, show no art at 640 px. both are Spotify's own baseline JPEGs, so nothing is re-encoded. `--cover-size 300` does the same on the command line. reported by [@Choom-j4](https://github.com/Choom-j4).

### Fixed
- **long status messages are readable (#143).** the status line was one line ending in an ellipsis, so YouTube's bot-check notice stopped after five words with most of the card empty below it. it now wraps over the space down to the progress line, shown in full; only a message too long for even that ends in an ellipsis, with the whole text on hover and a right-click to copy it. a one-line status looks exactly as before. reported by [@Neopopulas](https://github.com/Neopopulas).
- **Settings opens at exactly the height it needs on Windows and Linux too.** a scrollbar on Windows and Linux takes width from the page, which wraps the hints onto more lines and keeps the bar needed once it appears, so 2.9.0 sized the dialog as if one were always there. that left a blank band of a line or two above the buttons on screens with room. the scroll area now judges whether it needs a bar at its full width, so the dialog fits exactly when there's room and scrolls when there isn't.
- **lyrics come without timing marks.** some LRCLIB records keep their synced lyrics in the plain-text field, and the "[00:17.09]" stamps went into the file at the start of every line. the stamps, word timings and "[ar: ...]" header lines are removed now, along with trailing spaces and runs of blank lines; section markers like "[Chorus]" stay. across 538 real lyrics from 21 countries' charts, one record had timing marks and 19 had stray whitespace, and nothing else changed.

### Changed
- **the apps carry Qt 6.12.1** (#140), up from 6.11, which no longer gets patches. the window was checked on it on all three systems. Qt 6.12 needs macOS 14.4 or newer, where 6.11 ran on 13: 2.9.0 is the last version built for macOS 13 to 14.3. this was not said at release and was added afterwards.
- (web) the web client's lint tooling moved to `minimatch` 11.0.10, past an advisory published on 2026-12-04 (GHSA-3924-r96c-gp9w). it only runs during development and never reaches the page.
- **the weekly upstream check covers lyrics.** it fetches a known song through the app's own LRCLIB client and fails if the text is missing or carries timing marks. lyrics fail soft in the app by design, so this is the only place a change at LRCLIB would show.
- **the release's CVE check covers the dependencies that are bundled.** it scanned an SBOM that lists only the built binaries, which a scanner cannot see inside, so it passed whatever the lock pinned. it now also scans the hash lock the binaries are built from, and a known-vulnerable pin stops the release. checked by hand against 2.9.0's lock when this was found: none of its 19 pins has a known vulnerability.

## [2.9.0] - 2026-11-29

### Changed
- **the preview panel is redesigned.** the cover is the panel now: full width, rounded, lifted off the gradient by a soft shadow, with an empty record sleeve until art arrives. under it sit the title, the artists and the release year, without the "Song :", "Released :" and "Artist :" form labels, and a progress line level with the card's. the gradient and the palette are the ones the window already had. a name too long for the panel ends in an ellipsis and shows in full on hover, and the full release date is on the year. the panel slides out in about a quarter of a second instead of a full one.
- **the window looks the same on macOS, Windows and Linux, in a light or a dark theme.** three things made it differ. no label set a text colour, so text was white in a dark OS theme and black in a light one, and neither reads across a gradient that runs from cyan to violet; text is white everywhere now. type was sized in points, which Qt draws a third larger on Windows and Linux than on macOS, so one fixed-size window carried two text sizes; it is sized in pixels at the size Windows and Linux already had, so text on macOS is larger than before. and the checkboxes, the progress bars, the cover frame and the settings gear were drawn by the OS, differently on each: on Windows the empty cover was a white square, the progress bars were hairlines, and the gear was a grey emoji instead of the navy the rest of the card's buttons use. the app draws all of them itself now.
- (web) **the web client runs on Next.js 16, React 19, Tailwind CSS 4 and ESLint 9.** Next 15's security support ends on 2027-01-31. the page looks the same: Tailwind 4 redefined its default palette, which shifted the brand green, so the previous colour values are pinned, and the result was compared against screenshots of the old build at desktop and phone widths. the move also removed the two packages behind the web client's time-boxed advisory ignores, so those are gone. proposed by [@HarryDotMYx](https://github.com/HarryDotMYx) in #126.

### Fixed
- **cover art is embedded at 640 px, not 300.** Spotify lists each cover at 64, 300 and 640 px, in an order that differs by page, and the first one of 300 px or more was taken, which for a track or an album is the 300 px copy. every file was tagged with that while the 640 px cover was on offer. the widest image listed is used now, for tracks, albums and playlists, in the app, the CLI and the web client. on the covers i measured it adds between 40 and 300 KB to a file, depending on how detailed the art is. files already downloaded keep the art they have.
- **Settings opens at the height its settings need.** the height was measured with the hints wrapped at a narrower width than they get, which left a blank band above the buttons on any screen the dialog fits (122 px on macOS). it is measured at the real width now, and on a screen too short for it the dialog scrolls as before.
- **long names and status messages on the card are no longer cut off.** a long song or playlist name wrapped into a box too short for it and showed as sliced half-lines, and a long status was cut mid-word with no way to read the rest. each is one line that ends in an ellipsis, with the full text on hover.
- **"Status" and "Download" have room on Linux.** their boxes were fixed in pixels, so where Linux substitutes a wider font for Arial the "Status" label lost its colon and "Download" filled its button edge to edge. both are measured from the font in use, and the counter and status values now start at the same place.
- **the preview shows the right cover.** a track without art kept the previous track's cover on screen, and art that arrived late could replace the current track's. the cover is cleared with each new track, and late art is dropped.
- **opening the preview mid-track shows that track** instead of an empty panel until the next one starts. art is still only fetched while the panel is open.
- (web) **the page fits a phone.** on every phone width the main column was wider than the screen (425 px on a 390 px phone once tracks loaded), and the page hides overflow, so the Fetch button, the progress bar and the track titles were cut off instead of scrolling. the grid column and the track list can now shrink, so titles end in an ellipsis and everything stays on screen. desktop is pixel-identical.
- (web) **a push whose last commit doesn't touch the web client still deploys it.** Vercel's ignore rule compared only the last two commits, so the 2.8.0 push skipped the production build; it now compares against the last deployed commit.

## [2.8.0] - 2026-11-29

### Added
- **optional lyrics, in every format (#130).** Settings has an "Embed lyrics" checkbox, and `sunnify download --lyrics` does the same from a terminal. each song is looked up on [LRCLIB](https://lrclib.net) (open, no key) and the plain-text lyrics are written into the file's tags: ID3 `USLT` for mp3 and wav, `©lyr` for m4a, `LYRICS` for flac and opus. off by default, since the artist and title are sent to that service. a text is only used when the title matches after ignoring case, accents, punctuation and trailing additions like "(Live)" or " - Remastered 2011", and the artist matches or starts with the same words, so a different song's lyrics never end up in a file. lookups follow [LRCLIB's client rules](https://lrclib.net/docs): a named, versioned client, one request at a time, and `Retry-After` honored on a 429. contributed by [@timokox](https://github.com/timokox).
- **drop a link on the window.** a link dragged in from a browser or the Spotify app behaves like a paste plus Enter: it starts a download, or joins the queue while one is running. Ctrl+, (Cmd+, on macOS) opens Settings.
- **a finished run asks for attention.** when the last queued download ends and Sunnify is not the active window, the dock icon bounces or the taskbar entry flashes. there is nothing to switch on.
- **`sunnify doctor` resolves a real YouTube stream**, cookies included, the way a download does, and reports yt-dlp's own reason when it can't. it also says when a newer yt-dlp is out. every other check could pass while every download failed (#131).

### Fixed
- **downloads with YouTube cookies work again (closes #131).** the binaries carried yt-dlp 2026.8.19, whose client set for a signed-in session is the one YouTube now answers with "The page needs to be reloaded", so every track failed for anyone using cookies. this release ships yt-dlp 2026.11.23. the pin had not moved since september and nothing checked it before 2.7.0 was cut; that was my miss, and the release pipeline now refuses to build on a stale one (see Changed).
- **another cut of a song is no longer accepted as the song.** an upload that names itself an instrumental, karaoke, cover, live take, acoustic or unplugged version, sped-up, slowed or 8D edit, or a language version is not a candidate unless the Spotify title or artists use that word too. the title check strips brackets, so these shared the title, the artist and often the exact length. replayed on live search results for 901 tracks from 21 regional charts, 2.7.0 picked another cut for 52 of them. 2.8.0 picks none, and together with the next two changes it finds a clean upload for 796 of the 901 where 2.7.0 found 735.
- **the artist's own channel counts as the artist.** art tracks ("Artist - Topic") and artists' own channels title an upload with the song name alone, so the artist check, which only read the title, turned them away at an exact length match.
- **single-track downloads go through the same matcher as playlists.** a single track link skipped the title and artist checks entirely and took YouTube's top hit; on 379 chart tracks that was another cut or a clip more than 30 seconds off 18 times. some single tracks that used to download something will now say not found: "Use closest result if no match" in Settings is the way to trade that back.
- **a blocked or removed upload no longer costs the track.** when the best match is blocked in your country, removed, private, members-only or age-gated, the next upload that passes every check is tried, up to three per track.
- **Arabic and Persian titles match across their spellings (#127).** alef wasla, alef maksura, teh marbuta, tatweel, farsi yeh, keheh and the heh forms fold to one letter each, and every script's digits read as ASCII, so "٢٠٢٦" and "۲۰۲۶" match "2026". on 40 chart tracks from Egypt and Saudi Arabia two more resolved, both the right song within a second of its length. contributed by [@mlubbad](https://github.com/mlubbad); the Persian folds and the script-general digits are built on top, following Lucene's Arabic and Persian normalizers.
- **opus and wav files are tagged.** both were skipped by the tag writer, so two of the five formats landed with no title, artist, album or cover while the readme promised tags for every format. opus gets Vorbis comments with the cover in `METADATA_BLOCK_PICTURE`; wav gets an ID3v2.3 chunk.
- **"Add Meta Tags" starts ticked and is remembered.** the box started unticked at every launch, so a desktop download left untouched had no tags or cover art. the CLI has always tagged.
- **the command line starts on a machine with no display libraries.** the released Linux binary died on `--version`, `doctor` and every other command with `ImportError: libGL.so.1` on a server or in a container, because the CLI imported the window toolkit at startup. the binary now needs nothing installed; from source on a minimal image it needs glib (`apt install libglib2.0-0`).
- **FFmpeg installed by winget is found even when winget left it off PATH (#125).** upgrading a portable winget package can drop its PATH entry without adding a link ([microsoft/winget-cli#6461](https://github.com/microsoft/winget-cli/issues/6461)), which left FFmpeg installed and invisible to a source install. discovery now also looks inside winget's own package folders. reported by [@arg387](https://github.com/arg387).
- **a percent sign in a song or playlist name stays literal.** the name went into yt-dlp's output template unescaped, so a title containing a template field was rewritten on disk and the track was reported failed with an orphan file left behind.
- **a damaged resume manifest no longer ends the run.** a line that was valid JSON but not a record raised out of the loader, and crashed `sunnify status` with a traceback. such lines are skipped.
- **names are shown as typed.** Qt renders a label that looks like HTML, and playlist names, titles and artists are written by whoever made the playlist. the window's labels are plain text now.
- **settings are saved atomically**, so a crash or a full disk mid-save leaves the previous file instead of a truncated one that loads as all defaults, and the update toast only ever opens a page of this repository.
- (web) **the metadata API refuses oversized request bodies with `413`** instead of reading them into memory, and the web client gives up on a request after 90 seconds with a message that says so.

### Changed
- **Python 3.11 is the floor.** 3.10 reached end of life in october 2026 and yt-dlp dropped it the same month, so a 3.10 install could only ever resolve an engine YouTube has since broken. this only affects source installs: every binary bundles its own Python 3.13. the test matrix is now 3.11 to 3.15.
- **the release pipeline refuses a stale yt-dlp.** before any build, the lock's pin is checked against PyPI: it has to be the newest yt-dlp that has been out for the 7-day cooldown. run against 2.7.0's lock and date, the check fails and names the release that was then 17 days old.
- **the Linux binary's CLI is smoke-tested in a stock container** during the release build, with no display libraries present.
- (web) Next.js 15.5.29 for the three november advisories, none of which was reachable here; standing security headers on every page of the web client; `nosniff` on every API response.
- the test suite runs in a throwaway home directory. it used to overwrite the developer's real settings file and append to the real app log.

### Notes
- deliberately not built: a setting for an external yt-dlp or custom extractor arguments (asked for in #131). a second engine the app did not ship cannot be vouched for by the release's provenance, and extractor arguments stop being right the moment YouTube moves again. the fix that lasts is keeping the shipped engine current, which the pipeline now enforces.
- from #126 by [@HarryDotMYx](https://github.com/HarryDotMYx): the single-track matcher gap, the tagging default, the percent-sign and manifest fixes, plain-text labels, atomic settings, the update-link check, the headless CLI, drag and drop, the finish alert, the Settings shortcut and the web hardening were all found or proposed there, and are reimplemented here one at a time with tests. not taken: the window rewrite and themes (the look is the product's, #41 and #49), translations (every string would need re-fitting in a fixed layout, for every release), a download history (the resume manifest and the log already record a run), and the package split. the move to Next.js 16 is being taken on its own, ahead of Next 15's end of security support on 2027-01-31.
- thanks to [@Gerstei](https://github.com/Gerstei) for #131, whose log and standalone yt-dlp comparison made the cause findable in one read.
- verified before shipping: 577 tests green (202 new) on windows, linux and macOS across python 3.11 to 3.15, each new fix confirmed to fail its tests when removed; the matcher replayed on live YouTube results for 901 unique tracks from 21 regional Spotify charts, 380 used to build it and 521 held out; real CLI downloads with lyrics read back by ffprobe and mutagen in all five formats; the real desktop window, offscreen, downloading a ten-track album with tags, covers and lyrics (nine tracks on the first pass and the tenth on resume, where YouTube's search had returned only extended mixes); a Linux x86-64 binary built from this code the way the pipeline builds it and run in a stock container with no display libraries, through `doctor`, `info` and a real download; the window and Settings rendered and inspected at 75 to 200% on macOS's own renderer and at 100 and 150% under an X server on ubuntu 24.04; all eleven upstream probes green on the new lock. binaries built with yt-dlp 2026.11.23 and yt-dlp-ejs 0.8.0 on python 3.13.

## [2.7.0] - 2026-11-13

### Added
- **window size, for small screens and tired eyes (closes #122).** Settings has a "Window size" control from 75% to 200% that scales the whole window, text and buttons included, on top of the system's own display scaling, so a 4K monitor at 100% and a small laptop at 175% both get a card that fits and reads. it rides Qt's global scale factor, the same machinery as the #64 high-dpi fix, so nothing in the fixed-pixel card can overflow the way a font-only control would. sizes that would not fit the current screen are greyed out, a change applies on the next launch, and Sunnify offers to restart on the spot when nothing is downloading. `sunnify config --set ui_scale=100` is the way back from a terminal if a size ever leaves the window larger than the screen; the CLI itself never opens a window. the readme has a [troubleshooting entry](README.md#the-window-is-too-small-to-read-or-too-big-for-the-screen).

### Notes
- deliberately not built: dragging the frame to resize. the card is a fixed composition, so a bigger frame would only add empty space, and reflowing it would mean rebuilding the UI that is kept on purpose (#41, #49).
- the restart of a packaged build starts a fresh PyInstaller instance (`PYINSTALLER_RESET_ENVIRONMENT=1`, library path restored): since PyInstaller 6.9 a onefile binary spawned from itself is otherwise a worker sharing the parent's unpacked files, which the parent deletes on exit.
- requested by [@perspektif](https://github.com/perspektif) (#122).
- verified before shipping: 375 tests green (21 new) on windows, linux and macOS across python 3.10 to 3.13, including a fresh process proving the saved size reaches the window's pixels at 2x on every OS and the relaunch proving it hands the next process the new size rather than the inherited one; the real entry point picking a saved 150% up from config on macOS and on ubuntu 24.04 under a real X server, with a live relaunch from a 150% process starting at 200% on both; the main window, settings, dropdown, restart prompt and update toast rendered at 75/100/150/200% on macOS's own renderer, and the window, settings and restart prompt at 100/150/200% under ubuntu's X server, all inspected. binaries built with yt-dlp 2026.8.19 and yt-dlp-ejs 0.8.0 on python 3.13.

## [2.6.0] - 2026-11-01

### Added
- **queue links while a download runs (closes #118).** paste another link and press Enter during a download and it waits its turn; several links pasted at once queue together. duplicates and non-Spotify links are refused, Stop clears the queue, and the link box shows how many are waiting. there's nothing to turn on, since it stays out of the way until used. the CLI stays non-interactive, and [docs/CLI.md](docs/CLI.md#download) shows the same thing as a shell loop in bash and PowerShell.

### Fixed
- **Enter no longer stops a download.** the link box's Enter key shared the Download button's handler, so pressing it mid-run cancelled the run. it now queues, and only the button stops.
- **two Sunnify windows, or the app and a terminal, can no longer download the same playlist at once.** only the CLI took a lock, so the desktop app could write the same folder in parallel and download every track twice (17 tracks produced 34 manifest entries). the lock now lives in the engine both of them share.
- **different playlists download side by side in separate terminals.** the CLI locked the whole output folder, so a second terminal was refused even for a different playlist. the lock now covers only the playlist folder being written.
- **two runs started at the same instant can't both take the lock.** the old check-then-write lock let both through in 97 of 100 simultaneous starts. the claim is now atomic, and a lock still being written counts as held. a lock left by a crashed run is still reclaimed automatically.
- **`download --json` always ends with `run_summary` once `run_started` is out**, as docs/CLI.md promised. a run that failed after starting used to end on its error envelope.

### Changed
- the run lock is `.sunnify.lock` inside each playlist folder (was `.sunnify-cli.lock` in the output folder), so `sunnify status <playlist folder>` names the active pid. `folder_locked` keeps its code and exit code 3, and now arrives after `run_started`, followed by `run_summary`.

### Notes
- deliberately not built: a cap on downloads across processes. it would need platform-specific locking with stale-slot recovery, and the queue removes the desktop app's reason to run several windows. parallel CLI runs stay an explicit choice, documented as heavier on YouTube's bot check.
- requested by [@AnsahMohammad](https://github.com/AnsahMohammad) (#118).
- verified before shipping: 354 tests green (19 new, with six of the guards proven by breaking them on purpose); a 40-round two-process race where exactly one process wins every round; real CLI runs with two terminals landing different tracks in one folder, a second run on the same album refused with `run_started`, `error` and `run_summary` and exit 3 while `sunnify status` from a third shell named the holder, and a Ctrl+C that left no lock behind; and the real desktop window, offscreen, downloading a link and then a queued one in order before going idle with no lock left. binaries built with yt-dlp 2026.8.19 and yt-dlp-ejs 0.8.0 on python 3.13.

## [2.5.1] - 2026-10-27

### Fixed
- **the Apple Silicon app no longer depends on Rosetta to convert audio.** its bundled FFmpeg was an Intel (x86_64) build, so every conversion on an M-series Mac ran through Rosetta: downloads failed outright on one that never installed it, and Apple has said [macOS 27 is the last release where Intel-only code runs on Apple silicon](https://developer.apple.com/news/?id=w5ngl9k2). the arm64 app now bundles a native arm64 FFmpeg 9.0.2 (static, Developer ID signed, SHA-256 pinned like every other FFmpeg the builds use), and the release build refuses to ship an FFmpeg that doesn't match the architecture it is building. the Intel app keeps its native x86_64 FFmpeg.
- **the certificate store the app ships no longer trusts a compromised authority.** certifi 2026.10.19 removes emSign ECC Root CA - G3, whose intermediate keys were compromised ([PYSEC-2026-4320](https://osv.dev/PYSEC-2026-4320)). every HTTPS request the app makes is checked against that bundle.
- **YouTube cookies must belong to youtube.com itself.** the cookies preflight accepted any domain ending in `youtube.com`, so a file holding only lookalike cookies passed as usable.
- **the format and quality hints in Settings say what the source allows (#116).** "flac and wav are lossless" read as a promise of studio audio; the hints now say FLAC and WAV keep YouTube's stream with nothing further lost, and that higher bitrates lose less of it rather than add to it. the readme's new [troubleshooting section](README.md#audio-quality) explains the rest.

### Changed
- **YouTube cookies work with Node.js 22+ as well as Deno.** Deno's runtime only gets fixes for about another year now that its team has joined Cloudflare, and the cookies path accepted nothing else. Sunnify now tries Deno, then Node, in yt-dlp's own order, and asks yt-dlp whether each version is supported, so an old Node is skipped up front instead of failing mid-run. `sunnify doctor` names the runtime in use, and the `deno_missing` error code is unchanged for scripts. [setup guide](docs/CLI.md#youtube-cookies).
- **Qt runtime 6.11.2** (with pyqt6-sip 13.13.0), which the hash lock had been holding back.

### Notes
- (web) already live, nothing to update: Next.js 15.5.28 for a critical unauthenticated RCE in the image optimizer ([GHSA-2464-fhr4-w9xw](https://github.com/advisories/GHSA-2464-fhr4-w9xw)) and a server-actions DoS, and the optimizer endpoint, which the web client never used, is now off entirely.
- builds: the Apple Silicon app is built on `macos-15`, since GitHub retires `macos-14` on Nov 2. the Linux build is pinned to `ubuntu-24.04` as `ubuntu-latest` moves to 26.04, because the binary needs at least its build machine's glibc, so the Linux requirement is unchanged.
- the readme has a [troubleshooting section](README.md#troubleshooting) covering the questions that keep coming back as new issues.
- verified before shipping: 335 tests green; real downloads in all five formats (FLAC converted to 44.1 kHz) through the app's own engine using the new arm64 FFmpeg, with tags written; a locally built Apple Silicon app passing the release workflow's macOS step as written and downloading through its bundled FFmpeg under a bare `PATH`, while the new architecture check rejects 2.5.0's x86_64 FFmpeg; TLS to Spotify, YouTube, GitHub and the FFmpeg hosts on the new certificate store; with cookies on, Node 24 picked when Deno is absent and Node 20 skipped as unsupported. binaries built with yt-dlp 2026.8.19 and yt-dlp-ejs 0.8.0 on python 3.13.

## [2.5.0] - 2026-10-15

### Added
- **YouTube cookies for networks YouTube gates (closes #112).** when YouTube asks a whole network to prove it isn't a bot it refuses every download from it, and until now the only way out was another network. `--cookies FILE` (or `cookies_file` in `config.json`, which the desktop app reads too) hands yt-dlp the cookies of your own logged-in YouTube session. a logged-in session only gets player variants that need a JavaScript challenge solved, so the builds now bundle yt-dlp's challenge solver (`yt-dlp-ejs`), which yt-dlp runs in Deno's sandbox; Deno is found on `PATH` or in its default install spots, so a Finder-launched app finds it too. the file is only ever read: yt-dlp rewrites its cookie file and downloads run in parallel, so every request gets a private copy of the valid cookies that is deleted afterwards, and malformed lines are dropped without being echoed. a missing or malformed file stops the run as `cookies_unusable`, a missing Deno as `deno_missing`, and `sunnify doctor` checks both. setup in [docs/CLI.md](docs/CLI.md#youtube-cookies).

### Fixed
- **(web) malformed request bodies get a 400, not a 500 (#111).** the metadata API answered 500 to malformed JSON, JSON arrays and non-string URLs; it now answers 400, and a URL wrapped in a list is no longer coerced into a valid-looking one.
- **(web) webclient dependencies patched.** next 15.5.27, sharp 0.35.5, source-map-js 1.2.2 and postcss-selector-parser 7.1.6 clear five advisories, two of them high; tailwind's built CSS is byte-identical before and after.

### Notes
- deliberately unchanged: without cookies, nothing about how sunnify talks to YouTube changes. no JavaScript runtime is enabled on that path even when Deno is installed, so the client set is exactly 2.4.3's, and the matcher and the retry client set are untouched.
- reported by [@Ryukomat44](https://github.com/Ryukomat44) (#112), who also confirmed with stock yt-dlp that a logged-in session plus Deno downloads on the gated network; the request-body fix is [@coreyschafer02](https://github.com/coreyschafer02)'s (#111).
- verified before shipping: 329 tests green (15 new; the private copy, the untouched anonymous path, the silent load and the desktop preflight each fail their test when removed); real downloads through the source tree with and without cookies, where Deno on `PATH` is never spawned without cookies and, with them, the solver runs for the exact client set a logged-in session gets, the cookie file stays byte-identical and no temporary copy is left behind; a locally built macOS app with the solver bundled, finding Deno under a bare `PATH` and running the sandboxed solve. the weekly upstream probe gained a guard that fails when the bundled solver drifts from the version yt-dlp expects. binaries built with yt-dlp 2026.8.19 and yt-dlp-ejs 0.8.0 on python 3.13.

## [2.4.3] - 2026-10-05

### Fixed
- **playlist downloads now get the album tag (closes #104).** Spotify's playlist feed returns no album for any track, while the single-track endpoint returns it, which is why the same song tagged correctly on its own and came down album-less inside a playlist. the per-track enrichment fetch that already existed for cover art now also carries album and release date, and runs whenever any of the three is missing rather than only when the cover is. no extra network cost in practice: the playlist and spclient feeds supply none of the three, so that fetch was already firing for every track.
- **the Homebrew cask no longer warns on every install (closes #106).** `postflight` is deprecated and rejected in official taps, so `brew install`/`upgrade` printed a deprecation notice pointing at the tap. migrated to [`postflight_steps`](https://docs.brew.sh/Cask-Cookbook) with the quarantine strip expressed as a structured `run` step, keeping `must_succeed: false` so a failed `xattr` can never abort an install. the documented install is now the full cask name, `brew install --cask sunnypatell/sunnify/sunnify`: Homebrew 7 refuses a third-party cask by its short name until the tap is trusted, and naming it in full is what trusts it for later upgrades.

### Notes
- reported by [@datre9](https://github.com/datre9) (#104) and [@vv371](https://github.com/vv371) (#106).
- verified before shipping: 309 tests green; the album gap reproduced against live Spotify (playlist feed returns `album=None`, single-track returns the real name) and the fix confirmed end to end with real downloads carrying album and year, then on the shipped binary against a 50-track playlist (50 of 50 with album and year). the cask was install-tested on isolated copies of Homebrew 7.0.8 and 6.0.16, the oldest release that supports the stanza: the legacy block prints the warning, the migrated one does not, and quarantine comes off every file in the app. the YouTube matcher is untouched. binaries built with yt-dlp 2026.8.19 on python 3.13.

## [2.4.2] - 2026-09-08

### Fixed
- **a run that saved nothing no longer looks like a run that worked (#100).** the counter ticks once per finished track whether it passed or failed, so a fully failed playlist read `Songs downloaded 66 of 66`, the one-time star prompt fired off that count, and `ScraperThread` then overwrote the scraper's honest `Done! N track(s) failed` with a generic `Scraping completed.` on the same label. the counter now subtracts failures and names them, the star prompt only fires when something actually landed, and the terminal status is left alone.
- **non-mp3 formats silently overwrote same-titled tracks (#100).** `_compose_filename` hardcoded `.mp3` while the file landed with its real extension, so the exists-check and the resume manifest's ownership map both looked for a path that never exists on flac, m4a, opus, or wav. that quietly disabled the same-title collision guard added in 2.3.0 for every format except mp3: two different songs called "Home" resolved to one file and the second overwrote the first. it also made crash recovery re-download a whole folder. verified across mp3/flac/m4a/opus, with real downloads and tag checks.
- **FFmpeg is now checked before a run starts, not discovered through a failed download.** the GUI blocks with the install command for the platform it is actually running on, and detection additionally looks where the windows package managers put their shims, read from each tool's own env var so a relocated install still resolves. the shipped binaries bundle FFmpeg and never reach any of this; it is the run-from-source path that was failing confusingly.

### Notes
- found and diagnosed by [@urgorri](https://github.com/urgorri) in [#100](https://github.com/sunnypatell/sunnify-spotify-downloader/pull/100), whose commit is preserved in this release. the youtube matcher is deliberately untouched: it is byte-identical to 2.4.1 and its selector behaviour was diffed against the previous release before shipping.
- verified before shipping: 308 tests green (20 new covering the data-loss case per format, crash recovery, counter accuracy including the reported `66 of 66`, star-prompt suppression, and the ffmpeg preflight); real single-track downloads in mp3, flac, and m4a landing tagged audio with correct extensions and working resume; the GUI exercised offscreen for every counter state; 10/10 upstream checks. binaries built with yt-dlp 2026.7.4 on python 3.13.

## [2.4.1] - 2026-08-31

### Fixed
- **a failed single-track download no longer reports success (#93 triage).** `scrape_track` told the UI about the error but never recorded it, so `run_summary` said `failed: 0` and the CLI exited `0` with nothing on disk. Both failure paths (an exception, and yt-dlp reporting success while writing no file) now record the track, which is the same untrue machine-readable output fixed for playlists in 2.2.1, still live on the single-track path.
- **region-locked, private, and removed links now say so (closes #94).** Spotify serves its own error page for those, and for every link in countries it has withdrawn from; the parser reported `Could not find entity in embed page. pageProps keys: [...]`, which told the user nothing. Content pages carry `state` and the error page carries `status`, so the two are now told apart and raise `ContentUnavailableError` with the actual reason. The distinction is pinned by a test and probed daily, because it is exactly the kind of shape that changes upstream without warning.
- **a YouTube network block is now explained once, in words (closes #95).** When YouTube asks a network to prove it is not a bot it applies that to the whole IP, so every track failed separately with a generic message and the real cause never surfaced - a 66-track playlist produced 66 unexplained failures. The first blocked track now emits one message saying YouTube is gating the network, that it is the IP rather than Sunnify, and to try another connection.

### Added
- **the upstream probe finally runs on a schedule.** `scripts/check_api_status.py` has been in the repo for months with nothing invoking it, so every upstream change it was written to catch was found by a user filing an issue instead. A daily [scheduled workflow](.github/workflows/api-status.yml) now runs it and fails loudly.
- **three staleness guards in that probe**, each covering a path that degraded silently: a real end-to-end download through `MusicScraper`'s own code (not a copy of the strategy, so the check cannot drift from the app), a check that every YouTube retry client is still one yt-dlp ships, and a check that Spotify's unavailable-page detection still tells itself apart from real content without false-positiving on healthy pages.
- **the YouTube retry client set is now validated at runtime.** YouTube retires client names and yt-dlp follows; naming a dead one is a hard extractor error, so retired names are dropped with a warning naming them, and the retry falls back to yt-dlp's maintained defaults rather than failing.

### Notes
- deliberately unchanged: the YouTube matcher. Reports of a wrong take or a lower bitrate than requested (#93) are the source's ceiling and matching imprecision, not a fault - YouTube's best audio for a track measures ~128 kbps, so a 320 kbps file is a transcode of it, and the strict title/artist/duration selector from 2.0.9 plus the opt-in "use closest result if no match" toggle remain the deliberate middle ground. Tightening it further trades away tracks that currently succeed.
- the retry client set was measured rather than assumed before being kept: each client alone, yt-dlp's defaults, and a capability-derived alternative all fail to download videos the set as a whole recovers, so it stays as-is with a guard rather than being "modernised" into a regression. verified before shipping: 288 tests green (14 new), real single-track and album downloads landing tagged 320 kbps audio with correct exit codes, the unavailable-page path reproduced against live Spotify and the block notice against the verbatim error text from #95's log, and all ten upstream checks green. binaries built with yt-dlp 2026.7.4 on python 3.13.

## [2.4.0] - 2026-08-24

### Fixed
- **the headless CLI now prints on Windows (closes #92).** a single Windows `.exe` is linked for exactly one subsystem - `/SUBSYSTEM:WINDOWED` (no console when the GUI is double-clicked) or `/SUBSYSTEM:CONSOLE` (the shell waits and stdout reaches the terminal), never both - so the windowed binary that ships the GUI printed nothing and exited 0 when run as `sunnify <cmd>` in a terminal. attaching to the parent console can't fix it ([a windowed process doesn't make the shell wait](https://learn.microsoft.com/en-us/windows/console/attachconsole)) and [`console=True` + `--hide-console` is unreliable on Windows 11 / Windows Terminal](https://github.com/pyinstaller/pyinstaller/issues/8022), so every Windows release now also ships `Sunnify-Windows-CLI.exe`: a console-subsystem build from the same spec, same `Analysis`, and same entry code - [pyinstaller's own two-executable answer](https://github.com/pyinstaller/pyinstaller/issues/6244), the `python.exe`/`pythonw.exe` model. the `iwr | iex` installer puts it on PATH as `sunnify`; the double-click GUI download is byte-for-byte unchanged, and macOS/Linux have no subsystem split so they were never affected and don't change.
- **CLI output no longer crashes on a legacy Windows code page.** the `✓`/`»`/`→` glyphs `doctor` and download progress print raised `UnicodeEncodeError` whenever stdout was a redirected pipe or a cp1252 console; stdout/stderr are now forced to utf-8 with `errors="replace"` ([PEP 528](https://peps.python.org/pep-0528/)), so a glyph degrades to `?` at worst and a run never aborts. guarded to Windows only.

### Notes
- both fixes were reproduced before fixing (the shipped windowed binary printing nothing when run bare; the exact `UnicodeEncodeError` under a forced cp1252 pipe) and re-verified on the compiled binaries: `Sunnify.exe` stays `/SUBSYSTEM:WINDOWED`, `Sunnify-Windows-CLI.exe` is `/SUBSYSTEM:CONSOLE`, `doctor` renders clean under cp1252, and a real `download --json` lands a track and terminates on `run_summary`. the new binary is built, smoke-tested, and attested inside the reusable release workflow exactly like every other asset, so SLSA Build L3 provenance and the SBOM + checksum coverage are unchanged. full cli suite green. binaries built with yt-dlp 2026.7.4 on python 3.13.

## [2.3.0] - 2026-08-09

### Added
- **filenames can now be song title only (closes #91).** a third naming option alongside track-number prefixes and artist-first: "Song title only" drops the artist from the filename while every tag (artist, album, year, cover art) is still written, for players like MusicBee that render metadata and make the filename artist redundant. available in Settings and as `--title-only` in the CLI (the settings registry generates both from one definition; explicitly passing `--title-only --artist-first` together is a typed usage error since a title-only filename has no order). in Settings the three naming shapes present as one "Filename style" pick-one control with a live preview of the resulting filename, and the dialog now opens clamped to the screen with a scrolling settings column so small laptops and windows dpi scaling never push the buttons off-screen.
- **same-title tracks can no longer collide, in any naming mode.** two different songs called "Home" were always able to collide under rare sanitization overlaps; title-only makes it common, so the collision guard grew three defenses: filename claims are case-folded (macOS and Windows filesystems treat "Home.mp3" and "home.mp3" as the same file), the resume manifest's id-to-file ownership map is consulted so a later run downloading a different same-titled track suffixes a short id instead of skipping against the wrong file, and the map updates live during a run so a sequential collision inside one playlist is caught too. crash recovery (files present, manifest lost) still skips instead of re-downloading.

### Changed
- **build toolchain bumps in the release lock** (pyinstaller 6.22.0, setuptools 84.0.0); app dependencies unchanged.

### Notes
- naming changes apply to new downloads; files already on disk keep their names, and switching modes re-downloads nothing because resume is id-based (verified live: a title-only album re-run with default naming skipped all 9 tracks). copyright year range refreshed to 2024-2026. verified before shipping: 270 tests green (16 net new: naming matrix, collision battery incl. case-folding and cross-run ownership, unicode and empty-title fallbacks, filename-style mapping, preview, and screen-clamp round-trips), real album downloads in both naming modes with tag verification, and the settings dialog visually inspected at natural and squeezed sizes. binaries built with yt-dlp 2026.7.4 on python 3.13.

## [2.2.1] - 2026-08-06

### Fixed
- **playlist and album CLI runs now report what actually happened.** the engine's per-track completion signals are emitted from download worker threads; without the GUI's qt event loop those queued signals were silently dropped, so `--json` runs emitted no `track_done`/`track_skipped` events and `run_summary` claimed `landed: 0, skipped: 0` while the files themselves downloaded fine. signal connections are now direct (the NDJSON emitter was already lock-guarded), and a new `resume_skipped` engine signal feeds manifest-resumed tracks into the summary - they're filtered before the rate-limited metadata fetch by design, so they never reach the per-track path. single-track runs were never affected, and the GUI was never affected (its event loop delivered everything all along).

### Added
- **mistyped commands error instead of silently launching the GUI.** `sunnify downlaod <url>` now exits 2 with `did you mean 'download'?` (case-insensitive); bare-word argv is treated as a command attempt while launcher argv (`-psn_*`, file paths) still falls through to the app.
- **`sunnify help [command]`** works git-style.
- **`sunnify doctor` reports release status.** a `version` check says whether a newer release exists (with the release page link), names github's unauthenticated rate limit instead of a bare http code, and never fails the run - headless commands still make no network calls you didn't ask for.
- **`--help` links the hosted [CLI reference](https://github.com/sunnypatell/sunnify-spotify-downloader/blob/main/docs/CLI.md)** instead of a repo-relative path that means nothing next to a downloaded binary.

### Changed
- **monthly dependency bumps ride along in the shipped binaries** (certifi 2026.7.22, charset-normalizer 3.4.9; yt-dlp stays 2026.7.4).

### Notes
- verified before shipping: 26 cli tests green (5 new dispatch tests); the full cli surface driven empirically against live services - every url form (`spotify:` uris, `intl-xx` links, playlist/album/track), all five formats with tag/artwork/sample-rate verification, config precedence (flag > saved > default), interrupt/resume/repair cycles, folder locking with stale-pid recovery, crash recovery rebuilding the manifest with zero re-downloads, and every captured ndjson line parsing clean with `run_summary` always the terminal event. binaries built with yt-dlp 2026.7.4 on python 3.13.

## [2.2.0] - 2026-07-27

### Added
- **every binary is now also a headless CLI (#81).** `sunnify download <url>` drives the exact GUI engine - same matcher, naming, tag writer, resume manifest, and `config.json` - with zero drift possible: the CLI constructs the app's own scraper, and a settings registry (single source of truth) generates its flags, so a future app setting reaches the CLI with no CLI changes. commands: `download`, `info`, `status`, `config`, `doctor`; NDJSON progress events and typed error envelopes for scripts and AI agents per the [command line interface guidelines](https://clig.dev/); meaningful exit codes; per-folder pid lock; graceful ctrl+c. full reference in docs/CLI.md.
- **`sunnify` lands on PATH through every existing channel.** the homebrew cask symlinks it ([`binary` stanza](https://docs.brew.sh/Cask-Cookbook#stanza-binary)); new `scripts/install.sh` (curl | sh) and `scripts/install.ps1` (iwr | iex) install user-scope with zero prompts and zero elevation, verifying the release asset's sha256 against `checksums.txt` before installing; `pipx install git+...` works via the new packaging metadata. all binary installs route through github release assets, so the readme's download badge keeps counting every channel.
- **releases now smoke-test both personalities.** the pipeline runs `--version` and `config` on every freshly built binary (all four platforms) before it can be attested and shipped - inside the same reusable workflow, so slsa l3 provenance is unchanged.
- **cli runs leave the same forensic trail as the app.** shared rotating session log, `cli invoked` + exit-code markers around every run, and the same signal forensics: a SIGTERM'd cli run logs `terminated by signal <NAME> (cli)` before dying with default semantics - verified by killing a mid-flight download.

### Changed
- **yt-dlp 2026.6.9 -> 2026.7.4 in shipped binaries.** youtube extraction moves fast; verified live (matcher search + full cli download) before locking.

### Notes
- verified before shipping: 249 tests green (21 new cli tests incl. registry-parity guards); real downloads through both the source tree and the ci-built frozen binary (human + `--json` modes, resume, flac, `status`, `doctor`); the gui's no-argument launch proven byte-identical offscreen; installers shellcheck-clean and prompt-free by design; a full pipeline dry-run built all four binaries green with the new cli smoke before this release was cut. binaries built with yt-dlp 2026.7.4 on python 3.13.

## [2.1.1] - 2026-07-13

### Added
- **filename order is now a setting: "Artist - Song" instead of "Song - Artist" (closes #77).** a checkbox in Settings swaps the two components in every naming path (playlist, single track, and the duplicate-name collision guard), composing with the track-number prefix (`01. Artist - Song.mp3`). both parts still go through the same cross-platform sanitizer documented against the [windows naming rules](https://learn.microsoft.com/windows/win32/fileio/naming-a-file) and [posix pathname rules](https://pubs.opengroup.org/onlinepubs/9699919799/basedefs/V1_chap03.html), so the swap cannot change path safety - verified with an adversarial battery (reserved device names, trailing dots, control chars, emoji, 300-char titles) in both orders.
- **sample rate is now a setting: auto (source), 44.1 kHz, or 48 kHz (closes #80).** youtube audio is 48 kHz, so flac/wav rips came out 48 kHz with no way to get cd-standard 44.1; the new selector rides yt-dlp's [`postprocessor_args`](https://github.com/yt-dlp/yt-dlp#post-processing-options) into ffmpeg's `-ar`. deliberately scoped to the formats that always transcode (mp3/flac/wav): opus is [48 kHz-only by codec design](https://datatracker.ietf.org/doc/html/rfc6716#section-2), and m4a may stream-copy an aac source (where ffmpeg silently ignores `-ar`), so both grey the selector out instead of sometimes-working.
- **the macOS Intel binary is back: `Sunnify-macOS-Intel.zip` (closes #79).** intel builds were dropped in 01c241e5 on the mistaken premise that rosetta covers intel macs - rosetta 2 only translates x86_64 to apple silicon, never the reverse, so intel users on macOS 15 (the [last macOS for intel hardware](https://support.apple.com/en-us/120282)) got "not supported on this type of Mac" while the readme still claimed intel support. builds now run natively on github's [`macos-15-intel` runner](https://github.com/actions/runner-images/issues/13045) against [qt 6.11's supported x86_64 target](https://doc.qt.io/qt-6/supported-platforms.html), with the same hash-locked deps, sha-pinned ffmpeg, and slsa l3 attestation as every other binary. the homebrew cask now picks the right architecture automatically. intel builds ride github's final x86_64 image (supported into august 2027), carrying intel macs through the rest of their supported life alongside apple's own timeline.
- **every macOS build must now boot before it ships.** the release pipeline launches the freshly built app headless on the build runner and fails the release if it dies within 10 seconds - the exact gate that would have caught arm64-only binaries being served to intel users.
- **a signal death now leaves a forensic line in the log.** historical "the app died right after launch, no session-end, nothing in the log" reports were untraceable: a default-action SIGINT/SIGTERM skips atexit and every hook. the app now logs `terminated by signal <NAME>`, flushes, and re-raises under `SIG_DFL` - identical instant-kill behavior (verified: no hang at any timing from 0.15s to 2.5s after launch), but the next mystery kill names its killer.

### Fixed
- **non-latin tracks download again: cyrillic, greek, cjk, indic (closes the #77 report "files with cyrillic in the name don't download").** the youtube match normalizer collapsed every non-latin title to an empty string, so even a character-identical youtube upload was rejected and the track skipped. normalization now keeps letters, digits, and combining marks from any script (category-based per [unicode's general categories](https://www.unicode.org/reports/tr44/#General_Category_Values) - marks must survive or distinct indic words collapse into the same consonant skeleton), and a fully non-latin artist no longer arms the artist gate against romanized uploads. latin matching is byte-identical to before - proven by a 100,000-case fuzz against the old implementation and pinned in tests - so the #52 wrong-audio safeguard is untouched.

### Notes
- verified before shipping: 228 tests green; the exact reported scenario reproduced first (identical cyrillic title rejected by the matcher, live) and re-verified fixed end-to-end with real downloads landing `Группа крови - Кино.mp3` and a 44.1 kHz flac confirmed by ffprobe; an x86_64 build was produced and boot-verified locally under rosetta before the ci intel job was written; the full pipeline (all four binaries) dry-ran green on a throwaway rc tag before this release was cut. binaries built with yt-dlp 2026.6.9 on python 3.13.

## [2.1.0] - 2026-07-02

### Changed
- **the ui framework moved from qt 5 to qt 6 (PyQt6 6.11).** qt 5 has been end-of-life for open-source users, so the app now runs on a maintained framework with current security fixes. the port follows [riverbank's documented pyqt5→pyqt6 differences](https://www.riverbankcomputing.com/static/Docs/PyQt6/pyqt5_differences.html) (scoped enums, `exec()`, `globalPosition()`) and [qt's own porting guidance](https://doc.qt.io/qt-6/portingguide.html); qt 6's always-on [high-dpi scaling](https://doc.qt.io/qt-6/highdpi.html) replaces the manual attributes while the `PassThrough` rounding policy from the #64 fix stays explicit. no visual or behavioral changes intended - the ui is the same gradient card, verified pixel-by-pixel (see notes).
- **the pyqt5-qt5 windows wheel pin is gone for good.** pyqt5-qt5 published no windows wheels after 5.15.2, which forced a hand-maintained per-platform pin and a dependabot ignore (and caused real breakage in #70); pyqt6-qt6 ships current wheels on all three platforms, so the pin, the ignore, and the guardrail note are all deleted.
- `Template.py` was ported by hand (imports, scoped enums, and integer font weights to [qt 6's opentype weight scale](https://doc.qt.io/qt-6/qfont.html#Weight-enum)); it is deliberately not regenerated from the stale `Template.ui`.

### Fixed
- **closing the app no longer records itself as a crash.** the window's close button called `sys.exit()` inside a qt slot, which raised `SystemExit` into qt's exception hook and wrote a `CRITICAL uncaught exception` to the log on every normal close, with no clean session-end - so the logs read as if the app kept crashing. it now leaves the event loop the [documented way](https://doc.qt.io/qt-6/qcoreapplication.html#quit) (`QApplication.quit()`), and an intentional `SystemExit` is treated as a clean exit, not a crash.
- **the "Show Preview" panel no longer crashes on qt 6.** its slide animation referenced `QEasingCurve.InOutQuad`, which is `QEasingCurve.Type.InOutQuad` under qt 6's scoped enums - it would have aborted on the first click. new interaction tests now drive the animation, the frameless-window drag, and the close path so this class of enum regression can't hide behind a green suite again.

### Notes
- verified before shipping: 213 tests green under pyqt6 across python 3.10-3.13 on all three OSes; every dialog and the main window rendered at 1x/1.5x/2x on macos, windows, and linux and compared against the pyqt5 baselines (identity preserved, including the linux font-substitution case); every button, dialog, animation, and the drag handlers exercised headless with zero enum failures; close and ctrl+c both verified to exit cleanly with a proper session-end log; and a full release-pipeline dry-run built and attested all three platforms before this release was cut. binaries built with yt-dlp 2026.6.9 on python 3.13.

## [2.0.15] - 2026-07-02

### Changed
- **python floor raised to 3.10; binaries now bundle python 3.13.** 3.9 hit end-of-life in october 2025 and only ever applied to source installs - every shipped binary has always bundled its own interpreter, so binary users are unaffected. 3.10 keeps ubuntu 22.04 LTS source installs working. release, lint, and lock-check CI moved from 3.11 to 3.13; the test matrix is now 3.10-3.13 across all three OSes.
- **mutagen 1.47 -> 1.48.1 in shipped binaries** (the eol-3.9 back-pin retired). tag writing verified unchanged: the byte-level id3v2.3 suite passes against 1.48.1.
- **pytest 8 -> 9 in ci** (same retired pin); clears the last python-side security advisory (GHSA-6w46-j5rx-g56g).
- **(web) backend runtime bumped from an unpatched python 3.11.0 (oct 2022) to 3.13.14** on render.
- **(web) dead `framer-motion` dependency removed** (declared, never imported); node engines raised to 22 (20 hit eol april 2026); the webclient readme's stale "next.js 14 / node 18" claims corrected.

### Notes
- currency release; no changes to the spotify metadata path, audio formats, tags, or the default matching policy. verified end-to-end: 208 tests green on pytest 9.1.1 + mutagen 1.48.1, live upstream contract check green (spotify embed + anonymous token + youtube search + the real match selector via `scripts/check_api_status.py`), webclient typecheck/lint/build green. binaries built with yt-dlp 2026.6.9.

## [2.0.14] - 2026-07-02

### Added
- **one-time "star the repo" ask when the first song lands.** a small card (same pattern as the update notifier) appears exactly once per install, the moment the first song of the user's first run finishes writing to disk - so value is proven by a real file and huge playlists don't have to reach "complete" for it to ever show. the shown-flag persists before the dialog opens so a crash can never re-prompt, a run the user stopped never prompts, it never stacks on the update notifier (defers and retries on the next landed song), and both buttons dismiss it forever. no telemetry, no recurring nag.

### Fixed
- **the toast cards can no longer be quietly compressed on fractional display scaling.** at 125%/150% the wrapped body text under-measured and squeezed the card, clipping the headline's descenders (same bug class as #64); the update and star toasts now always size exactly to their content, verified by rendering at 1x/1.5x/2x on light and dark backdrops. the ghost dismiss button's click area was also widened to match the update notifier's (110x40) without moving a visible pixel.

### Notes
- growth + ui-polish release; no changes to the spotify metadata path, audio formats, tags, or the default matching policy. binaries built with yt-dlp 2026.6.9.

## [2.0.13] - 2026-06-28

### Added
- **in-app update notifier.** on launch sunnify checks the GitHub releases API in the background and, if a newer version exists, shows a small toast (current → new version) linking to the releases page. it's fail-silent offline, sends no telemetry, and has zero per-release maintenance (no hand-edited "what's new" copy to keep in sync).

### Fixed
- **settings descriptions were invisible on the Windows/Linux light theme.** the hint text under each setting was hardcoded white, so on a light-background dialog it disappeared entirely; it now derives from the palette and stays legible on both light and dark. only the gray descriptions were affected (the setting labels were always visible).
- **the window overflowed its own widgets on high-DPI / fractional scaling (closes #64).** the fixed-pixel UI now enables Qt high-DPI scaling with `PassThrough` rounding, so 125%/150% displays and Remote Desktop sessions scale the whole window together instead of spilling text out of its boxes (the reported "Download" → "ownloa", clipped byline, etc.). (ref: [Qt High DPI](https://doc.qt.io/qt-5/highdpi.html))
- **long settings labels and the "Add Meta Tags" option no longer clip.** the settings label column is measured from the longest label instead of a fixed width, the dialog sizes to its word-wrapped hints after they exist, and the options row sizes to its content.
- **flac cover embedding is now idempotent.** mutagen's `add_picture()` appends, so re-tagging a flac that already had a cover would stack duplicate Picture blocks; the writer now calls `clear_pictures()` first. mp3 (APIC frame replaced by HashKey) and m4a (`covr` atom assignment) already replaced in place, so only flac was affected. (ref: [mutagen FLAC API](https://mutagen.readthedocs.io/en/latest/api/flac.html))
- **filenames are capped to the cross-platform 255-byte component limit.** an extremely long song/artist title (or a troll-length one) used to fail to write with ENAMETOOLONG and silently drop the track; the name is now truncated on a codepoint boundary with the extension preserved. real-length titles are unaffected. (limit per [POSIX NAME_MAX](https://pubs.opengroup.org/onlinepubs/9699919799/basedefs/limits.h.html) and [Linux inode(7)](https://man7.org/linux/man-pages/man7/inode.7.html))
- **playlist folder names now use the same cross-platform sanitizer as track files.** the folder path previously used an ascii-only allowlist that could produce an uncreatable folder on windows when a playlist was named like a reserved device name (CON, NUL, COM1, including the superscript COM/LPT variants) and silently dropped punctuation; it now goes through `sanitize_filename` and reuses any existing older-named folder so a re-run's resume manifest isn't orphaned. rules follow the documented [Windows naming](https://learn.microsoft.com/windows/win32/fileio/naming-a-file), [POSIX pathname](https://pubs.opengroup.org/onlinepubs/9699919799/basedefs/V1_chap03.html), and [Unicode NFC](https://unicode.org/reports/tr15/) specs.
- **(web) the backend no longer leaks exception detail to clients.** scrape errors are logged server-side and return a generic message; an invalid or unsupported Spotify URL now returns 400 (client error) instead of 500.
- **(web) the webclient validates the Spotify URL by hostname** instead of a substring match, so `evil.com/open.spotify.com` no longer passes the check.

### Changed
- **the release-build workflow declares least-privilege token permissions** (top-level `contents: read`, widened only where the build genuinely needs `id-token`/`attestations`).

### Notes
- UI-robustness + observability release; no changes to the Spotify metadata path, audio formats, tags, or the default matching policy. the high-DPI fix is verified by simulation on macOS at 1x/1.5x and ships pending confirmation on the original reporter's Windows RDP session. metadata work this cycle was checked against [ID3v2.3](https://id3.org/id3v2.3.0) / [ID3v2.4](https://id3.org/id3v2.4.0-frames), [mutagen ID3](https://mutagen.readthedocs.io/en/latest/api/id3.html) / [MP4](https://mutagen.readthedocs.io/en/latest/api/mp4.html) / [FLAC](https://mutagen.readthedocs.io/en/latest/api/flac.html), and [Xiph FLAC](https://xiph.org/flac/format.html).

## [2.0.12] - 2026-06-20

### Added
- **"use closest result if no match" (opt-in, off by default).** when sunnify can't confidently match a track, it can now fall back to the closest youtube result by length instead of skipping it. this recovers songs whose youtube title is in a different alphabet than spotify (greek, cyrillic, korean, etc.), which the ascii title match could never make. the strict wrong-audio safeguard stays the default; the settings note spells out the tradeoff. thanks to Kyriazis for the suggestion over email.
- **`SUNNIFY_DEBUG` env toggle** for the full per-track + yt-dlp verbose trail on demand, while the default log stays lean.

### Fixed
- **youtube downloads that silently produced no file now log the real reason.** the actual yt-dlp error (bot-check, video unavailable, format, etc.) was being swallowed under `ignoreerrors`; it's now captured per attempt, so a single pasted log pinpoints the cause instead of a generic "not found".

### Changed
- **the log scales with failures, not playlist size.** per-track search/selection detail dropped to debug level, so a clean run stays quiet and only failures (with their reason) surface at the default level. spotify rate-limit (429) and retry backoff are now logged too (were previously silent).

### Notes
- observability + internationalization release; no changes to the spotify metadata path, audio formats, tags, or the default matching policy. binaries built with yt-dlp 2026.6.9 (current latest).

## [2.0.11] - 2026-06-19

### Added
- **rigorous diagnostic logging** (refs #62, #63). the app writes a rotating log to the platform's conventional location (`%LOCALAPPDATA%\Sunnify\logs` on windows, `~/Library/Logs/Sunnify` on macOS, `~/.local/state/sunnify/logs` on linux), capped at ~6MB total (1MB x 5 backups) so it's diagnostic, never bloat. every launch records a session header (app version, os/arch, python, yt-dlp version, ffmpeg path).
- **the log explains a whole session, not just the happy path.** the youtube path records its exact decision trail (search query, result count, and precisely why a track resolved or was rejected: no results vs title-filter vs artist-filter vs duration-off). each scrape logs a start line (type, name, id, track count, resume-skips, sequential/parallel + worker count, format/quality) and a completion summary (ok/failed counts plus the titles of any tracks that failed), so a single pasted log is enough to diagnose a run.
- **crashes are never silent.** uncaught exceptions on the main thread and worker threads, plus native crashes in qt/ffmpeg (via faulthandler, written to a sibling `crash.log`), are captured before the app exits, with a clean session-end marker on normal close.
- **every failure path is logged instead of swallowed**: per-track download errors (with traceback), tracks that produced no audio (no confident match or a youtube block), dead workers, failed scrapes, tag/cover-art write failures, and an unwritable download folder.
- **"Open logs folder" button** in Settings, and the bug-report template asks for the log file (per-os path + native upload), so a report arrives with the exact failure context.

### Changed
- **youtube download now falls back across player clients** (refs #62). when the default client fails to produce audio, the download retries forcing the `android`/`ios`/`tv`/`web_safari` clients, which use different endpoints and often still serve audio when youtube bot-challenges the default client per-ip (an increasingly common cause of "not found on YouTube" that is independent of the user's connection). the happy path is unchanged - the fallback only runs after the first attempt produces no file.
- **a terminal ctrl+c now exits cleanly** instead of surfacing a stray traceback.

### Notes
- no changes to the spotify metadata path, audio formats, tags, or matching policy; this release is observability + youtube resilience only. binaries built with yt-dlp 2026.6.9 (the current latest).

## [2.0.10] - 2026-06-09

### Changed
- **release pipeline rebuilt around a dedicated trusted builder** (#54). binaries are now built and attested inside the `release-build.yml` reusable workflow, which upgrades build provenance from slsa build L2 to L3 ([github's guidance](https://docs.github.com/actions/security-guides/using-artifact-attestations-and-reusable-workflows-to-achieve-slsa-v1-build-level-3)); build inputs are hash-locked (`pip install --require-hashes`, every wheel sha256-pinned across all three platforms, pyinstaller included), builds check out the release tag itself, and `PYTHONHASHSEED` + `SOURCE_DATE_EPOCH` are set per pyinstaller's reproducibility docs. no app-code changes; binaries are rebuilt from the same source as 2.0.9 with newer locked deps (notably yt-dlp 2026.6.9).
- **macos packaging**: explicit ad-hoc re-sign plus a `codesign --verify --strict` gate, and `ditto -c -k --keepParent` instead of `zip -r` (zip dereferences qt framework symlinks, which can silently break the signature seal). an intact seal turns a blocked first launch into the recoverable "open anyway" path instead of the dead-end "damaged" dialog.
- **homebrew cask**: postflight now strips quarantine after brew has verified the archive's sha256 against the cask, so `brew install --cask sunnify` opens with zero prompts; the old `sudo xattr -cr` instruction is gone (sudo was never needed, `-c` was over-broad).

### Added
- `<binary>.sigstore.json` offline verification bundles attached to every release asset set (verify with `gh attestation verify <bin> --bundle <bin>.sigstore.json`).
- openssf scorecard (weekly score + readme badge + sarif), actionlint + zizmor gating workflow changes, tuned dependabot (grouped, monthly, 7-day cooldown where supported), RELEASING.md runbook, SUPPORT.md, GOVERNANCE.md, CITATION.cff; SECURITY.md now leads with github private vulnerability reporting.

### Fixed
- the `actions/checkout` sha pin inherited across all workflows was orphaned by an upstream retag (unreachable in actions/checkout history); repinned to the commit v6.0.3 actually dereferences to. caught by the new workflow-lint gate on its first run.
- `.secrets.baseline` was gitignored, so the detect-secrets pre-commit hook failed for anyone who ran it; the baseline is now tracked.

## [2.0.9] - 2026-06-09

### Fixed
- **wrong audio with right metadata on some tracks** (closes #52, reported by @aspertiwilliam-cell). reporter showed an mp3 named "Mi Gente - DJ Goja.mp3" that played Mi Chico audio. the youtube search for that query returns "Dj Goja - Mi Chico (Official Video)" at 117s as the top hit; spotify's real Mi Gente is 114.8s. only 2.2s off, well within the v2.0.7 ±7s tolerance, so the duration-only matcher trusted Mi Chico and the metadata writer stamped Mi Gente title + cover onto it. selection now requires the spotify song title to appear in the youtube title, at least one spotify artist to also appear, and the duration to be within ±30s; failing any of those returns `not found on YouTube` instead of grabbing the closest wrong thing. handles common edge cases (spotify's "title - remastered yyyy" variant suffix stripped before matching, multi-artist collaborations match if any artist appears, accented and apostrophe titles normalize, youtube's "artist - song" format isn't split). 11 new tests + verified live on the bug case plus 5 well-known tracks.

### Added
- **album metadata on single-track downloads** (closes #53). single tracks now carry an `album` tag in the ID3/M4A/FLAC frame, matching what album downloads have always done. the embed page JSON genuinely does not expose album for single tracks, so the album name is scraped from the `og:description` meta tag on `open.spotify.com/track/{id}` (canonical `Artist · Album · Song · Year` format, stable for years because it drives social-share previews). primary contribution by @WhatDidYouExpect in #53; cleanups on top: retry/backoff via the same `@retry_on_network_error` discipline `_fetch_embed_data` uses, html.unescape so `Tom &amp; Jerry's Greatest Hits` doesn't end up encoded in the tag, attribute-order-agnostic regex for resilience against future Spotify HTML deploys, per-instance dict cache (256 entries, FIFO) so re-downloads don't re-hit Spotify, dead `entity.album` branch dropped, 13 unit tests covering the parser + fetcher.
- **inline help under every setting** in the Settings dialog. each control now carries a one-line gray caption directly underneath explaining what it does, with the new `Track number in filename:` toggle showing concrete `Off → "Song - Artist.mp3"` / `On → "01. Song - Artist.mp3"` examples. the previous dialog gave four labels and four widgets with no indication of what the toggles did. implementation uses per-setting `QVBoxLayout` blocks (each owns its own height) instead of `QFormLayout` (sizes row to label height; word-wrapped hints got clipped); hint color is `rgba(255,255,255,0.65)` so it stays readable on both the current dark gradient and any future light theme. cocoa-rendered + verified visually before merge.

### Notes
- only the desktop app and the Python core are affected; the web client / backend continue to work the same way.

## [2.0.8] - 2026-06-08

### Added
- **optional track-number prefix in filenames** (closes #44). settings now exposes a "Track number in filename:" checkbox. when on, downloaded files are prefixed with their zero-padded playlist position (`01. song - artist.mp3`, `02. ...`, ... `12. ...`) so the folder sorts in playlist order in any file manager. default off, so existing downloads are byte-for-byte unchanged; the position number is the same `TRCK` value that's already written to the ID3 tag, so this just surfaces existing data in the filename. primary contribution by @r-a-cristian-93 in #44; cleanups (3.9 compat via `from __future__ import annotations`, padded collision-guard, redundant bool validation dropped, default-off, tests) layered on top before merge.

### Fixed
- **mp3 cover art (and text tags) not showing in older players, car head-units, and stock android** (closes #46). mutagen defaults to ID3v2.4 with UTF-8 text encoding, but the v2.3 spec only defines two text encodings: `$00` ISO-8859-1 and `$01` Unicode (UTF-16 with BOM); the v2.4-only `$03` UTF-8 byte makes strict parsers (older iTunes/Apple Music, Windows Media Player, most car head-units, stock android) reject the frame, which manifests as "cover shows in preview but missing once downloaded" and (sometimes) missing title/artist/album. tags + the APIC cover frame are now written as v2.3 via `EasyID3.save(v2_version=3)` plus `id3.add(APIC(encoding=1, ...))` + `id3.update_to_v23()` + `id3.save(v2_version=3)`, which is the lowest-common-denominator format that's understood everywhere modern v2.4 is. APIC uses `encoding=1` (UTF-16+BOM), `type=3` ("Cover (front)"), and `desc='Cover'`. canonical `id3.add(APIC(...))` replaces the dict-style `id3["APIC"] = ...` assignment. refs: [ID3v2.3 spec section 3.3](https://id3.org/id3v2.3.0) (defines encodings $00 / $01); [ID3v2.4 spec](https://id3.org/id3v2.4.0-frames) (adds $02 UTF-16BE, $03 UTF-8); [mutagen `update_to_v23()`](https://mutagen.readthedocs.io/en/latest/api/id3.html) (UTF-8 -> UTF-16 downgrade).
- cover-art mime is now sniffed from the image's magic bytes for all three containers (mp3 APIC, m4a `covr`, FLAC `Picture`) instead of being hardcoded to `image/jpeg`. Spotify has served JPEG since at least 2015 (so today's behaviour doesn't change), but the previous code would silently produce a broken frame mis-tagged as JPEG if Spotify ever switches to PNG/WebP. refs: [JPEG SOI marker](https://www.w3.org/Graphics/JPEG/itu-t81.pdf) (`FF D8 FF`); [PNG signature](https://www.w3.org/TR/png/#5PNG-file-signature) (`89 50 4E 47 0D 0A 1A 0A`).

### Notes
- existing 2.0.7 downloads that have v2.4 + UTF-8 tags are not rewritten by 2.0.8; the change applies to new downloads. if you need to fix old files, re-downloading the affected track is the simplest path.
- m4a (`covr`) and FLAC (`Picture`) cover art is unaffected by the v2.3 work; those containers don't have the v2.3/v2.4 encoding distinction and were already correctly written.

## [2.0.7] - 2026-05-26

### Added
- **album downloads** (closes #38). album URLs and `spotify:album:` URIs now work alongside playlists and tracks. albums reuse the embed-parsing path through `/embed/album/{id}`, and because the album embed exposes the album name, every downloaded album track gets its `album` tag written (something playlist downloads can't provide, since playlist embeds don't carry it). verified end-to-end: a real album download writes `album=...` into the output file's tags.
- **resume support for large playlists** (closes #40). a per-playlist manifest (`.sunnify-manifest.jsonl`) inside each download folder records which tracks already landed. on a re-run, those tracks are skipped *before* their rate-limited `/embed/track/` metadata is fetched, so a playlist throttled by spotify's rate limit can be finished across several sessions instead of one long sit. entries whose files were deleted are pruned on load, so a removed track re-downloads. append-only json-lines keeps recording O(1) regardless of playlist size.

### Fixed
- wrong audio for some tracks: the file name was correct but it played a different recording (reported by email). the youtube search took the top hit, which is frequently the **music video** (extra intro/skit/outro) or an extended/remix cut, so the audio didn't match the spotify track. confirmed it was present in every prior version (old `ytsearch1` picked the same wrong result) and not caused by any mirror. download now flat-searches the top results and picks the candidate whose **duration matches the spotify track** (within ~7s), steering to the real audio instead of the music video; falls back to the top result only when no duration is known.
- tracks that scraped but never finished downloading (closes #42). the youtube search used `ytsearch1` (a single result), so a track whose top match was region-locked or removed failed outright; worse, `download_track_audio` returned the expected path even when no file was produced, so the app reported success for a download that never happened. the search now tries up to 5 results (skipping unavailable ones) with a simplified fallback query for hyper-specific titles (e.g. classical works with `(Op. 49, No. 4)`), and raises a clear "not found on YouTube" error when no audio lands. failures are now reported instead of silently hanging.
- accented and non-Latin characters were being stripped from filenames (reported on r/selfhosted). `sanitize_filename` used an ASCII-only allowlist, so titles like "MONTAGEM BAILÃO" lost the "Ã" and fully non-Latin titles (CJK, Cyrillic) collapsed to "Unknown". confirmed end-to-end that the loss was ours (Spotify returns the characters intact and yt-dlp/FFmpeg write them to disk fine). it now keeps every character except the ones the filesystem actually rejects: drops the Windows-reserved set `<>:"/\|?*` plus control characters, trims trailing dots/spaces, and escapes the Windows reserved device names (`CON`, `NUL`, `COM1`...). refs: Windows [Naming Files, Paths, and Namespaces](https://learn.microsoft.com/windows/win32/fileio/naming-a-file); macOS/Linux forbid only `/` and NUL ([POSIX portable filename set](https://pubs.opengroup.org/onlinepubs/9699919799/basedefs/V1_chap03.html#tag_03_282)).
- windows exe version metadata: the `FixedFileInfo` `filevers` / `prodvers` tuples in `Sunnify.spec` were stuck at `2.0.3` (missed in the 2.0.4-2.0.6 bumps) while the string fields read the current version. both are now bumped together so the embedded Windows version is internally consistent.

## [2.0.6] - 2026-04-16

### Added
- **audio format + bitrate selection** in settings. choose between mp3, m4a, opus, flac, and wav, with 128/192/256/320 kbps for the lossy formats. the selection is persisted to disk (`~/Library/Application Support/Sunnify/config.json` on macos, `%APPDATA%\Sunnify` on windows, `$XDG_CONFIG_HOME/Sunnify` on linux) so it survives app restarts. end-to-end verified across all 10 format/quality combos via ffprobe (mp3 @ 128/192/256/320 kbps exact, m4a aac @ 129/327 kbps, opus, flac lossless, wav pcm_s16le @ 1536 kbps).
- **multi-format metadata writers**: id3 for mp3, itunes atoms for m4a, vorbis comments for flac. each container gets its cover art + tags written correctly by the format-appropriate writer; unsupported containers (opus/wav) skip tagging gracefully instead of silently breaking.
- counter now shows `X of Y` during downloads so users can see progress against the full playlist size instead of a bare increment.
- metadata fetch now emits `Fetching track metadata (X of Y)...` every 10 tracks during the pre-download materialization phase so large playlists (700+ tracks) no longer look frozen for the 30-60 seconds of parallel embed fetches.
- artist preview in the song info panel truncates long collaborator lists to `Artist A, Artist B +N` with a tooltip showing the full string, so classical tracks with 4+ performers no longer clip through the fixed-height label.

### Fixed
- stop button now takes effect immediately on large playlists instead of hanging for 10+ seconds. `iter_playlist_tracks` issues serial spclient + per-track metadata requests for playlists over 100 tracks, and the previous `list()` call held the thread for the whole duration before the cancel check could run. materialization now checks `is_cancelled()` between yields so stop preempts mid-fetch.
- cancel-during-parallel-metadata hang: the parallel `/embed/track/{id}` `ThreadPoolExecutor` in `iter_playlist_tracks` previously blocked on `__exit__` waiting for all submitted futures to complete, holding the generator open for 20-30 seconds after the user pressed stop and causing the "download button won't go" symptom on restart. pool lifecycle is now managed via `try/finally` with `shutdown(wait=False, cancel_futures=True)` so pending HTTP fetches get cancelled immediately.
- `RateLimitError` (HTTP 429 from spotify's embed endpoint) is now in the retry decorator's exception list with 4-attempt exponential backoff (1.5× factor), so transient rate limits under concurrent load recover automatically instead of surfacing as a terminal error.
- metadata fetch concurrency dropped from 8 → 4 workers in `iter_playlist_tracks` to stay under spotify's embed-endpoint rate threshold on 700+ track playlists.
- card is now fully opaque (closes #33). the translucent alpha values on the gradient stops (`155` / `191`) made text hard to read when the app sat in front of a bright wallpaper; both stops are now `255`. frameless window stays; only the card content is opacified.
- album row in the song info panel is hidden entirely. spotify's unauthenticated embed endpoints do not expose album name, so the field was always blank; removing it is honest about the limitation instead of showing an empty "Album :" row.

### Changed
- url parsing now accepts `spotify:` URIs (copy-URI from the spotify desktop app), `/intl-xx/` locale-prefixed URLs, and trailing `?si=...` query params. drop-in compatible with the prior HTTPS-only detector; previously-working inputs still work.

### Known limitations
- changing audio format or quality mid-download does not apply to the in-flight download. `ScraperThread` captures the format/quality at construction and the running pool keeps them; new settings take effect on the next download. stop + re-start after changing settings to switch format mid-playlist (no resume, restarts from track 1).

## [2.0.5] - 2026-04-14

### Fixed
- every track in a playlist sharing the same cover art (closes #31). spotify's playlist embed trackList does not include per-track cover urls at all, so every track was falling back to the playlist cover. the download worker now enriches missing cover urls by fetching `/embed/track/{id}` (which has the real `visualIdentity.image`) in parallel with the youtube search, so per-track covers land in the id3 tags at no wall-clock cost.
- release date is now also pulled from the per-track enrichment call when missing, so the `year` id3 tag populates correctly for playlist downloads.

### Added
- track number (id3 `TRCK` / `tracknumber`) is now written to downloaded files using the 1-based playlist position. addresses the broader "no meta tags apart from song name and artist" feedback from #31.

### Notes
- album name and genre remain unavailable in this release because spotify's unauthenticated embed endpoints do not expose them at all. the `/embed/track/{id}` entity's `relatedEntityUri` points at the artist, not the album, and the non-embed track page is a client-rendered spa with no ssr payload. adding those fields would require oauth, which conflicts with the "no account required" model the app is built around.

## [2.0.4] - 2026-04-13

### Added
- parallel track downloads via `ThreadPoolExecutor` with 4 concurrent workers by default (closes #34)
- `MusicScraper.MAX_WORKERS` constant documenting the measured sweet spot
- thread-safe counter and `_failed_tracks` mutation via `threading.Lock`
- `MusicScraper._download_one_track()` extracted as the per-track worker function
- filename collision guard: TOCTOU-safe in-flight file set, de-duped with track id suffix so two tracks that sanitize to the same name don't race
- 13 new tests covering worker count bounds, counter/append atomicity, exception isolation, generator materialization thread-safety, filename collision handling, parallel-mode UI suppression, aggregate progress monotonicity, cancel-before-pool-start behavior, and proof the pool spawns `MAX_WORKERS` concurrent threads under load

### Changed
- `scrape_playlist` materializes the track generator upfront before threading (`iter_playlist_tracks` is a generator and generators are not thread-safe)
- small playlists (under 3 tracks) stay on the single-worker path to preserve single-track UI feel
- cooperative cancel checks at multiple points: before generator materialization, at the top of each worker, and between future completions; queued workers cancel immediately, in-flight downloads finish their current track
- in parallel mode, `song_meta` (UI preview) emits and per-byte `dlprogress_signal` emits are suppressed to prevent label flicker and thumbnail thread spam; progress bar is driven by aggregate completion count
- sequential-mode progress bar still resets per track so single-worker UX is unchanged
- `_parallel_mode` flag is reset after the executor context manager fully exits, avoiding a race where workers still running after a cancel-break could emit single-track UI signals

### Performance
- measured ~4x wall-clock time reduction on 12-track playlists (Apple Silicon M4 Max, macOS). cross-platform builds for Windows, Linux, and macOS ship the same parallel downloader since the concurrency model is pure python + yt-dlp and has no platform-specific code.
- no YouTube or Spotify rate limiting observed at 4-8 concurrent workers during stress testing

## [2.0.3] - 2026-03-31

### Fixed
- cover art now embeds reliably by fetching synchronously in the meta tag writer thread (nested QThread signal delivery was silently failing)
- stop button no longer calls `terminate()`, uses fully cooperative cancellation via cancel event and disables the button during wind-down to prevent double-clicks

### Added
- yt-dlp download resilience: 5 retries, 15s socket timeout, 4 concurrent fragment downloads
- tests for yt-dlp perf options, synchronous cover art fetch, cover art failure handling, and cooperative cancellation

### Changed
- `WritingMetaTagsThread` fetches cover art synchronously with `requests.get()` instead of spawning a nested `DownloadCover` QThread (fixes signal delivery race condition)
- stop button disables during wind-down and re-enables via `thread_finished` signal

## [2.0.2] - 2026-02-01

### Fixed
- resilient embed page extraction handles Spotify A/B testing structure changes (closes #27)
- token extraction tries multiple JSON paths before giving up

### Added
- `_deep_find()` and `_resolve_path()` helpers for flexible JSON traversal
- comprehensive tests for alternative embed page structures
- unit test suite with pytest (43+ tests covering API, downloader, backend)
- comprehensive legal disclaimers across all documentation

### Changed
- split CI workflow into separate tests.yml, lint.yml, webclient.yml for better visibility
- improved thread safety with cooperative cancellation (replaced unsafe terminate())
- added custom exception classes (NetworkError, ExtractionError, RateLimitError)
- added retry decorator with exponential backoff for network requests
- user-friendly error messages in UI for common failure cases

## [2.0.1] - 2026-01-16

### Fixed
- Stop button now properly halts downloads mid-playlist
- Resolved QThread crashes on rapid start/stop
- Improved FFmpeg detection for Homebrew and system installs
- Fixed meta tag writing timing issues
- Fixed download prompt behavior

### Added
- Sponsor buttons to web app
- Homebrew cask now declares FFmpeg dependency

---

## [2.0.0] - 2026-01-15

### Added
- Single track download support (not just playlists)
- Stop button for cancelling downloads mid-progress
- Preview mode banner in webclient explaining desktop app requirement
- Sponsor buttons in desktop app
- Health check endpoint in backend API
- Homebrew cask for macOS installation (see README for install commands)
- Cross-platform release builds (Windows, macOS, Linux) via GitHub Actions
- FFmpeg bundled with pre-built apps (zero-dependency install)
- Redesigned webclient UI matching desktop app aesthetic
- Cold start banner for free-tier backend delays

### Changed
- Switched from spotifydown mirrors to Spotify embed page API (more reliable)
- Migrated backend from AWS Lambda to Render free tier
- Improved FFmpeg detection (homebrew paths, system paths, bundled)
- Modernized Python type annotations throughout codebase
- Enhanced CI/CD with CodeQL scanning, Dependabot, stale automation

### Fixed
- Read-only filesystem error on macOS app bundles
- Threading crashes when stopping downloads
- Meta tags timing issues
- Cover URL extraction with playlist cover fallback
- Cross-platform font compatibility

### Technical
- Python 3.9+ with modern type hints
- Node 20+ for webclient
- PyQt5 desktop app with PyInstaller packaging
- Flask backend with SSE streaming
- Next.js 14 + Tailwind + shadcn/ui webclient

## [1.0.0] - 2024-02-01

### Added
- Initial release
- PyQt5 desktop application for Windows
- Flask backend API with SSE streaming
- Next.js 14 web client
- Multi-provider strategy (Spotify Web API → spotifydown mirrors → yt-dlp)
- ID3 metadata tagging with cover art embedding
- Diagnostic script (`scripts/check_api_status.py`)

### Technical
- Python 3.9+ support
- Node 20+ for webclient
- FFmpeg + yt-dlp for audio processing

[Unreleased]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.11.1...HEAD
[2.11.1]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.11.0...v2.11.1
[2.11.0]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.10.1...v2.11.0
[2.10.1]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.10.0...v2.10.1
[2.10.0]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.9.1...v2.10.0
[2.9.1]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.9.0...v2.9.1
[2.9.0]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.8.0...v2.9.0
[2.8.0]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.7.0...v2.8.0
[2.7.0]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.6.0...v2.7.0
[2.6.0]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.5.1...v2.6.0
[2.5.1]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.5.0...v2.5.1
[2.5.0]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.4.3...v2.5.0
[2.4.3]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.4.2...v2.4.3
[2.4.2]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.4.1...v2.4.2
[2.4.1]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.4.0...v2.4.1
[2.4.0]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.3.0...v2.4.0
[2.3.0]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.2.1...v2.3.0
[2.2.1]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.2.0...v2.2.1
[2.2.0]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.1.1...v2.2.0
[2.1.1]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.1.0...v2.1.1
[2.1.0]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.0.15...v2.1.0
[2.0.15]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.0.14...v2.0.15
[2.0.14]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.0.13...v2.0.14
[2.0.13]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.0.12...v2.0.13
[2.0.12]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.0.11...v2.0.12
[2.0.11]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.0.10...v2.0.11
[2.0.10]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.0.9...v2.0.10
[2.0.9]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.0.8...v2.0.9
[2.0.8]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.0.7...v2.0.8
[2.0.7]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.0.6...v2.0.7
[2.0.6]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.0.5...v2.0.6
[2.0.5]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.0.4...v2.0.5
[2.0.4]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.0.3...v2.0.4
[2.0.3]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.0.2...v2.0.3
[2.0.2]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.0.1...v2.0.2
[2.0.1]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v2.0.0...v2.0.1
[2.0.0]: https://github.com/sunnypatell/sunnify-spotify-downloader/compare/v1.0.0...v2.0.0
[1.0.0]: https://github.com/sunnypatell/sunnify-spotify-downloader/releases/tag/v1.0.0
