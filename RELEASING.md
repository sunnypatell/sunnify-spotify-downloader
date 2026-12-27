# Releasing Sunnify

The complete runbook for cutting a release. The pipeline does the heavy
lifting; this file exists so a release never depends on memory.

## 0. Preconditions

- On `main`, clean tree, tests green
- `gh` authenticated as the repo owner
- `python scripts/check_engine_freshness.py` passes. A binary cannot update
  its own yt-dlp and YouTube breaks old ones, so the lock has to carry the
  newest yt-dlp that has been out for the 7-day cooldown. The pipeline runs
  the same check before it builds; on a failure the message has the command
  that refreshes the lock.

## 1. Bump the version everywhere

Don't trust a fixed file list - grep for the current version first, because a
location has been missed before:

```bash
grep -rnE "2\.11\.1|2, 11, 1" --include="*.py" --include="*.toml" \
  --include="*.spec" --include="*.txt" --include="*.md" .
```

Known locations: `version.txt` (bare line), `pyproject.toml`,
`sunnify_engine.py` `__version__`, `Template.py` UI label,
`Sunnify.spec` (BOTH the `filevers`/`prodvers` numeric tuples AND the
string fields - the tuples were historically left stale),
`API_STATUS.md`, `web-app/sunnify-backend/app.py`, `SECURITY.md`
supported-versions table (shift rows).

NOT the version: `req.txt` pins, npm lockfiles, `Casks/sunnify.rb`
(the release workflow bumps the cask automatically - never touch it by hand).
The Android app takes its version from `version.txt`, so there is nothing to
bump in `android/`.

## 2. Changelog + commit

- Add `[X.Y.Z] - DATE` under `[Unreleased]` in `CHANGELOG.md`
  (Keep-a-Changelog format, `### Added/Fixed/Changed/Notes`), add the
  compare link at the bottom, repoint `[Unreleased]`
- Commit: `feat(desktop): vX.Y.Z - <summary> (closes #NN, ...)`, push main

## 3. Tag + draft release

```bash
git tag -a vX.Y.Z -m "vX.Y.Z"
git push origin vX.Y.Z
gh release create vX.Y.Z --draft --notes-file /tmp/notes-vX.Y.Z.md
```

DRAFT first, always. The build workflow uploads assets to the draft and
publishes it at the end. Publishing before assets exist means users see an
empty release, and (if immutable releases are enabled) publishing freezes
the asset list permanently - a published-empty release cannot be fixed.

Release-notes house style: `## what's changed`, lowercase `### added/fixed`
sections, bold lead phrase per bullet with `(closes #NN)`, `---`, the
standing "verifying this release" + "install via homebrew (macos)" footers,
`**full changelog**:` compare link, then the standing star-ask line:
`⭐ if sunnify saved you time, [star the repo](https://github.com/sunnypatell/sunnify-spotify-downloader) - stars are how people find it.`
Write with `--notes-file`, never inline heredoc (shell-escaped backticks
leak).

The Homebrew footer is exactly this. The full cask name is required:
Homebrew refuses a third-party cask installed by its short name until the
tap has been trusted, and naming it in full is what trusts it.

```bash
brew tap sunnypatell/sunnify https://github.com/sunnypatell/sunnify-spotify-downloader
brew install --cask sunnypatell/sunnify/sunnify
```

## 4. Build + publish

```bash
gh workflow run release.yml -f tag=vX.Y.Z
gh run watch
```

What the pipeline does, in order: validates the tag shape, refuses a stale
yt-dlp pin, builds every binary (Windows, Linux, macOS arm64 + Intel, Android)
via the `release-build.yml` reusable workflow (hash-locked deps, SHA-verified
FFmpeg, deterministic-build env vars, a CLI smoke of the Linux binary inside
a stock container with no display libraries, a boot of every app that fails when
the window closes on its own, a check that each macOS bundle runs on the macOS
it declares, per-binary SLSA L3 provenance attestation signed inside the
reusable workflow), installs the signed APK on Android 11 and 16 and uses it,
generates and attests the SBOM, blocks on a known CVE in any dependency the Python or Gradle lock pins (osv-scanner), builds and attests the source tarball,
writes `checksums.txt`, uploads everything (including the `*.sigstore.json`
offline bundles) to the draft, publishes it, splices the run's attestation
links into the release notes, then recomputes and pushes the Homebrew cask
bump to main.

## 5. After the run

```bash
git pull   # picks up the cask auto-update commit
```

Reply to any issues the release closes (house style: `@user shipped a fix in
[vX.Y.Z](link)`, "what was happening" / "what changes" headers, limitations
stated truthfully but woven in naturally - never as a labeled "caveat"
section - and an upgrade nudge).

## Dry-running the pipeline

Test end-to-end without touching main or users:

