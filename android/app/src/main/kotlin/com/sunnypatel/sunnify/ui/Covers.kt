package com.sunnypatel.sunnify.ui

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.http.HttpResponseCache
import android.util.LruCache
import androidx.compose.runtime.Composable
import androidx.compose.runtime.State
import androidx.compose.runtime.produceState
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalContext
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.net.URI
import javax.net.ssl.HttpsURLConnection
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

/** Cover art by address: fetched once, kept on disk by the platform's http cache and in memory per size. */
internal object Covers {
    private const val DISK_BYTES = 32L * 1024 * 1024
    private const val MEMORY_BYTES = 24 * 1024 * 1024
    private const val LARGEST_FILE = 4 * 1024 * 1024
    private const val TIMEOUT_MS = 10_000

    /** Where the bytes come from; the demo screens draw their own. */
    @Volatile
    var source: (String) -> ByteArray? = ::fetch

    private val memory = object : LruCache<String, ImageBitmap>(MEMORY_BYTES) {
        override fun sizeOf(key: String, value: ImageBitmap) = value.width * value.height * 4
    }

    // songs of one album ask for the same picture at the same moment; the first one fetches it
    private val locks = Array(4) { Mutex() }

    private fun key(url: String, pixels: Int) = "$pixels $url"

    fun ready(url: String, pixels: Int): ImageBitmap? = if (url.isEmpty()) null else memory[key(url, pixels)]

    suspend fun load(context: Context, url: String, pixels: Int): ImageBitmap? {
        if (url.isEmpty()) return null
        ready(url, pixels)?.let { return it }
        return locks[Math.floorMod(url.hashCode(), locks.size)].withLock {
            ready(url, pixels) ?: withContext(Dispatchers.IO) {
                keepOnDisk(context)
                source(url)?.let { decode(it, pixels) }
            }?.also { memory.put(key(url, pixels), it) }
        }
    }

    private fun keepOnDisk(context: Context) {
        if (HttpResponseCache.getInstalled() != null) return
        try {
            HttpResponseCache.install(File(context.cacheDir, "covers"), DISK_BYTES)
        } catch (_: IOException) {
            // covers then come from the network each time
        }
    }

    private fun decode(bytes: ByteArray, pixels: Int): ImageBitmap? {
        val options = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size, options)
        val side = minOf(options.outWidth, options.outHeight)
        if (side <= 0) return null
        options.inJustDecodeBounds = false
        options.inSampleSize = maxOf(1, Integer.highestOneBit(maxOf(1, side / pixels)))
        options.inPreferredConfig = Bitmap.Config.ARGB_8888
        return BitmapFactory.decodeByteArray(bytes, 0, bytes.size, options)?.asImageBitmap()
    }

    private fun fetch(url: String): ByteArray? {
        val address = runCatching { URI(url).toURL() }.getOrNull()
        if (address?.protocol != "https") return null
        return try {
            val connection = address.openConnection() as HttpsURLConnection
            connection.connectTimeout = TIMEOUT_MS
            connection.readTimeout = TIMEOUT_MS
            connection.inputStream.use(::readAll)
        } catch (_: IOException) {
            null
        }
    }

    private fun readAll(stream: InputStream): ByteArray? {
        val out = ByteArrayOutputStream()
        val chunk = ByteArray(16 * 1024)
        while (true) {
            val count = stream.read(chunk)
            if (count < 0) return out.toByteArray()
            out.write(chunk, 0, count)
            if (out.size() > LARGEST_FILE) return null
        }
    }
}

/** The picture at [url], sized for a square of [pixels]; null until it is there. */
@Composable
internal fun rememberCover(url: String, pixels: Int): State<ImageBitmap?> {
    val context = LocalContext.current.applicationContext
    return produceState(Covers.ready(url, pixels), url, pixels) {
        value = Covers.ready(url, pixels) ?: Covers.load(context, url, pixels)
    }
}
