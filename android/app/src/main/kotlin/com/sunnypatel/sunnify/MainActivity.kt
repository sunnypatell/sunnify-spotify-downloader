package com.sunnypatel.sunnify

import android.Manifest
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts.OpenDocument
import androidx.activity.result.contract.ActivityResultContracts.OpenDocumentTree
import androidx.activity.result.contract.ActivityResultContracts.RequestPermission
import androidx.compose.runtime.getValue
import androidx.core.net.toUri
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.lifecycleScope
import com.sunnypatel.sunnify.ui.SunnifyApp
import java.io.File
import java.io.IOException
import kotlin.system.exitProcess
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity(), Actions {
    private val notices = registerForActivityResult(RequestPermission()) {}
    private val folders = registerForActivityResult(OpenDocumentTree()) { it?.let(::useFolder) }
    private val cookies = registerForActivityResult(OpenDocument()) { it?.let(::useCookies) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        Downloads.start(this)
        // a rotated or reopened window still carries the link it was first opened with
        val seen = Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY and intent.flags != 0
        if (savedInstanceState == null && !seen) take(intent)
        setContent {
            val state by Downloads.state.collectAsStateWithLifecycle()
            SunnifyApp(state, this)
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        take(intent)
    }

    override fun onStart() {
        super.onStart()
        visible = true
        Downloads.cameToFront()
    }

    override fun onStop() {
        super.onStop()
        visible = false
        // python cannot start twice in a process, so another try needs a new one
        if (Downloads.state.value.fatal.isNotEmpty() && !isChangingConfigurations) exitProcess(0)
    }

    private fun take(intent: Intent) {
        if (intent.action != Intent.ACTION_SEND) return
        Downloads.shared()
        // up to android 12 anything in there that only the sender knows throws, whatever is asked for
        val text = runCatching { intent.getCharSequenceExtra(Intent.EXTRA_TEXT)?.toString() }.getOrNull()
        submit(text.orEmpty())
    }

    override fun submit(text: String) {
        // once refused, a second question would only be in the way
        if (Build.VERSION.SDK_INT >= 33 && !shouldShowRequestPermissionRationale(Manifest.permission.POST_NOTIFICATIONS)) {
            notices.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
        Downloads.submit(text)
    }

    override fun stop() = Downloads.stop()

    override fun openSong(song: Song) {
        Storage.play(this, song.file) { Downloads.say(it) }
    }

    override fun openFolder() {
        val last = Downloads.state.value.run?.songs?.firstOrNull { File(it.file).exists() }
        val folder = last?.let { File(it.file).parent } ?: Downloads.folder()
        if (!Storage.openFolder(this, folder)) {
            Downloads.say("No file manager here opens a folder. Your songs are in ${Storage.shown(this, folder)}")
        }
    }

    override fun set(key: String, value: String) {
        Downloads.set(key, value)
    }

    override fun chooseFolder() {
        if (!attempt { folders.launch(null) }) Downloads.say("This phone has no folder picker")
    }

    private fun useFolder(tree: Uri) {
        val folder = Storage.fromPicker(this, tree)
        if (folder != null) Downloads.useFolder(folder)
        else Downloads.say("Choose a folder in the phone's own storage or on the SD card")
    }

    override fun resetFolder() {
        Downloads.useFolder(null)
    }

    override fun chooseCookies() {
        if (!attempt { cookies.launch(arrayOf("*/*")) }) Downloads.say("This phone has no file picker")
    }

    private fun useCookies(picked: Uri) {
        lifecycleScope.launch(Dispatchers.IO) {
            val copy = File(filesDir, "cookies.new")
            try {
                contentResolver.openInputStream(picked)!!.use { from ->
                    copy.outputStream().use { to ->
                        // a file in the cloud does not say how large it is
                        var room = LARGEST_COOKIES
                        val part = ByteArray(DEFAULT_BUFFER_SIZE)
                        while (true) {
                            val size = from.read(part)
                            if (size < 0) break
                            room -= size
                            if (room < 0) throw IOException("more than $LARGEST_COOKIES bytes")
                            to.write(part, 0, size)
                        }
                    }
                }
                Downloads.useCookies(copy)
            } catch (e: Exception) { // the other app's too
                copy.delete()
                Downloads.say("That file could not be copied")
            }
        }
    }

    override fun clearCookies() {
        Downloads.clearCookies()
    }

    override fun allowFolderAccess() {
        val app = Uri.fromParts("package", packageName, null)
        if (!show(Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, app))) {
            show(Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION))
        }
    }

    override fun dismissMessage() = Downloads.dismissMessage()

    override fun dismissUpdate() = Downloads.dismissUpdate()

    override fun dismissStar() = Downloads.dismissStar()

    override fun shareLog() {
        if (!Storage.shareLog(this)) Downloads.say("There is no log yet")
    }

    override fun open(url: String) {
        if (!show(Intent(Intent.ACTION_VIEW, url.toUri()))) Downloads.say("No browser here opens $url")
    }

    companion object {
        private const val LARGEST_COOKIES = 10_000_000

        /** Whether the user is looking at the app, so that no notice repeats what is on screen. */
        @Volatile
        var visible = false
            private set
    }
}
