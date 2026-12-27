package com.sunnypatel.sunnify.demo

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.Shader
import androidx.core.graphics.createBitmap
import com.sunnypatel.sunnify.AppState
import com.sunnypatel.sunnify.Run
import com.sunnypatel.sunnify.SettingRow
import com.sunnypatel.sunnify.Song
import com.sunnypatel.sunnify.SongState
import com.sunnypatel.sunnify.Update
import java.io.ByteArrayOutputStream
import kotlin.random.Random

internal const val LINK = "https://open.spotify.com/album/79dL7FLiJFOO0EoehUHQBv"

private const val RELEASES = "https://github.com/sunnypatell/sunnify-spotify-downloader/releases"

private const val BLOCKED = "YouTube is asking this network to prove it isn't a bot, so downloads are being refused. " +
    "This is applied to your IP, not to Sunnify: try another network or connection, wait a few hours, or use YouTube " +
    "cookies (see the docs)."

private val names = listOf(
    "Paper lanterns" to "Coastal Radio",
    "Everything we said on the ferry home, and what the harbour lights made of it afterwards" to "The Long Weekend, Mara Lind, Coastal Radio",
    "Second summer" to "Coastal Radio",
    "ليالي الصيف" to "نور",
    "한여름 밤의 산책" to "하늘",
    "Νυχτερινή διαδρομή" to "Θάλασσα",
    "Halfway to Lisbon" to "Coastal Radio",
    "Slow tide" to "Coastal Radio, Mara Lind",
    "Overnight" to "Coastal Radio",
    "Satellite town" to "Coastal Radio",
    "Glass houses" to "Coastal Radio",
    "The last tram" to "Coastal Radio",
    "Morning static" to "Coastal Radio",
)

internal fun song(index: Int): Song {
    val (title, artists) = names[index % names.size]
    return Song(
        "id$index", title, artists, "Paper lanterns", "${2003 + index % 20}", "demo:$index", SongState.Saved,
        file = "/storage/emulated/0/Download/Sunnify/$title.mp3",
    )
}

private fun songs(count: Int, change: (Int, Song) -> Song = { _, it -> it }) =
    List(count) { change(it, song(it).copy(cover = "demo:3")) }.reversed()

private val album = Run(LINK, "album", "Paper lanterns - Coastal Radio", 13, 13, status = "Download Complete!", running = false, songs = songs(13))

