# Sunnify for Android

The same engine as the desktop app and the command line, with a Kotlin and Jetpack Compose front end. For using the app, see [docs/ANDROID.md](../docs/ANDROID.md).

## Layout

| Where | What |
| --- | --- |
| `app/src/main/kotlin/.../sunnify/` | `Downloads` is the queue and all the state the screens show, `DownloadService` keeps it alive in the background, `Connection` notices when the network goes, `Storage` knows the folders, `Engine` calls Python |
| `app/src/main/kotlin/.../sunnify/ui/` | The screens. They get an `AppState`, call `Actions`, and know nothing else |
| `app/src/main/python/sunnify_android.py` | The Python side of `Engine`: plain calls in, JSON out. Nothing in it is Android's own, so `tests/test_sunnify_android.py` covers it on any computer |
| `app/src/androidTest/` | What only a device can show |
| `native/` | Builds FFmpeg, FFprobe and QuickJS. See [native/README.md](native/README.md) |

**The engine is not in here.** The build copies `sunnify_engine.py`, `spotifydown_api.py` and `lyrics.py` from the top of the repository, installs the Python packages from `requirements-build.txt` by hash, and takes the version from `version.txt`. A new setting in the engine's `SETTINGS` shows up in the app's settings by itself.

## Build

Needs JDK 21, Python 3.14 as `python3.14`, and the Android SDK (`ANDROID_HOME`) with the NDK that `native/build.sh` names.

```bash
android/native/build.sh        # once, and after a change to it
cd android
./gradlew installDebug
```

A debug build is called `com.sunnypatel.sunnify.debug`, so it sits next to an installed Sunnify and never replaces it. Release builds come out unsigned; the release workflow signs them.

## Test

```bash
pytest tests/test_sunnify_android.py                  # from the top of the repository
ANDROID_SERIAL=emulator-5554 ./gradlew connectedDebugAndroidTest
```

Without `ANDROID_SERIAL`, Gradle runs the second one on **every** phone and emulator that is attached. The tests need no network. They write to `Download/Sunnify/Sunnify self test - Nobody` and clean up after themselves.

Try real downloads on a phone. An emulator relays every connection, so its answers come a little late, and on a fast network YouTube takes that for a bot. The desktop app can work there in the same minute.

## Things that are the way they are for a reason

- Android only runs programs from the folder it unpacks native libraries into, which is why FFmpeg is called `libffmpeg.so` and why `useLegacyPackaging` has to stay. That folder moves with every update, so the bridge links to it again at each start.
- Android updates an installed Sunnify, and keeps its settings, only while the application id and the certificate stay the same and the version code goes up. So the id, the key and the version code formula in `app/build.gradle.kts` can never change.
- An app may write to its own folder in Download without any permission. Any other folder needs access to all files, and so do songs from before Sunnify was reinstalled, which no longer belong to it.
- Runs stay on the thread that started Python. When an SD card is taken out, Android interrupts every process with files open on it, and only that thread hears of it in Python.
- Python calls `EngineListener` by name. That is the only thing R8 has to be told to keep.

## Bumping

The Android workflow builds every bump, then tests and starts it on Android 11 and 16, so a green Dependabot pull request can be merged. The emulator image of Android 17 does not run on GitHub's machines yet; it does on a Mac.

- **Android Gradle plugin and Gradle**: [Chaquopy](https://chaquo.com/chaquopy/doc/current/versions.html) supports a range of plugin versions, and the plugin asks for a minimum Gradle. When Chaquopy is behind, wait for it.
- **Libraries**: `gradle.lockfile` lists the Android libraries that ship. After changing a version by hand, write it again with `./gradlew :app:dependencies --configuration releaseRuntimeClasspath --write-locks`.
- **Gradle wrapper**: `./gradlew wrapper --gradle-version <version> --gradle-distribution-sha256-sum <sum>`, with the sum from [gradle.org](https://gradle.org/release-checksums/).
- **Python**: moves together with the desktop builds, once Chaquopy has the new version. Every package in the lock needs a wheel for it that runs on Android, for both processor types. OpenSSL and SQLite come with Chaquopy, and the tools from `native/build.sh`: the release scan sees neither, so keep both current.
- **`compileSdk`** can go up at any time, and new Compose versions ask for it.
- **`targetSdk`** goes up once a year and changes how Android treats the app. Read the behaviour changes for apps targeting the new version, above all on storage, foreground services and running programs, then try on that version: the device tests, a long playlist with the screen off, Stop from the notification, a folder on an SD card, and a reinstall over existing songs.