```bash
git tag -a vX.Y.Z-rc.1 -m "pipeline test" && git push origin vX.Y.Z-rc.1
gh release create vX.Y.Z-rc.1 --draft --notes "pipeline dry-run"
gh workflow run release.yml -f tag=vX.Y.Z-rc.1 -f dry_run=true
```

`dry_run` skips the cask job entirely and leaves the release as a draft.
Delete the draft + tag afterwards.

The tag can be on any commit whose `version.txt` says X.Y.Z. The workflow itself
has to run from `main`: with `--ref <branch>` it stops at **Sign android**, before
the phone check and the upload (see [the signing key](#the-android-signing-key)).

## Fixing a botched release

If the release is still a DRAFT: re-dispatch the workflow on the same tag;
the upload job is idempotent (delete-then-upload). `gh run rerun <id> --failed`
retries only the failed jobs at the original commit.

Dispatch only while `main` is still at the tag commit: the provenance records
the dispatching commit as the source. If a fix has to land on main first (a
workflow change, say), move the unpublished tag to it:
`gh release delete vX.Y.Z --yes --cleanup-tag` (removes the draft and the tag,
locally too), tag main again, recreate the draft, dispatch. Homebrew fetches
taps with `--tags --force`, so moving an unpublished tag strands nobody.

If the release is PUBLISHED: ship a patch release (vX.Y.Z+1). Don't replace
binaries under a published tag - users and the cask have already seen the
old digests, and re-running on a published tag is the exact mutable-release
pattern the attestation work exists to kill.

## The Android signing key

Android only updates an app when the new version is signed with the same key, so
this key can never be replaced. It is stored twice: as the secrets
`ANDROID_KEYSTORE` (the PKCS12 file in base64) and `ANDROID_KEYSTORE_PASSWORD`
of the `android-signing` environment on GitHub, and offline with the maintainer.
GitHub never shows a secret again, but a workflow can read it: if the offline
copy is lost, a one-off workflow on `main` that encrypts both secrets to a key
of yours and uploads the result gets it back. Never upload them unencrypted,
because anyone can download the artifacts of a public repository.
The release build refuses an APK signed by anything else
(`scripts/check_android_apk.py`), and SECURITY.md publishes the certificate's
fingerprint.

Only runs from `main` can use the environment. To test a changed workflow from a
branch all the way, add the branch to the environment's deployment rules first and
remove it afterwards.

## Moving the macOS floor

The oldest macOS the app runs on is whatever its newest library demands, and
a dependency can raise that in a minor release (Qt 6.12 went from 13 to 14.4).
`Sunnify.spec` states the floor in `LSMinimumSystemVersion`, and the macOS
build fails when a library in the bundle needs more
(`scripts/check_macos_floor.py`). When that happens, either pin the
dependency back or drop the older macOS on purpose: raise
`LSMinimumSystemVersion`, change the two macOS rows in the README's download
table and the cask's `depends_on macos:` (a test holds both to the spec), and
say it in the release notes. Homebrew only compares major releases, so the cask
names the major version; it is what stops `brew upgrade` from replacing a
working older version with one that cannot start.

## Maintenance that is NOT per-release

- **FFmpeg pins**: every few months, bump procedure documented at the top of
  `.github/workflows/release-build.yml`; the same change bumps it in
  `android/native/build.sh`
- **Android**: Dependabot's monthly Gradle PR is built and run on real Android
  versions by `android.yml`, so green means mergeable. The release checks its
  libraries for known CVEs, but not Python's own OpenSSL and SQLite, which come
  with Chaquopy, nor FFmpeg: keep both current. Two things Dependabot can't do:
  once a year, move `targetSdk` to the newest Android (see `android/README.md`),
  and move the app to the next Python together with the desktop builds, once
  [Chaquopy](https://chaquo.com/chaquopy/doc/current/versions.html) has it
- **Python**: once a year. A minor stops getting Windows and macOS installers two
  years after its release, in October, and an app built on it keeps whatever it
  last had. Once every locked dependency has wheels for the next one, move the
  `python-version` lines (`release-build.yml`, `lock-check.yml`, `lint.yml`,
  `api-status.yml`, `.github/actions/build-android/action.yml`), `version` in
  `android/app/build.gradle.kts`, the comment in `tests.yml`, `PYTHON_VERSION` in
  `web-app/sunnify-backend/render.yaml` and the version named in `CONTRIBUTING.md`
  and `android/README.md` together
- **Dependency pins**: Dependabot opens one grouped PR per ecosystem per
  month (action SHAs, python, npm); merging it is the whole job - the
  `lock-check.yml` gate proves the hash lock still resolves on every release
  platform (including macOS Intel) before it can merge. The `requirements-build.txt` hash lock
  regenerates with:
  `uv pip compile requirements-build.in --universal --generate-hashes -o requirements-build.txt`
- Everything else (CodeQL, Scorecard, zizmor/actionlint, stale-bot) is
  scheduled and input-free