internal fun demoState(name: String, art: String?): AppState {
    val app = AppState(ready = true, rows = demoRows, values = demoValues, versions = demoVersions)
    val running = album.copy(
        done = 7, failed = 1, running = true, status = "Tags added successfully",
        songs = songs(12) { index, song ->
            when (index) {
                in 8..11 -> song.copy(state = SongState.Working, file = "")
                5 -> song.copy(state = SongState.Failed, note = "'${song.title}' not found on YouTube", file = "")
                2 -> song.copy(state = SongState.Skipped)
                else -> song
            }
        }.let { if (art != null) it.map { song -> song.copy(cover = art) } else it },
    )
    val single = album.copy(kind = "track", name = "Single Track Download", done = 1, total = 0, songs = songs(1))
    return when (name) {
        "starting" -> AppState()
        "fatal" -> AppState(fatal = "ModuleNotFoundError: No module named 'yt_dlp'")
        "idle" -> app
        "draft" -> app.copy(draft = LINK)
        "message" -> app.copy(draft = "https://example.com/mixtape", message = "Not a Spotify playlist, album or track link: https://example.com/mixtape")
        "access" -> app.copy(needsFolderAccess = true, values = demoValues + ("download_path" to "/storage/emulated/0/Music/Spotify"))
        "update" -> app.copy(update = Update("2.13.0", "$RELEASES/download/v2.13.0/Sunnify-Android.apk", "$RELEASES/tag/v2.13.0"))
        "star" -> app.copy(run = running.copy(done = 1, failed = 0, songs = running.songs.takeLast(5)), askStar = true)
        "looking" -> app.copy(run = Run(LINK, "album", status = "Scraping started..."))
        "running", "live" -> app.copy(run = running.copy(failed = 0))
        "running_failed" -> app.copy(run = running)
        "queued" -> app.copy(run = running, queued = listOf("a", "b"), message = "Queued 1 link, 2 waiting")
        "stopping" -> app.copy(run = running.copy(stopping = true, status = "Stopping. Songs in progress finish first."))
        // what a stop cuts off is not saved, without a reason
        "stopped" -> app.copy(
            run = running.copy(
                running = false, failed = 0, status = "Download cancelled",
                songs = songs(9) { index, song -> if (index > 6) song.copy(state = SongState.Failed, file = "") else song },
            ),
        )
        "finished" -> app.copy(run = album)
        "queue_done" -> app.copy(
            run = album,
            message = "Done, but check 2 of 5 links:\n• Late night drive: 2 of 40 songs failed\n" +
                "• https://open.spotify.com/playlist/37i9dQZF1DX0XUsuxWHRQd: Can't reach Spotify. Check your connection and try again.",
        )
        "resumed" -> app.copy(run = album.copy(done = 0, total = 0, skipped = 13, songs = emptyList()))
        "failures" -> app.copy(
            run = album.copy(
                failed = 2, status = "Done! 2 tracks failed, listed in \"Failed downloads.txt\" in the playlist folder",
                songs = songs(13) { index, song ->
                    when (index) {
                        6 -> song.copy(state = SongState.Failed, note = "'${song.title}' not found on YouTube", file = "")
                        1 -> song.copy(state = SongState.Failed, note = "YouTube did not answer - '${song.title}' skipped", file = "")
                        else -> song
                    }
                },
            ),
        )
        "closest" -> app.copy(
            values = demoValues + ("loose_match" to "true"),
            run = album.copy(
                status = "Download Complete! 2 closest results to check, listed in \"Closest results.txt\" in the playlist folder",
                songs = songs(13) { index, song -> if (index in 3..4) song.copy(note = "closest result") else song },
            ),
        )
        "single" -> app.copy(run = single)
        "single_running" -> app.copy(run = single.copy(done = 0, running = true, status = "Scraping started...", songs = listOf(song(0).copy(state = SongState.Working, file = ""))))
        "single_closest" -> app.copy(
            run = single.copy(
                status = "Download Complete! Saved from the closest result, not a confident match: play it to check it is the right song",
                songs = listOf(song(4).copy(note = "closest result")),
            ),
        )
        "single_failed" -> app.copy(
            run = single.copy(done = 0, failed = 1, status = "'Second summer' not found on YouTube", songs = listOf(song(2).copy(state = SongState.Failed, file = "", note = "'Second summer' not found on YouTube"))),
        )
        "blocked" -> app.copy(
            run = album.copy(
                failed = 13, status = "Done! 13 tracks failed. $BLOCKED",
                songs = songs(13) { _, song -> song.copy(state = SongState.Failed, file = "", note = "YouTube blocked this network - '${song.title}' skipped") },
            ),
        )
        "offline" -> app.copy(run = Run(LINK, "album", status = "Can't reach Spotify. Check your connection and try again.", running = false))
        "settings_flac" -> app.copy(values = demoValues + mapOf("format" to "flac", "filename_style" to "song", "download_path" to "/storage/emulated/0/Music/Spotify", "cookies_file" to "/x/cookies.txt"))
        else -> app
    }
}

private val demoVersions = mapOf("Sunnify" to "2.12.0", "yt-dlp" to "2026.12.12", "FFmpeg" to "9.1", "Python" to "3.14.2")

private val demoValues = mapOf(
    "download_path" to "", "format" to "mp3", "quality" to "192", "include_track_number" to "false",
    "filename_style" to "song_artist", "sample_rate" to "auto", "loose_match" to "false", "cover_size" to "640", "lyrics" to "false",
    "add_meta_tags" to "true", "cookies_file" to "",
)

