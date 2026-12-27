package com.sunnypatel.sunnify.ui

import android.content.Context
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.sunnypatel.sunnify.Actions
import com.sunnypatel.sunnify.R
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** One component of the app, as licences.txt lists it. */
internal data class Component(
    val name: String,
    val use: String,
    val licence: String,
    val project: String,
    val source: String,
    /** the file of the repo that names the exact version. */
    val pinned: String,
    val note: String,
    val text: List<String>,
)

/** Every component with its licence, and nothing else on the screen. */
@Composable
internal fun Licences(back: () -> Unit, open: (Int) -> Unit) {
    val components by rememberComponents()
    Page(stringResource(R.string.licences), back) {
        item {
            Text(
                stringResource(R.string.licences_hint),
                Modifier.widthIn(max = 640.dp).fillMaxWidth().padding(horizontal = Margin).padding(bottom = 8.dp),
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                style = Type.body,
            )
        }
        itemsIndexed(components) { index, part -> Link(part.name, "${part.use}\n${part.licence}") { open(index) } }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun LicenceText(index: Int, version: String, actions: Actions, back: () -> Unit) {
    val components by rememberComponents()
    val part = components.getOrNull(index)
    Page(part?.name.orEmpty(), back) {
        if (part == null) return@Page
        val column = Modifier.widthIn(max = 640.dp).fillMaxWidth().padding(horizontal = Margin)
        item {
            Text(part.licence, column, style = Type.strong)
        }
        if (part.note.isNotEmpty()) item { Text(part.note, column.padding(top = 6.dp), style = Type.small) }
        item {
            FlowRow(
                column.padding(top = 14.dp, bottom = 18.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                val colors = MaterialTheme.colorScheme
                ActionButton(
                    stringResource(R.string.project_page), { actions.open(part.project) }, fill = colors.surfaceVariant, ink = colors.primary,
                )
                ActionButton(
                    stringResource(R.string.source_code), { actions.open(part.source) }, fill = colors.surfaceVariant, ink = colors.primary,
                )
                val tag = if (version.isEmpty()) "main" else "v$version"
                ActionButton(
                    stringResource(R.string.exact_version),
                    { actions.open("$GITHUB/blob/$tag/${part.pinned}") },
                    fill = colors.surfaceVariant,
                    ink = colors.primary,
                )
            }
        }
        itemsIndexed(part.text) { _, paragraph ->
            Text(
                paragraph,
                column.padding(bottom = 12.dp),
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                style = Type.small,
            )
        }
    }
}

@Composable
private fun rememberComponents() = LocalContext.current.applicationContext.let { context ->
    produceState(emptyList<Component>()) { value = withContext(Dispatchers.IO) { readComponents(context) } }
}

/** licences.txt: a block of "Key: value" lines per component, then the texts they name, each under "=== name". */
private fun readComponents(context: Context): List<Component> {
    val file = context.resources.openRawResource(R.raw.licences).bufferedReader().use { it.readText() }
    val parts = file.split(Regex("(?m)^=== "))
    val texts = parts.drop(1).associate { it.substringBefore('\n').trim() to it.substringAfter('\n').trim() }
    return parts.first().trim().split("\n\n").map { block ->
        val fields = block.lines().associate { it.substringBefore(": ") to it.substringAfter(": ") }
        fun field(name: String) = fields[name].orEmpty()
        Component(
            field("Name"), field("Use"), field("Licence"), field("Project"), field("Source"), field("Pinned"), field("Note"),
            field("Text").split(", ").mapNotNull(texts::get).flatMap { it.split(Regex("\n\\s*\n")) },
        )
    }
}
