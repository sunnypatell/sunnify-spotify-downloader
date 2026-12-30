# Sunnify for Android

The Android app runs the same engine as the desktop app and the
[CLI](CLI.md), on the phone itself: the same YouTube matcher, file naming, tag
writer and resume manifest. There is no server in between and nothing to pair.
It needs Android 11 or newer on a 64-bit phone or tablet.

Sunnify is not on the Play Store. The APK comes from the
[releases page](https://github.com/sunnypatell/sunnify-spotify-downloader/releases/latest),
like every other download.

## Install

1. On the phone, open the
   [latest release](https://github.com/sunnypatell/sunnify-spotify-downloader/releases/latest)
   and download `Sunnify-Android.apk`.
2. Open the finished download. The first time, Android says that your browser may
   not install apps: tap **Settings**, turn on **Allow from this source**, and go
   back.
3. Tap **Install**. Play Protect may add a notice because it has not seen the
   app before.

**Samsung:** One UI blocks every app from outside a store while **Auto Blocker**
is on. Turn it off under **Settings > Security and privacy > Auto Blocker**,
install Sunnify, and turn it back on. It has to be off again for an update.
**Advanced Protection** in Android 16 and newer blocks such apps the same way.

## Download music

Paste a playlist, album or track link and tap **Download**, or use **Share** in
the Spotify app and pick Sunnify. More links can be added while one is running;
they wait their turn.

- **Where songs go:** `Download/Sunnify` in the phone's own storage, one folder
  per playlist or album. They appear in your music player on their own.
- **With the screen off:** a notification shows the progress and has a Stop
  button. The download goes on while you use other apps or lock the phone.
  Android 13 and newer ask first whether Sunnify may show notifications. Without
  that it downloads just the same, and you follow and stop it in the app.
- **Without a network:** if the connection drops, Sunnify waits up to ten minutes
  for it to come back and then fetches the songs it missed.
- **Long playlists:** from Android 15 on, an app may download in the background for
  six hours, and opening the app starts the count again. If a playlist takes longer
  than that, Sunnify stops cleanly and keeps the link. Open the app and tap
  **Download**: saved songs are skipped.
- **Interrupted runs:** the same applies when the phone restarts or the app is
  closed. The link is still there the next time you open Sunnify.

Some phones end background work to save battery, whatever the app does. If
downloads stop when the screen turns off, set Sunnify's battery use to
**Unrestricted** in its app info. [dontkillmyapp.com](https://dontkillmyapp.com)
has the steps for each brand.

## Another folder or an SD card

**Settings > Choose folder** takes a folder in the phone's storage or on an SD
card, such as `Music`, and Sunnify makes its own `Sunnify` folder in there. Android
does not offer the top of the storage or the card, nor Download itself, so pick or
create a folder inside.

Android protects those folders, so Sunnify asks for **All files access** the first
time. It is only needed for a folder of your own, or after a reinstall (see
[Updates](#updates)), and only used to write your music there. A new install needs
no permission for the default folder.

## Updates

Sunnify looks for a new release when you open it and shows a card with the
version number. **Update** downloads the new APK in your browser. Open it and
Android offers to update the app: the new version replaces the old one, and your
settings, folder, cookies and unfinished links stay as they are.

[Obtainium](https://github.com/ImranR98/Obtainium) works too: add
`https://github.com/sunnypatell/sunnify-spotify-downloader` as the source.

Updating never needs an uninstall. Only when Android says that the app **conflicts
with an existing package** was the copy on the phone signed with another key: it did
not come from this repository, so remove it and install the one from the releases
page. With any other **App not installed** message, keep the app you have, free some
space and download the file again.

After an uninstall your music stays where it is, but Android then treats those files
as another app's. If you install Sunnify again, it still skips the songs it finds.
When there are playlists or albums from before, it asks for **All files access** as
soon as it opens, because it cannot read its own records or replace a song there
without it.

## Developer verification

Google is introducing
[developer verification](https://developer.android.com/developer-verification):
certified Android phones will only install apps whose developer has registered with
Google. It began in September 2026 with app stores in four countries. The
[worldwide rollout](https://developer.android.com/blog/posts/android-developer-verification-2027)
starts with more stores in January 2027 and reaches apps you download yourself,
like this one, over the following months.

Sunnify is not registered. Android keeps a way in for such apps, set up once per
phone:

1. Turn on
   [developer options](https://developer.android.com/studio/debug/dev-options#enable):
   open **Settings > About phone** (on a Samsung also **Software information**) and
   tap **Build number** seven times.
2. In **Settings > System > Developer options** (on a Samsung at the end of
   Settings), turn on **Allow apps from unverified developers**, confirm that nobody
   is telling you to do this, and restart the phone.
3. Come back after one day, confirm with your fingerprint, face or PIN, and
   choose to allow it indefinitely.

From then on, Android shows a warning and an **Install anyway** button. Keep such apps
allowed, as updates need it as well. Developer options themselves can be turned off
again. Google describes the steps
[here](https://support.google.com/android/answer/17588095).

Installing from a computer with `adb install -r Sunnify-Android.apk` works without
it (on a Samsung with Auto Blocker off), and so do phones without Google's
certification.

## Check what you downloaded

Every release is signed with one certificate, and Android refuses an update signed
with any other. Its fingerprint is in
[SECURITY.md](../SECURITY.md#the-android-signing-certificate). With the
[GitHub CLI](https://cli.github.com) you can also verify that the file was built
from this repository:

```bash
gh attestation verify Sunnify-Android.apk \
  --repo sunnypatell/sunnify-spotify-downloader \
  --signer-workflow sunnypatell/sunnify-spotify-downloader/.github/workflows/release-build.yml
```

## When something goes wrong

- **"Not found" or a wrong song:** the matcher is the same as on the desktop.
  [Troubleshooting](../README.md#troubleshooting) applies.
- **YouTube blocks your network:** tap **Try again** first, as YouTube often
  refuses only some of the songs. Then switch between Wi-Fi and mobile data. After
  several hundred songs in one go it can refuse every song for a while: change the
  connection, or run the link again a few hours later. Saved songs are skipped. If that
  is not enough, **Settings > YouTube cookies** takes a `cookies.txt` file exported
  from a browser. The [cookies guide](CLI.md#youtube-cookies) says how to make one,
  and the JavaScript runtime it asks for is already in the app. Sunnify keeps a
  private copy, so delete the file from your phone afterwards.
- **Anything else:** **Settings > Share log** puts the log in an email, a chat or
  a file. It has your phone's model and Android version, the kind of connection, and
  the links, songs and folders of your downloads. Attach it to a
  [bug report](https://github.com/sunnypatell/sunnify-spotify-downloader/issues/new/choose).

Building the app yourself is described in
[`android/README.md`](../android/README.md).