private val demoRows = listOf(
    SettingRow("download_path", "Download folder", "Each playlist or album becomes its own folder inside this directory.", "path"),
    SettingRow(
        "format", "Audio format",
        "mp3 plays everywhere. m4a is smaller at the same quality. flac and wav keep the source audio with nothing further lost (much larger files).",
        "choice", listOf("mp3", "m4a", "opus", "flac", "wav").map { it to it },
    ),
    SettingRow(
        "quality", "Audio quality",
        "Applies to mp3, m4a and opus. The source is YouTube's ~128 kbps audio, so higher settings lose less of it but can't add to it.",
        "choice", listOf("128", "192", "256", "320").map { it to "$it kbps" }, listOf("mp3", "m4a", "opus"),
    ),
    SettingRow(
        "include_track_number", "Track number in filename",
        "Off → \"Song - Artist.mp3\".   On → \"01. Song - Artist.mp3\".   Files sort in playlist order in your file manager.", "bool",
    ),
    SettingRow(
        "filename_style", "Filename style",
        "\"Song only\" keeps the artist out of the filename; every tag (artist, album, art) is still written, and two different songs with the " +
            "same title get a short id suffix instead of overwriting each other. Applies to new downloads; files already on disk keep their names.",
        "choice", listOf("song_artist" to "Song - Artist", "artist_song" to "Artist - Song", "song" to "Song only"),
    ),
    SettingRow(
        "sample_rate", "Sample rate",
        "auto keeps the source rate (48 or 44.1 kHz). 44.1 kHz matches CDs and older players. Applies to mp3, flac and wav; opus and m4a keep their source rate.",
        "choice", listOf("auto" to "auto (keep source)", "44100" to "44.1 kHz", "48000" to "48 kHz"), listOf("mp3", "flac", "wav"),
    ),
    SettingRow(
        "loose_match", "Use closest result if no match",
        "Off (default): skips a track rather than risk the wrong audio. On: falls back to the closest result by length, which recovers songs whose " +
            "YouTube title is in another script (Greek, Cyrillic, Korean) but may let an occasional cover or remix slip through.",
        "bool",
    ),
    SettingRow(
        "cover_size", "Cover art size",
        "640 px looks sharpest on phones and computers. Choose 300 px if an older MP3 player, Walkman or car stereo shows no cover art. Applies to new downloads.",
        "choice", listOf("640" to "640 px (sharpest)", "300" to "300 px (older players)"),
    ),
    SettingRow(
        "lyrics", "Embed lyrics",
        "Off (default). On: looks up each song's lyrics on lrclib.net and writes them into the file's tags. The artist and title are sent to that " +
            "service. Songs without a confident match stay without lyrics. Needs 'Add Meta Tags' to be on.",
        "bool",
    ),
    SettingRow(
        "add_meta_tags", "Add Meta Tags",
        "On (default): writes the title, artists, album and cover art into each song. Off: new songs are saved without any of it.",
        "bool",
    ),
    SettingRow(
        "cookies_file", "YouTube cookies",
        "Only needed when YouTube asks your network to prove it isn't a bot. Takes a cookies.txt file exported from a browser that is signed in to YouTube.",
        "path",
    ),
)

/** Album art drawn here, so nobody's real cover ends up in a screenshot. */
internal fun drawnCover(url: String): ByteArray {
    val seed = url.substringAfter(':').toIntOrNull() ?: 0
    val random = Random(seed * 7919 + 3)
    val size = 640
    val bitmap = createBitmap(size, size)
    val canvas = Canvas(bitmap)
    val hue = random.nextFloat() * 360
    fun tone(turn: Float, saturation: Float, value: Float) = Color.HSVToColor(floatArrayOf((hue + turn) % 360, saturation, value))
    val paint = Paint(Paint.ANTI_ALIAS_FLAG)
    paint.shader = LinearGradient(0f, 0f, 0f, 640f, tone(0f, .55f, .98f), tone(40f, .75f, .35f), Shader.TileMode.CLAMP)
    canvas.drawPaint(paint)
    paint.shader = null
    paint.color = tone(180f, .25f, 1f)
    canvas.drawCircle(200f + random.nextInt(240), 230f, 90f + random.nextInt(50), paint)
    for (band in 0..4) {
        paint.color = tone(20f + band * 14, .7f, .6f - band * .1f)
        canvas.drawOval(-200f + random.nextInt(200), 380f + band * 55, 700f + random.nextInt(260), 700f + band * 60, paint)
    }
    return ByteArrayOutputStream().also { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }.toByteArray()
}
