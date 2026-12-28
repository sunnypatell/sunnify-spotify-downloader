package com.sunnypatel.sunnify

/** What the screens are told and what they may ask for. Nothing else crosses into ui/. */

enum class SongState { Working, Saved, Skipped, Failed }

data class Song(
    val id: String,
    val title: String,
    val artists: String,
    val album: String = "",
    val year: String = "",
    val cover: String = "",
    val state: SongState = SongState.Working,
    val note: String = "", // why it failed, or "closest result"
    val file: String = "",
)

data class Run(
    val link: String,
    val kind: String,
    val name: String = "",
    val done: Int = 0,
    val total: Int = 0,
    val failed: Int = 0,
    val skipped: Int = 0,
    val status: String = "",
    val running: Boolean = true,
    val stopping: Boolean = false,
    val folder: String = "",
    val songs: List<Song> = emptyList(), // newest first
)

/** A newer release: [url] is the APK itself and [page] says what changed. */
data class Update(val version: String, val url: String, val page: String = "")

data class SettingRow(
    val key: String,
    val label: String,
    val hint: String,
    val kind: String,
    val choices: List<Pair<String, String>> = emptyList(),
    val formats: List<String> = emptyList(),
)

data class AppState(
    val ready: Boolean = false,
    val fatal: String = "",
    val run: Run? = null,
    val queued: List<String> = emptyList(),
    val message: String = "",
    val draft: String = "",
    val update: Update? = null,
    val askStar: Boolean = false,
    val needsFolderAccess: Boolean = false,
    val rows: List<SettingRow> = emptyList(),
    val values: Map<String, String> = emptyMap(),
    val versions: Map<String, String> = emptyMap(),
    val shared: Long = 0, // when another app last sent a link, which is worth going home for
)

interface Actions {
    fun submit(text: String)
    fun stop()
    fun openSong(song: Song)
    fun openFolder()
    fun set(key: String, value: String)
    fun chooseFolder()
    fun resetFolder()
    fun chooseCookies()
    fun clearCookies()
    fun allowFolderAccess()
    fun dismissMessage()
    fun dismissUpdate()
    fun dismissStar()
    fun shareLog()
    fun open(url: String)
}
