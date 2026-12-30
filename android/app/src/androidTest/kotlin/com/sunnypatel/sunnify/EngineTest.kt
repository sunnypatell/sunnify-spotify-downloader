package com.sunnypatel.sunnify

import android.media.MediaMetadataRetriever
import android.media.MediaScannerConnection
import android.net.Uri
import android.os.Build
import android.provider.MediaStore
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import java.io.File
import java.util.concurrent.SynchronousQueue
import java.util.concurrent.TimeUnit
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.BeforeClass
import org.junit.Test
import org.junit.runner.RunWith

/**
 * The shared engine on a real device, without the network: what a new Python, Chaquopy, yt-dlp,
 * FFmpeg or target SDK can break and no test on a computer sees.
 */
@RunWith(AndroidJUnit4::class)
class EngineTest {
    private val folder = File(Storage.default, "Sunnify self test - Nobody")
    private val events = mutableListOf<Pair<String, JSONObject>>()

    @Before
    @After
    fun clean() {
        folder.deleteRecursively()
    }

    private fun run(format: String) {
        engine.set("format", format)
        events.clear()
        engine.download(LINK, Storage.default.path) { name, json ->
            synchronized(events) { events += name to JSONObject(json) }
        }
    }

    private fun all(name: String) = events.filter { it.first == name }.map { it.second }

    @Test
    fun every_tool_starts() {
        val versions = engine.versions()
        for (tool in listOf("FFmpeg", "QuickJS")) assertNotNull("$tool does not start", versions[tool])
        val runtime = Python.getInstance().getModule("sunnify_engine").callAttr("find_js_runtime")
        assertEquals("quickjs", runtime.asList()[0].toString())
    }

    @Test
    fun every_format_is_converted_tagged_and_in_the_media_library() {
        for (format in listOf("mp3", "m4a", "opus", "flac", "wav")) {
            clean()
            run(format)
            assertEquals("$format: $events", 2, all("track_done").size)
            val song = File(folder, "Tone 1 - Sunnify.$format")
            val found = scan(song)
            MediaMetadataRetriever().use {
                it.setDataSource(song.path)
                val length = it.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)!!.toInt()
                assertTrue("$format is $length ms long", length in 1900..2200)
                // android reads no tags from wav
                if (format == "wav") return@use
                assertEquals("Tone 1", it.extractMetadata(MediaMetadataRetriever.METADATA_KEY_TITLE))
                assertEquals("Sunnify", it.extractMetadata(MediaMetadataRetriever.METADATA_KEY_ARTIST))
                assertEquals("Self test", it.extractMetadata(MediaMetadataRetriever.METADATA_KEY_ALBUM))
                assertNotNull("$format has no cover", it.embeddedPicture)
                assertEquals(listOf("Tone 1", "Sunnify", "Self test", "1"), found)
            }
        }
    }

    @Test
    fun a_second_run_skips_what_the_first_one_saved() {
        run("mp3")
        val kept = folder.list()!!.toSet()
        assertEquals(setOf(".sunnify-manifest.jsonl", "Tone 1 - Sunnify.mp3", "Tone 2 - Sunnify.mp3"), kept)
        File(folder, "Tone 2 - Sunnify.mp3").delete()
        run("mp3")
        assertEquals("$events", 1, all("track_done").size)
        assertEquals(1, all("run_summary").single().getInt("skipped"))
        assertEquals(kept, folder.list()!!.toSet())
    }

    @Test
    fun the_shared_log_has_the_phone_and_the_part_before_it() {
        val before = File("${Storage.log(context).path}.1").apply { writeText("an older part\n") }
        engine.log("a line from the app", broke = true)
        val shared = Storage.logToShare(context)!!.readText()
        before.delete()
        assertTrue(shared, shared.startsWith("an older part\n"))
        assertTrue(shared, "phone=${Build.MANUFACTURER} ${Build.MODEL} android=${Build.VERSION.RELEASE}" in shared)
        assertTrue(shared, Regex("ERROR .* a line from the app\n$") in shared)
    }

    /** Title, artist, album and IS_MUSIC as the media library has them. */
    private fun scan(song: File): List<String?> {
        val answer = SynchronousQueue<Uri>()
        MediaScannerConnection.scanFile(context, arrayOf(song.path), null) { _, uri -> answer.offer(uri, 5, TimeUnit.SECONDS) }
        val uri = answer.poll(20, TimeUnit.SECONDS)
        assertNotNull("$song is not in the media library", uri)
        val columns = arrayOf(
            MediaStore.Audio.Media.TITLE,
            MediaStore.Audio.Media.ARTIST,
            MediaStore.Audio.Media.ALBUM,
            MediaStore.Audio.Media.IS_MUSIC,
        )
        return context.contentResolver.query(uri!!, columns, null, null, null)!!.use {
            it.moveToFirst()
            columns.indices.map(it::getString)
        }
    }

    companion object {
        private const val LINK = "https://open.spotify.com/playlist/selftest"
        private val context = InstrumentationRegistry.getInstrumentation().targetContext
        private val engine = PythonEngine()

        @JvmStatic
        @BeforeClass
        fun start() {
            engine.start(context)
            val assets = InstrumentationRegistry.getInstrumentation().context.assets
            val builtins = Python.getInstance().builtins
            val names: PyObject = builtins.callAttr("dict")
            names.callAttr("__setitem__", "tone", assets.open("tone.webm").readBytes())
            builtins.callAttr("exec", assets.open("offline.py").bufferedReader().readText(), names)
        }
    }
}
