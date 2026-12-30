package com.sunnypatel.sunnify

import android.app.ActivityManager
import android.content.Context
import android.os.Build
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.io.File
import org.json.JSONArray
import org.json.JSONObject

/** Python calls this by name for everything a run has to say, from the thread it happens on. */
fun interface EngineListener {
    fun onEvent(name: String, json: String)
}

data class Links(val links: List<String>, val other: String)

data class Problem(val code: String, val message: String)

data class Form(val rows: List<SettingRow>, val values: Map<String, String>)

/** The shared engine. Every call can take a while, so none belongs on the main thread. */
interface Engine {
    fun start(context: Context)
    fun versions(): Map<String, String>
    fun form(): Form
    fun set(key: String, value: String): Form
    fun useCookies(picked: File): String?
    fun dropCookies()
    fun findLinks(text: String): Links
    fun fullLink(link: String): String
    fun problem(link: String, folder: String): Problem?
    fun lockedOut(folder: String): Boolean
    fun download(link: String, folder: String, listener: EngineListener)
    fun cancel()
    fun checkUpdate(): Update?
    fun claimStar(): Boolean

    /** A line in the log people share, as an error if something [broke]. */
    fun log(words: String, broke: Boolean = false)
}

/** sunnify_android.py, which speaks JSON. */
class PythonEngine : Engine {
    private lateinit var bridge: PyObject

    override fun start(context: Context) {
        if (!Python.isStarted()) Python.start(AndroidPlatform(context))
        val module = Python.getInstance().getModule("sunnify_android")
        module.callAttr(
            "start",
            context.filesDir.path,
            context.cacheDir.path,
            context.applicationInfo.nativeLibraryDir,
        )
        bridge = module
        log("phone=${Build.MANUFACTURER} ${Build.MODEL} android=${Build.VERSION.RELEASE}")
        // a crash, a full memory and a battery saver all look the same to whoever reports it
        context.getSystemService(ActivityManager::class.java)
            .getHistoricalProcessExitReasons(null, 0, 1)
            .firstOrNull()?.let { log("last time it ended with $it") }
    }

    override fun versions() = JSONObject(text("versions")).strings()

    override fun form() = readForm(text("form"))

    override fun set(key: String, value: String) = readForm(text("set_value", key, value))

    override fun useCookies(picked: File) = bridge.callAttr("use_cookies", picked.path)?.toString()

    override fun dropCookies() {
        bridge.callAttr("drop_cookies")
    }

    override fun findLinks(text: String): Links {
        // half an emoji, left where another app cut the text off, would not make it into python
        val whole = text.encodeToByteArray().decodeToString()
        val found = JSONObject(text("find_links", whole))
        return Links(found.getJSONArray("links").strings(), found.getString("other"))
    }

    override fun fullLink(link: String) = text("full_link", link)

    override fun problem(link: String, folder: String) =
        bridge.callAttr("problem", link, folder)?.let {
            val told = JSONObject(it.toString())
            Problem(told.getString("code"), told.getString("message"))
        }

    override fun lockedOut(folder: String) = bridge.callAttr("locked_out", folder).toBoolean()

    override fun download(link: String, folder: String, listener: EngineListener) {
        bridge.callAttr("download", link, folder, listener)
    }

    override fun cancel() {
        bridge.callAttr("cancel")
    }

    override fun checkUpdate() = bridge.callAttr("check_update")?.let {
        val found = JSONObject(it.toString())
        Update(found.getString("version"), found.getString("url"), found.getString("page"))
    }

    override fun claimStar() = bridge.callAttr("claim_star").toBoolean()

    override fun log(words: String, broke: Boolean) {
        bridge.callAttr("note", words, broke)
    }

    private fun text(name: String, vararg args: Any) = bridge.callAttr(name, *args).toString()

    private fun readForm(json: String): Form {
        val form = JSONObject(json)
        val rows = form.getJSONArray("rows").objects().map { row ->
            SettingRow(
                key = row.getString("key"),
                label = row.getString("label"),
                hint = row.getString("hint"),
                kind = row.getString("kind"),
                choices = row.getJSONArray("choices").let { all ->
                    List(all.length()) { all.getJSONArray(it).run { getString(0) to getString(1) } }
                },
                formats = row.getJSONArray("formats").strings(),
            )
        }
        return Form(rows, form.getJSONObject("values").strings())
    }
}

private fun JSONObject.strings() = keys().asSequence().associateWith { getString(it) }

private fun JSONArray.strings() = List(length()) { getString(it) }

private fun JSONArray.objects() = List(length()) { getJSONObject(it) }
