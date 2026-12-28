package com.sunnypatel.sunnify.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.sunnypatel.sunnify.R
import com.sunnypatel.sunnify.Run
import com.sunnypatel.sunnify.Song
import com.sunnypatel.sunnify.SongState

/** The songs of a run: newest first while it runs, sorted by what needs doing once it is over. */
internal fun LazyListScope.songs(
    run: Run,
    keys: List<String>,
    named: Boolean,
    closestLabel: String,
    openClosest: () -> Unit,
    play: (Song) -> Unit,
) {
    if (run.single || run.songs.isEmpty()) return
    val listed = run.songs.zip(keys)
    if (run.running) {
        section("this-run") { SectionTitle(if (named) stringResource(R.string.this_run) else run.title.ifBlank { stringResource(R.string.this_run) }) }
        rows(listed, play)
        return
    }
    val failed = listed.filter { it.first.state == SongState.Failed }
    val check = listed.filter { it.first.toCheck }
    val rest = listed.filter { it.first.state != SongState.Failed && it.first.state != SongState.Working && !it.first.toCheck }
    if (failed.isNotEmpty()) {
        section("not-saved") {
            SectionTitle(
                pluralStringResource(R.plurals.not_saved, failed.size, failed.size),
                stringResource(if (run.unfinished) R.string.stopped_hint else R.string.not_saved_hint),
            )
            if (closestLabel.isNotEmpty() && failed.any { it.first.notFound }) {
                ClosestHint(stringResource(R.string.not_saved_closest, closestLabel), openClosest)
            }
        }
        rows(failed, play)
    }
    if (check.isNotEmpty()) {
        section("to-check") {
            SectionTitle(
                pluralStringResource(R.plurals.to_check, check.size, check.size),
                stringResource(R.string.to_check_hint),
            )
        }
        rows(check, play)
    }
    if (rest.isNotEmpty()) {
        section("saved") { SectionTitle(stringResource(R.string.saved_songs)) }
        rows(rest, play)
    }
}

/** The engine's two ways of saying that no upload passed its checks. */
private val Song.notFound get() = "not found on YouTube" in note || "no confident match" in note

private fun LazyListScope.section(key: String, content: @Composable () -> Unit) {
    item(key = key, contentType = "section") { Column { content() } }
}

private fun LazyListScope.rows(songs: List<Pair<Song, String>>, play: (Song) -> Unit) {
    itemsIndexed(songs, key = { _, it -> it.second }, contentType = { _, _ -> "song" }) { _, it ->
        SongRow(it.first, play, Modifier.animateItem())
    }
}

@Composable
private fun SectionTitle(title: String, hint: String = "") {
    Column(
        Modifier.fillMaxWidth().padding(horizontal = Margin).padding(top = 28.dp, bottom = 8.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Text(title, Modifier.semantics { heading() }, style = Type.section)
        if (hint.isNotEmpty()) Text(hint, color = SoftWhite, style = Type.small)
    }
}

/** The way out for songs that no second try will find. */
@Composable
private fun ClosestHint(text: String, open: () -> Unit) {
    Column(Modifier.padding(horizontal = Margin).padding(bottom = 10.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text(text, color = SoftWhite, style = Type.small)
        ActionButton(stringResource(R.string.settings), open)
    }
}

@Composable
private fun SongRow(song: Song, play: (Song) -> Unit, modifier: Modifier = Modifier) {
    val said = stringResource(
        when {
            song.toCheck -> R.string.song_check
            song.state == SongState.Working -> R.string.song_working
            song.state == SongState.Saved -> R.string.song_saved
            song.state == SongState.Skipped -> R.string.song_skipped
            else -> R.string.song_failed
        },
    )
    Row(
        modifier
            .fillMaxWidth()
            .then(
                if (song.playable) {
                    Modifier.clickable(onClickLabel = stringResource(R.string.play)) { play(song) }
                } else {
                    Modifier
                },
            )
            .semantics(mergeDescendants = true) { stateDescription = said }
            .heightIn(min = 64.dp)
            .padding(horizontal = Margin, vertical = 8.dp),
        horizontalArrangement = Arrangement.spacedBy(14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Thumbnail(song.cover, 48.dp)
        Column(Modifier.weight(1f)) {
            Text(song.title, style = Type.strong, maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (song.artists.isNotEmpty()) {
                Text(song.artists, color = SoftWhite, style = Type.small, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            if (song.state == SongState.Failed && song.note.isNotEmpty()) {
                Text(song.reason, Modifier.padding(top = 2.dp), color = Yellow, style = Type.small)
            }
        }
        StateIcon(song)
    }
}

@Composable
private fun StateIcon(song: Song) {
    val (icon, ink) = when {
        song.toCheck -> R.drawable.ic_play to Yellow
        song.state == SongState.Working -> R.drawable.ic_download to SoftWhite
        song.state == SongState.Saved -> R.drawable.ic_check to Green
        song.state == SongState.Skipped -> R.drawable.ic_check to SoftWhite
        else -> R.drawable.ic_alert to Yellow
    }
    Icon(painterResource(icon), null, Modifier.size(24.dp), ink)
}
