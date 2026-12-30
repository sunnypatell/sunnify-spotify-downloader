package com.sunnypatel.sunnify

import android.annotation.SuppressLint
import android.content.Context
import android.os.SystemClock
import android.util.Log
import java.io.File
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.CopyOnWriteArraySet
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.asCoroutineDispatcher
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeoutOrNull
import org.json.JSONObject

/**
 * The queue and everything the screens show. It belongs to the process and not to an activity,
 * so rotating, leaving and coming back all look at the same run.
 */
@SuppressLint("StaticFieldLeak") // the application's own context, which lives as long as this does
object Downloads {
    /** A test puts its own here before the first activity starts. */
    var engine: Engine = PythonEngine()

    private val _state = MutableStateFlow(AppState())
    val state = _state.asStateFlow()

    /** True from the first link of a queue to the last word about its last one. */
    private val _busy = MutableStateFlow(false)
    val busy = _busy.asStateFlow()

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    // requests are taken in the order they were made
    private val inOrder = Dispatchers.IO.limitedParallelism(1)

    // python hears of a card being taken out only on the thread that started it, so runs go there
    private val python = Executors.newSingleThreadExecutor().asCoroutineDispatcher()
    private val started = AtomicBoolean()
    private val queue = Any()
    private lateinit var app: Context
    private val prefs by lazy { app.getSharedPreferences("queue", Context.MODE_PRIVATE) }

    // of the queue being worked on: links that ran, words about those that need a look, links to offer again
    private var ran = 0
    private val notes = CopyOnWriteArrayList<String>()
    private val unfinished = CopyOnWriteArraySet<String>()

    private var lookedForUpdate: Long? = null
    @Volatile private var declined = ""

