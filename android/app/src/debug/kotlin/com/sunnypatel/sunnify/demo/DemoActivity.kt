package com.sunnypatel.sunnify.demo

import android.os.Bundle
import android.util.Log
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.sunnypatel.sunnify.Actions
import com.sunnypatel.sunnify.AppState
import com.sunnypatel.sunnify.Run
import com.sunnypatel.sunnify.Song
import com.sunnypatel.sunnify.SongState
import com.sunnypatel.sunnify.ui.Covers
import com.sunnypatel.sunnify.ui.LicenceText
import com.sunnypatel.sunnify.ui.Licences
import com.sunnypatel.sunnify.ui.PageTheme
import com.sunnypatel.sunnify.ui.Settings
import com.sunnypatel.sunnify.ui.SunnifyApp
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update

/** Every screen with made-up data and no engine, for screenshots: pick one with the "state" extra. */
class DemoActivity : ComponentActivity(), Actions {
    private val state = MutableStateFlow(AppState())

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        if (!intent.hasExtra("art")) Covers.source = ::drawnCover
        val name = intent.getStringExtra("state") ?: "idle"
        state.value = demoState(name, intent.getStringExtra("art"))
        setContent {
            val now by state.collectAsStateWithLifecycle()
            when (name) {
                "settings", "settings_flac" -> PageTheme { Settings(now, this, "", ::finish) {} }
                "licences" -> PageTheme { Licences(::finish) {} }
                "licence" -> PageTheme { LicenceText(intent.getIntExtra("index", 0), now.versions["Sunnify"].orEmpty(), this, ::finish) }
                else -> SunnifyApp(now, this)
            }
            if (name == "live") LaunchedEffect(Unit) { live(intent.getIntExtra("songs", 200)) }
        }
    }

    /** A long run in fast motion: five songs at a time and several changes a second. */
    private suspend fun live(total: Int) {
        state.update { it.copy(run = Run(LINK, "playlist", name = "Late night drive", total = total, status = "Downloading $total tracks...")) }
        for (index in 0 until total + 5) {
            delay(120)
            state.update { app ->
                val run = app.run ?: return@update app
                val landed = run.songs.map {
                    if (it.id == "live${index - 5}") it.copy(state = if (index % 9 == 0) SongState.Failed else SongState.Saved, file = "/x.mp3", note = if (index % 9 == 0) "'${it.title}' not found on YouTube" else "") else it
                }
                val next = if (index < total) listOf(song(index).copy(id = "live$index", state = SongState.Working)) else emptyList()
                app.copy(
                    run = run.copy(
                        songs = next + landed,
                        done = maxOf(0, index - 4),
                        failed = landed.count { it.state == SongState.Failed },
                        status = if (index % 2 == 0) "Tags added successfully" else "Downloading $total tracks...",
                        running = index < total + 4,
                    ),
                )
            }
        }
    }

    private fun did(what: String) {
        Log.i("SunnifyDemo", what)
    }

    override fun submit(text: String) {
        did("submit $text")
        state.update {
            when {
                "spotify" !in text -> it.copy(message = "Not a Spotify playlist, album or track link: $text")
                it.run?.running == true -> it.copy(queued = it.queued + text, message = "Queued 1 link, ${it.queued.size + 1} waiting")
                else -> it.copy(run = Run(text, "playlist", status = "Scraping started..."), message = "")
            }
        }
    }

    override fun stop() {
        did("stop")
        state.update { it.copy(run = it.run?.copy(stopping = true, status = "Stopping download..."), queued = emptyList()) }
    }

    override fun set(key: String, value: String) {
        did("set $key=$value")
        state.update { it.copy(values = it.values + (key to value)) }
    }

    override fun openSong(song: Song) = did("openSong ${song.title}")
    override fun openFolder() = did("openFolder")
    override fun chooseFolder() = set("download_path", "/storage/emulated/0/Music/Spotify")
    override fun resetFolder() = set("download_path", "")
    override fun chooseCookies() = set("cookies_file", "/x/cookies.txt")
    override fun clearCookies() = set("cookies_file", "")
    override fun allowFolderAccess() = did("allowFolderAccess")
    override fun dismissMessage() = state.update { it.copy(message = "") }
    override fun dismissUpdate() = state.update { it.copy(update = null) }
    override fun dismissStar() = state.update { it.copy(askStar = false) }
    override fun shareLog() = did("shareLog")
    override fun open(url: String) = did("open $url")
}
