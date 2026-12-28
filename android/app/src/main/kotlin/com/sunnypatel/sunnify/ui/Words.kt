package com.sunnypatel.sunnify.ui

import androidx.compose.runtime.Composable
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import com.sunnypatel.sunnify.R
import com.sunnypatel.sunnify.Run
import com.sunnypatel.sunnify.Song
import com.sunnypatel.sunnify.SongState

internal val Run.single get() = kind == "track"

/** The song the big card shows: the one that started last, like the desktop's preview. */
internal val Run.current get() = songs.firstOrNull()

internal val Run.savedAny get() = skipped > 0 || songs.any { it.state == SongState.Saved || it.state == SongState.Skipped }

/** Tried less than everything: stopped, or cut short. */
internal val Run.unfinished get() = !running && done < total

/** Saved from a closest result, so somebody has to listen to it. */
internal val Song.toCheck get() = state == SongState.Saved && note.isNotBlank()

internal val Song.playable get() = file.isNotBlank() && (state == SongState.Saved || state == SongState.Skipped)

private val Reason = Regex("(?s)'.*' (?:is )?(not found on YouTube|on YouTube but not saved: .*)|(YouTube .*?) - '.*' skipped")

/** Why a song was not saved, without its title, which is right above. */
internal val Song.reason: String
    get() = (Reason.matchEntire(note)?.run { groupValues[1] + groupValues[2] } ?: note).replaceFirstChar(Char::uppercase)

/** "Album - Artist" as a title, which never starts a line with the hyphen. */
internal val Run.title get() = name.replace(" - ", "\u00A0- ")

/** How far a run is, or null while there is nothing to count. */
internal fun Run.progress(): Float? = when {
    total > 0 && (done > 0 || !running) -> done.toFloat() / total
    running -> null
    savedAny || failed > 0 -> 1f
    else -> 0f
}

/** The part of a run that failed, drawn in its own colour on the line. */
internal fun Run.failedShare() = if (total > 0) failed.toFloat() / total else if (single && failed > 0) 1f else 0f

/** The desktop's counter: a failure ticks it too, so it is taken off what was saved. */
@Composable
internal fun Run.counter(): String {
    val saved = maxOf(0, done - failed)
    return when {
        single -> ""
        total == 0 && done == 0 && skipped > 0 -> pluralStringResource(R.plurals.already_saved, skipped, skipped)
        total == 0 && done == 0 -> ""
        failed > 0 -> stringResource(R.string.counter_failed, saved, total, failed)
        total > 0 -> stringResource(R.string.counter_of, saved, total)
        else -> stringResource(R.string.counter, saved)
    }
}

/** Keys that stay with their song and never repeat, even when a playlist lists a song twice. */
internal fun songKeys(songs: List<Song>): List<String> {
    val seen = HashMap<String, Int>()
    val keys = arrayOfNulls<String>(songs.size)
    // counted from the oldest, so a new song on top never renames the ones below it
    for (index in songs.indices.reversed()) {
        val id = songs[index].id
        val copy = seen.merge(id, 1, Int::plus)!!
        keys[index] = "$id#$copy"
    }
    return keys.map { it!! }
}
