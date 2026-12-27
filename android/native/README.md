# Native Tools for Android

Android has no FFmpeg to install, so Sunnify brings its own, the way the desktop app does. `build.sh` compiles three programs from the projects' own source releases and puts them in `android/app/src/main/jniLibs/<abi>/`, which is not committed:

| File | Program | Used for |
| --- | --- | --- |
| `libffmpeg.so` | FFmpeg 9.1 with LAME 4.1 and Opus 1.6.1 | Converting to MP3, M4A, Opus, FLAC and WAV |
| `libffprobe.so` | FFprobe 9.1 | Reading what YouTube sent |
| `libqjs.so` | quickjs-ng 0.19.0 | YouTube's JavaScript challenges, through yt-dlp |

They are programs with a library's name. Android only runs files that were installed as native libraries, and only installs those called `lib*.so`. The app has to be packaged with `useLegacyPackaging = true`, or they stay inside the APK and cannot be started. The folder they are installed in moves with every update of the app, so a link to them has to be made again at each start.

FFmpeg is audio only and has just the parts yt-dlp uses for Sunnify. There is no network support in it, because yt-dlp does the downloading.

## Building

```bash
android/native/build.sh                         # both ABIs
android/native/build.sh arm64-v8a               # only one
android/native/build.sh --work /tmp/native      # choose the work folder
```

It runs on macOS and Linux and needs `curl`, a C compiler (`cc`), `xz` on Linux, and the NDK that is pinned in the script. `ANDROID_NDK_HOME` is used if it is that version, otherwise the one below `ANDROID_HOME`. Every download is checked against a pinned SHA256 before it is unpacked. Two builds of the same commit give the same bytes, on macOS and on Linux, whatever the work folder is called and whatever compiler settings the shell has.

Before a file is copied, the script checks that Android can start it: position independent, aligned for 16 KB pages, no text relocations, and nothing linked beyond `libc`, `libm` and `libdl`. The copies replace the earlier files together at the very end, so a build that fails or is stopped leaves those as they were.

## Bumping

The steps and the place each hash comes from are at the top of `build.sh`. FFmpeg moves together with the desktop pins in `.github/workflows/release-build.yml`. Update the table above and the licence texts in the app at the same time.

## Licences

Nothing here is built with FFmpeg's GPL or nonfree parts, and no source is modified.

| Part | Licence | What shipping it asks for |
| --- | --- | --- |
| FFmpeg | LGPL 2.1 or later | Say it is used, include the licence text, offer the exact source and this build script |
| LAME | LGPL 2 or later | The same, with a link to <https://lame.sourceforge.io> |
| Opus | BSD, 3 clauses | Include the copyright notice and licence text |
| quickjs-ng | MIT | Include the copyright notice and licence text |
