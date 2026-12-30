package com.sunnypatel.sunnify

import android.Manifest
import android.content.Context
import android.content.Intent
import android.os.Build
import androidx.compose.ui.test.ExperimentalTestApi
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.v2.createEmptyComposeRule
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.rule.GrantPermissionRule
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A link shared from another app, all the way to a song on the screen, with a made-up engine. */
@OptIn(ExperimentalTestApi::class)
@RunWith(AndroidJUnit4::class)
class ShareTest {
    @get:Rule
    val permission: GrantPermissionRule =
        if (Build.VERSION.SDK_INT >= 33) GrantPermissionRule.grant(Manifest.permission.POST_NOTIFICATIONS)
        else GrantPermissionRule.grant()

    @get:Rule
    val screen = createEmptyComposeRule()

    @Test
    fun a_shared_link_ends_as_a_song_on_the_screen() {
        val asked = mutableListOf<String>()
        Downloads.engine = object : Engine {
            override fun start(context: Context) = Unit
            override fun versions() = emptyMap<String, String>()
            override fun form() = Form(emptyList(), emptyMap())
            override fun set(key: String, value: String) = form()
            override fun useCookies(picked: File): String? = null
            override fun dropCookies() = Unit
            override fun findLinks(text: String) = Links(listOf(SHORT), "").also { asked += text }
            override fun fullLink(link: String) = LINK.also { assertEquals(SHORT, link) }
            override fun problem(link: String, folder: String): Problem? = null
            override fun lockedOut(folder: String) = false
            override fun cancel() = Unit
            override fun checkUpdate(): Update? = null
            override fun claimStar() = false
            override fun log(words: String, broke: Boolean) = Unit
            override fun download(link: String, folder: String, listener: EngineListener) {
                val song = """"title": "Shared Song", "artists": "Somebody", "file": "/nowhere/song.mp3""""
                listener.onEvent("run_started", """{"folder": "$folder"}""")
                listener.onEvent("track_started", """{$song, "album": "", "release_date": "", "cover": ""}""")
                listener.onEvent("track_done", """{$song, "closest": false}""")
                listener.onEvent("finished", """{"message": "Download Complete!"}""")
                listener.onEvent("run_summary", """{"skipped": 0, "failed": 0}""")
            }
        }
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val share = Intent(context, MainActivity::class.java)
            .setAction(Intent.ACTION_SEND)
            .setType("text/plain")
            .putExtra(Intent.EXTRA_TEXT, "Listen to this: $SHORT")
        ActivityScenario.launch<MainActivity>(share).use {
            screen.waitUntilAtLeastOneExists(hasText("Shared Song", substring = true), 20_000)
            screen.waitUntilAtLeastOneExists(hasText("Download Complete!", substring = true), 20_000)
        }
        assertEquals(listOf("Listen to this: $SHORT"), asked)
        assertEquals(LINK, Downloads.state.value.run!!.link)
        assertEquals(SongState.Saved, Downloads.state.value.run!!.songs.single().state)
    }

    private companion object {
        const val SHORT = "https://spotify.link/abc123"
        const val LINK = "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC"
    }
}