    fun start(context: Context) {
        if (!started.compareAndSet(false, true)) return
        app = context.applicationContext
        val android = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, e ->
            write("the app crashed", e)
            android?.uncaughtException(thread, e)
        }
        scope.launch(inOrder) {
            // what a killed process was working on
            change { copy(draft = prefs.getString(LINKS, "").orEmpty()) }
            try {
                runBlocking(python) { engine.start(app) }
                val form = engine.form()
                change { copy(ready = true, rows = form.rows, values = form.values) }
            } catch (e: Throwable) {
                Log.e(TAG, "the engine did not start", e)
                write("the engine did not start", e)
                change { copy(fatal = plain(e)) }
                return@launch
            }
            checkAccess()
            scope.launch {
                runCatching {
                    val versions = engine.versions()
                    change { copy(versions = versions) }
                }.onFailure { log("no versions", it) }
            }
        }
    }

    fun submit(text: String) = ask {
        val found = engine.findLinks(text)
        synchronized(queue) {
            val now = state.value
            when {
                found.links.isEmpty() ->
                    say(
                        if (found.other.isEmpty()) "Please enter a Spotify link"
                        else "Not a Spotify playlist, album or track link: ${found.other}",
                    )
                now.run?.stopping == true && busy.value ->
                    change {
                        copy(
                            draft = found.links.joinToString("\n"),
                            message = "Stopping. Add links again once it finishes.",
                        )
                    }
                busy.value -> {
                    val new = found.links - now.queued.toSet() - setOfNotNull(now.run?.link)
                    change { copy(queued = queued + new) }
                    say(
                        if (new.isEmpty()) "That link is already downloading or queued"
                        else "Queued ${count(new.size, "link")}, ${state.value.queued.size} waiting",
                    )
                    remember()
                }
                else -> begin(found.links)
            }
        }
    }

    private fun begin(links: List<String>) {
        ran = 0
        notes.clear()
        unfinished.clear()
        change { copy(queued = links, message = "", draft = "") }
        _busy.value = true
        remember()
        try {
            DownloadService.start(app)
        } catch (e: IllegalStateException) {
            // the app was left before the link was read; android starts no download from there
            log("android refused to start the download", e)
            _busy.value = false
            change {
                copy(
                    queued = emptyList(),
                    draft = links.joinToString("\n"),
                    message = "Android only starts a download while Sunnify is open. Press Download to begin.",
                )
            }
            return
        }
        scope.launch(python) {
            while (true) work(next() ?: break)
        }
    }

    private fun next(): String? = synchronized(queue) {
        val link = state.value.queued.firstOrNull()
        if (link != null) {
            ran++
            change { copy(queued = queued.drop(1), run = Run(link, kindOf(link))) }
            remember()
        } else {
            val words = "Done, but check ${notes.size} of $ran links:\n${notes.joinToString("\n")}"
            change {
                copy(
                    message = if (ran > 1 && notes.isNotEmpty()) words else message,
                    draft = unfinished.joinToString("\n").ifEmpty { draft },
                )
            }
            keep(unfinished)
            _busy.value = false
        }
        link
    }

    private fun work(asked: String) {
        val folder = folder()
        try {
            val link = engine.fullLink(asked)
            if (link != asked) {
                edit { copy(link = link, kind = kindOf(link)) }
                remember()
            }
            // android may allow the folder itself and then refuse the files in it
            val refused = Storage.needsAccess(File(folder))
            val problem = if (refused) Problem(NO_FOLDER, "") else engine.problem(link, folder)
            if (state.value.run?.stopping == true) {
                edit { copy(status = "Download cancelled") }
            } else if (problem == null) {
                checkAccess()
                run(link, folder)
            } else {
                log("not started: ${problem.code} $folder")
                if (problem.code == NO_FOLDER) cannotWrite(folder) else say(problem.message)
                giveUp()
            }
        } catch (e: Throwable) {
            log("the run broke", e)
            edit { copy(status = plain(e)) }
            note(plain(e))
            state.value.run?.let { unfinished += it.link }
        }
        edit {
            copy(
                running = false,
                stopping = false,
                songs = songs.map {
                    if (it.state == SongState.Working) it.copy(state = SongState.Failed) else it
                },
            )
        }
    }

    /** Runs a link, and once more for the songs it lost whenever the network was gone meanwhile. */
    private fun run(link: String, folder: String) = Connection(app).use { connection ->
        val before = notes.size
        log("downloading over ${connection.via}")
        engine.download(link, folder, ::hear)
        while (connection.dropped && lostAny(link) && isBack(connection)) {
            synchronized(queue) {
                unfinished -= link
                while (notes.size > before) notes.removeAt(before)
            }
            engine.download(link, folder, ::hear)
        }
    }

    private fun lostAny(link: String) =
        state.value.run?.let { !it.stopping && (it.failed > 0 || link in unfinished) } == true

    /** Waits for the network, but not for good: the phone stays awake for it. */
    private fun isBack(connection: Connection): Boolean {
        connection.dropped = false
        val outcome = state.value.run?.status ?: return false
        edit { copy(status = OFFLINE) }
        log("the network went away, waiting for it")
        val over = combine(connection.online, state) { online, now -> online || now.run?.stopping == true }
        runBlocking { withTimeoutOrNull(PATIENCE) { over.first { it } } }
        var back = false
        edit {
            back = connection.online.value && !stopping
            if (back) Run(link, kind, name) else copy(status = outcome)
        }
        log(if (back) "back online over ${connection.via}" else "went on without the network")
        return back
    }

    /** Nothing can run until the user has done something, so every link goes back in the field. */
    private fun giveUp() = synchronized(queue) {
        unfinished += listOfNotNull(state.value.run?.link) + state.value.queued
        change { copy(queued = emptyList(), run = null) }
    }

    private fun hear(name: String, json: String) {
        val told = JSONObject(json)
        when (name) {
            "run_started" -> {
                edit { copy(folder = told.getString("folder")) }
                // a stop pressed before there was anything to stop
                if (state.value.run?.stopping == true) engine.cancel()
            }
            "collection" -> edit { copy(name = told.getString("name")) }
            "track_started" -> edit {
                val song = Song(
                    id = songs.size.toString(),
                    title = told.getString("title"),
                    artists = told.getString("artists"),
                    album = told.getString("album"),
                    year = told.getString("release_date").take(4),
                    cover = told.getString("cover"),
                    file = told.getString("file"),
                )
                copy(songs = listOf(song) + songs)
            }
            "track_done", "track_skipped" -> {
                val file = told.getString("file")
                val state = if (name == "track_done") SongState.Saved else SongState.Skipped
                val note = if (told.getBoolean("closest")) CLOSEST else ""
                settle({ it.file == file }) { copy(state = state, note = note) }
                Storage.scan(app, file)
                if (name == "track_done") maybeAskForStar() else edit { copy(skipped = skipped + 1) }
            }
            "track_failed" -> {
                val title = told.getString("title")
                val artists = told.getString("artists")
                val lost = Song("", title, artists, state = SongState.Failed, note = told.getString("reason"))
                settle({ it.title == title && it.artists == artists }, orAdd = lost) {
                    copy(state = lost.state, note = lost.note)
                }
            }
            "counted" -> edit {
                copy(
                    done = told.getInt("done"),
                    total = told.getInt("total"),
                    failed = told.getInt("failed"),
                )
            }
            "progress", "warning" -> edit { copy(status = told.getString("message")) }
            "finished" -> {
                edit { copy(status = told.getString("message")) }
                note(told.getString("message"))
            }
            "error" -> {
                edit { copy(status = told.getString("message")) }
                note(told.getString("message"))
                state.value.run?.let { unfinished += it.link }
            }
            "run_summary" -> {
                edit { copy(skipped = told.getInt("skipped"), failed = told.getInt("failed")) }
                scanAgain()
            }
        }
    }

    /**
     * A song saved right before its run was killed is skipped from then on, and no player has it yet.
     * And android writes no file where it still remembers a deleted one, until it has looked again.
     */
    private fun scanAgain() {
        val run = state.value.run ?: return
        val song = run.songs.firstOrNull { it.file.isNotEmpty() }?.file?.let(::File)
        val where = if (run.kind == "track") song else song?.parentFile ?: File(run.folder)
        where?.let { Storage.scan(app, it.path) }
    }

    /** Keeps what a run left undone for the end of the queue: the next link takes the screen. */
    private fun note(words: String) {
        val run = state.value.run ?: return
        if (run.stopping || words in ALL_WELL) return
        val name = if (run.kind == "track") run.songs.firstOrNull()?.title.orEmpty() else run.name
        val short = words.removePrefix("Done! ").removePrefix("Download Complete! ")
        notes += "\u2022 ${name.ifEmpty { run.link }}: $short"
    }

    fun stop() {
        synchronized(queue) {
            if (!busy.value || state.value.run?.stopping == true) return
            notes.clear()
            change { copy(queued = emptyList()) }
            // between two runs the last one is still on the screen, and it is over
            edit { if (running) copy(stopping = true, status = "Stopping. Songs in progress finish first.") else this }
            keep(emptyList())
        }
        scope.launch { engine.cancel() }
    }

    /** Android ends a background download after six hours, and gives a few seconds to obey. */
    fun outOfTime() {
        synchronized(queue) {
            unfinished += listOfNotNull(state.value.run?.link) + state.value.queued
            stop()
            keep(unfinished)
        }
        say(OUT_OF_TIME)
        scope.launch { log("android ended the download after six hours in the background") }
    }

    fun set(key: String, value: String) = ask { show(engine.set(key, value)) }

    fun useFolder(folder: File?) = ask {
        show(engine.set("download_path", folder?.path.orEmpty()))
        dismissMessage()
        checkAccess()
    }

    /** A permission may have changed since, and as a process can live for days, a release come out. */
    fun cameToFront() = ask {
        checkAccess()
        val now = SystemClock.elapsedRealtime()
        if (now - (lookedForUpdate ?: -UPDATE_EVERY) >= UPDATE_EVERY) {
            lookedForUpdate = now
            scope.launch { lookForUpdate() }
        }
    }

    private fun lookForUpdate() {
        val found = runCatching { engine.checkUpdate() }.onFailure { log("no update check", it) }
        found.getOrNull()?.takeIf { it.version != declined }?.let { change { copy(update = it) } }
    }

    fun useCookies(picked: File) = ask {
        val problem = engine.useCookies(picked)
        say(problem.orEmpty())
        show(engine.form())
    }

    fun clearCookies() = ask {
        engine.dropCookies()
        show(engine.form())
    }

    fun shared() = change { copy(shared = System.currentTimeMillis()) }

    fun say(message: String) = change { copy(message = message) }

    fun dismissMessage() = change { copy(message = "") }

    /** Until the next start, unless something newer still comes out. */
    fun dismissUpdate() {
        declined = state.value.update?.version.orEmpty()
        change { copy(update = null) }
    }

    fun dismissStar() = change { copy(askStar = false) }

    /** Where songs go: the folder the user chose, or Download/Sunnify, which needs no permission. */
    fun folder() = state.value.values["download_path"].orEmpty().ifEmpty { Storage.default.path }

    /** Another folder, or songs of an earlier install, are Android's to open and not the app's. */
    private fun checkAccess() {
        val blocked = !Storage.hasAccess() &&
            (Storage.needsAccess(File(folder())) || engine.lockedOut(folder()))
        if (blocked && !state.value.needsFolderAccess) log("no access to ${folder()}")
        change {
            // what was said about it is over once access is given
            copy(needsFolderAccess = blocked, message = if (needsFolderAccess && !blocked) "" else message)
        }
    }

    private fun cannotWrite(folder: String) {
        checkAccess()
        val shown = Storage.shown(app, folder)
        say(
            if (Storage.needsAccess(File(folder))) "Sunnify is not allowed to save in $shown yet"
            else "Sunnify cannot save in $shown. Is the SD card in? You can choose another folder in Settings.",
        )
    }

    private fun maybeAskForStar() {
        val run = state.value.run ?: return
        if (!run.stopping && run.failed == 0 && engine.claimStar()) change { copy(askStar = true) }
    }

    private fun show(form: Form) = change { copy(rows = form.rows, values = form.values) }

    /** Runs what needs the engine off the main thread, one request after the other. */
    private fun ask(request: () -> Unit) {
        scope.launch(inOrder) {
            if (!state.value.ready) return@launch
            try {
                request()
            } catch (e: Exception) {
                log("a request failed", e)
                say(plain(e))
            }
        }
    }

    /** Into the log people share too, which never has what goes to android's own. */
    private fun log(words: String, e: Throwable? = null) {
        Log.i(TAG, words, e)
        runCatching {
            if (e == null) engine.log(words) else engine.log("$words: ${e.stackTraceToString()}", broke = true)
        }
    }

    /** The same without the engine, for when that is what broke. */
    private fun write(words: String, e: Throwable) {
        val now = DateTimeFormatter.ofPattern("uuuu-MM-dd HH:mm:ss").format(LocalDateTime.now())
        runCatching {
            Storage.log(app).apply { parentFile?.mkdirs() }
                .appendText("$now CRITICAL $words: ${e.stackTraceToString()}\n")
        }.onFailure { Log.w(TAG, "nor could that be logged", it) }
    }

    private fun remember() {
        val now = state.value
        keep(listOfNotNull(now.run?.link.takeIf { now.run?.running == true }) + now.queued)
    }

    /** What the next start puts in the field, should this process not live to finish it. */
    private fun keep(links: Collection<String>) =
        prefs.edit().putString(LINKS, links.joinToString("\n")).apply()

    private fun change(edit: AppState.() -> AppState) = _state.update(edit)

    private fun edit(edit: Run.() -> Run) = change { copy(run = run?.edit()) }

    /** Changes the newest song in progress that fits, or puts [orAdd] on top when none does. */
    private fun settle(fits: (Song) -> Boolean, orAdd: Song? = null, edit: Song.() -> Song) = edit {
        val at = songs.indexOfFirst { it.state == SongState.Working && fits(it) }
        when {
            at >= 0 -> copy(songs = songs.toMutableList().also { it[at] = it[at].edit() })
            orAdd != null -> copy(songs = listOf(orAdd.copy(id = songs.size.toString())) + songs)
            else -> this
        }
    }

    /** Empty for a short link, as only Spotify knows what it stands for. */
    private fun kindOf(link: String) = if ("open.spotify.com/" in link) link.split("/")[3] else ""

    private fun count(n: Int, what: String) = if (n == 1) "1 $what" else "$n ${what}s"

    /** Python's own words without the name of the exception in front. */
    private fun plain(e: Throwable): String {
        val words = e.message.orEmpty()
        if ("Errno 28" in words || "ENOSPC" in words) return FULL
        return words.replace(Regex("^\\w+(Error|Exception): "), "").ifEmpty { e.toString() }
    }

    const val OUT_OF_TIME = "Android stopped the download: it allows six hours in the background. " +
        "Press Download to go on, songs already saved are skipped."
    private const val UPDATE_EVERY = 6 * 60 * 60 * 1000L
    private const val PATIENCE = 10 * 60 * 1000L
    private const val OFFLINE = "No network. The missing songs follow once it is back."
    private const val FULL = "This phone has no space left. Free some, then open Sunnify again."
    private const val NO_FOLDER = "out_dir_unusable"
    private const val CLOSEST = "closest result"
    private const val TAG = "Sunnify"
    private const val LINKS = "links"
    private val ALL_WELL = setOf("Download Complete!", "Track already exists!")
}
