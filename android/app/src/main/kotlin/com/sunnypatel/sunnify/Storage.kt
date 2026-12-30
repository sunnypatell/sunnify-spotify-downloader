package com.sunnypatel.sunnify

import android.app.DownloadManager
import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.Context
import android.content.Intent
import android.media.MediaScannerConnection
import android.net.Uri
import android.os.Environment
import android.os.storage.StorageManager
import android.provider.DocumentsContract
import androidx.core.content.FileProvider
import java.io.File
import java.io.IOException

/** Folders, and the ways other apps get to see what is in them. */
object Storage {
    private val downloads: File =
        Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS)

    val default = File(downloads, "Sunnify")

    fun hasAccess() = Environment.isExternalStorageManager()

    /** An app may fill the phone's Download folder without asking; everywhere else it has to. */
    fun needsAccess(folder: File) = !folder.startsWith(downloads) && !hasAccess()

    /** The real folder behind one from the system's picker, or null for a cloud or app folder. */
    fun fromPicker(context: Context, tree: Uri): File? {
        if (tree.authority != EXTERNAL) return null
        val (volume, path) = DocumentsContract.getTreeDocumentId(tree).split(":", limit = 2)
        val root = if (volume == "primary") {
            Environment.getExternalStorageDirectory()
        } else {
            context.getSystemService(StorageManager::class.java)
                .storageVolumes.firstOrNull { it.uuid.equals(volume, ignoreCase = true) }?.directory
        }
        val folder = File(root ?: return null, path)
        // playlists stay together in a folder of their own, as on the desktop
        return if (folder.name == "Sunnify") folder else File(folder, "Sunnify")
    }

    /** "Download/Sunnify" or "SD card/Music/Sunnify" for a full path. */
    fun shown(context: Context, path: String): String {
        val volumes = context.getSystemService(StorageManager::class.java).storageVolumes
        val home = volumes.firstOrNull { it.directory != null && File(path).startsWith(it.directory!!) }
        val inside = home?.let { File(path).relativeTo(it.directory!!).path } ?: return path
        return if (home.isPrimary) inside else "${home.getDescription(context)}/$inside"
    }

    /** Puts a song, or all songs in a folder, in the media library, where every player looks. */
    fun scan(context: Context, path: String) =
        MediaScannerConnection.scanFile(context, arrayOf(path), null, null)

    /** Opens a song in the user's player. [failed] hears why not. */
    fun play(context: Context, file: String, failed: (String) -> Unit) =
        MediaScannerConnection.scanFile(context, arrayOf(file), null) { _, uri ->
            // players read the media library, so its address for the song works in all of them
            val view = Intent(Intent.ACTION_VIEW)
                .setDataAndType(uri, uri?.let(context.contentResolver::getType) ?: "audio/*")
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            if (uri == null) failed("That song is not in its folder any more")
            else if (!context.show(view)) failed("No app on this phone plays that song")
        }

    fun openFolder(context: Context, folder: String): Boolean {
        val volumes = context.getSystemService(StorageManager::class.java).storageVolumes
        val home = volumes.firstOrNull { it.directory != null && File(folder).startsWith(it.directory!!) }
        val id = home?.let {
            "${if (it.isPrimary) "primary" else it.uuid}:${File(folder).relativeTo(it.directory!!).path}"
        }
        val files = Intent(Intent.ACTION_VIEW).setDataAndType(
            DocumentsContract.buildDocumentUri(EXTERNAL, id),
            DocumentsContract.Document.MIME_TYPE_DIR,
        )
        return context.show(files) || context.show(Intent(DownloadManager.ACTION_VIEW_DOWNLOADS))
    }

    /** Where the engine writes its log, under the folder it is given as XDG_STATE_HOME. */
    fun log(context: Context) = File(context.filesDir, "state/sunnify/logs/sunnify.log")

    /** The log with the one before it: at 1 MB the engine starts a new one. */
    fun logToShare(context: Context): File? {
        val log = log(context)
        val parts = listOf(File("${log.path}.1"), log).filter(File::exists)
        if (parts.isEmpty()) return null
        val whole = File(log.parentFile, "shared/${log.name}")
        return try {
            whole.parentFile?.mkdirs()
            whole.outputStream().use { out -> parts.forEach { part -> part.inputStream().use { it.copyTo(out) } } }
            whole
        } catch (e: IOException) {
            parts.last() // a full phone
        }
    }

    fun shareLog(context: Context): Boolean {
        val log = logToShare(context) ?: return false
        val uri = FileProvider.getUriForFile(context, "${context.packageName}.files", log)
        val send = Intent(Intent.ACTION_SEND)
            .setType("text/plain")
            .putExtra(Intent.EXTRA_STREAM, uri)
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        send.clipData = ClipData.newRawUri(log.name, uri)
        return context.show(Intent.createChooser(send, null))
    }

    private const val EXTERNAL = "com.android.externalstorage.documents"
}

/** Runs [open], which leads to another app; false when the phone has none for it. */
fun attempt(open: () -> Unit) = try {
    open()
    true
} catch (e: ActivityNotFoundException) {
    false
}

fun Context.show(intent: Intent): Boolean = attempt {
    try {
        startActivity(intent)
    } catch (e: SecurityException) {
        // a song an earlier install saved is not this one's to hand out, and players need no grant
        intent.removeFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        startActivity(intent)
    }
}
