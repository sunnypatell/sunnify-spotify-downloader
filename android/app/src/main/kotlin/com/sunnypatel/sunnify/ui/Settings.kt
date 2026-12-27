package com.sunnypatel.sunnify.ui

import android.os.storage.StorageManager
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.calculateEndPadding
import androidx.compose.foundation.layout.calculateStartPadding
import androidx.compose.foundation.layout.displayCutout
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBars
import androidx.compose.foundation.layout.tappableElement
import androidx.compose.foundation.layout.union
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.layout.wrapContentWidth
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.draw.drawWithCache
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.zIndex
import com.sunnypatel.sunnify.Actions
import com.sunnypatel.sunnify.AppState
import com.sunnypatel.sunnify.R
import com.sunnypatel.sunnify.SettingRow
import java.io.File

private const val LINKEDIN = "https://www.linkedin.com/in/sunny-patel-30b460204/"
private const val FOLDER = "download_path"
internal const val COOKIES = "cookies_file"

@Composable
internal fun Settings(state: AppState, actions: Actions, wanted: String, back: () -> Unit, openLicences: () -> Unit) {
    // a card that names a setting opens the page at it
    val start = state.rows.indexOfFirst { it.key == wanted }
    val format = state.values["format"].orEmpty()
    Page(stringResource(R.string.settings), back, maxOf(0, start)) {
        items(state.rows, key = { it.key }) { row ->
            val value = state.values[row.key].orEmpty()
            when {
                row.key == FOLDER -> FolderRow(row.label, row.hint, value, actions)
                row.key == COOKIES -> CookiesRow(row.label, row.hint, value, actions)
                else -> Setting(row, value, enabled = row.formats.isEmpty() || format in row.formats) {
                    actions.set(row.key, it)
                }
            }
            if (row.namesFiles) FilenamePreview(state)
        }
        item("about") { About(state.versions, actions, openLicences) }
    }
}

/** A page of its own: a title, a way back, and one readable column. */
@Composable
internal fun Page(title: String, back: () -> Unit, start: Int = 0, content: LazyListScope.() -> Unit) {
    val dark = isSystemInDarkTheme()
    SystemBarIcons(darkStatus = !dark, darkNavigation = !dark)
    val insets = WindowInsets.systemBars.union(WindowInsets.displayCutout)
    val direction = LocalLayoutDirection.current
    val edges = insets.asPaddingValues()
    val list = rememberLazyListState(start)
    val buttons = WindowInsets.tappableElement.getBottom(LocalDensity.current).toFloat()
    val scrolled by remember { derivedStateOf { list.canScrollBackward } }
    val colors = MaterialTheme.colorScheme
    Column(Modifier.fillMaxSize().background(colors.background)) {
        Row(
            Modifier
                // rows reach a little past their list for touch, and would hide part of the back button from TalkBack
                .zIndex(1f)
                .drawBehind { if (scrolled) drawRect(colors.outline.copy(alpha = 0.35f), Offset(0f, size.height), Size(size.width, 1.dp.toPx())) }
                .windowInsetsPadding(insets.only(WindowInsetsSides.Top + WindowInsetsSides.Horizontal))
                .fillMaxWidth()
                .wrapContentWidth()
                .column()
                .heightIn(min = 64.dp)
                .padding(start = 12.dp, end = Margin, top = 8.dp, bottom = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            IconButton(R.drawable.ic_back, stringResource(R.string.back), back)
            Text(title, Modifier.semantics { heading() }, style = Type.brand)
        }
        LazyColumn(
            Modifier.fillMaxSize().drawWithContent {
                drawContent()
                // behind three buttons, which text would run into; a gesture bar needs none
                drawRect(colors.background, Offset(0f, size.height - buttons), Size(size.width, buttons))
            },
            list,
            contentPadding = PaddingValues(
                start = edges.calculateStartPadding(direction),
                end = edges.calculateEndPadding(direction),
                bottom = WindowInsets.navigationBars.asPaddingValues().calculateBottomPadding() + 24.dp,
            ),
            horizontalAlignment = Alignment.CenterHorizontally,
            content = content,
        )
    }
}

/** One setting: its name, what it does, and its control. */
@Composable
private fun Block(label: String, hint: String, enabled: Boolean = true, control: @Composable () -> Unit) {
    Column(Modifier.column().padding(horizontal = Margin, vertical = 14.dp)) {
        Text(label, Modifier.semantics { heading() }.dimmed(!enabled), style = Type.strong)
        if (hint.isNotEmpty()) Hint(hint)
        Box(Modifier.padding(top = 10.dp)) { control() }
    }
}

@Composable
private fun Hint(text: String) {
    // the desktop sets sentences apart with wide gaps, which a narrow column would break anywhere
    Text(text.replace(Regex(" {2,}"), "\n"), Modifier.padding(top = 3.dp), color = MaterialTheme.colorScheme.onSurfaceVariant, style = Type.small)
}

/** Lines stay short enough to read on a tablet. */
internal fun Modifier.column() = widthIn(max = 640.dp).fillMaxWidth()

@Composable
private fun Setting(row: SettingRow, value: String, enabled: Boolean, set: (String) -> Unit) {
    when (row.kind) {
        "bool" -> Toggle(row, value == "true", enabled) { set(it.toString()) }
        "choice" -> Block(row.label, row.hint, enabled) { Choices(row.choices, value, enabled, set) }
    }
}

@Composable
private fun Toggle(row: SettingRow, on: Boolean, enabled: Boolean, set: (Boolean) -> Unit) {
    Row(
        Modifier
            .column()
            .toggleable(on, enabled = enabled, role = Role.Switch, onValueChange = set)
            .padding(horizontal = Margin, vertical = 14.dp),
        horizontalArrangement = Arrangement.spacedBy(16.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text(row.label, Modifier.dimmed(!enabled), style = Type.strong)
            if (row.hint.isNotEmpty()) Hint(row.hint)
        }
        Switch(
            on, null, enabled = enabled,
            colors = SwitchDefaults.colors(
                uncheckedTrackColor = Color.Transparent,
                uncheckedThumbColor = MaterialTheme.colorScheme.outline,
                disabledUncheckedTrackColor = Color.Transparent,
            ),
        )
    }
}

/** Every choice in view, one tap each. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Choices(choices: List<Pair<String, String>>, value: String, enabled: Boolean, set: (String) -> Unit) {
    val colors = MaterialTheme.colorScheme
    FlowRow(
        Modifier.selectableGroup().dimmed(!enabled),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        for ((key, label) in choices) {
            val chosen = key == value
            Box(
                Modifier
                    .clip(ButtonShape)
                    .background(if (chosen) colors.primary else Color.Transparent)
                    .border(1.dp, if (chosen) colors.primary else colors.outline, ButtonShape)
                    .selectable(chosen, enabled = enabled, role = Role.RadioButton) { set(key) }
                    .heightIn(min = 48.dp)
                    .widthIn(min = 56.dp)
                    .padding(horizontal = 13.dp, vertical = 8.dp),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    label,
                    color = if (chosen) colors.onPrimary else colors.onSurface,
                    style = Type.small,
                    fontWeight = if (chosen) FontWeight.SemiBold else FontWeight.Normal,
                )
            }
        }
    }
}

/** The row whose choices are written as filenames, "Song - Artist". */
private val SettingRow.namesFiles get() = kind == "choice" && choices.any { " - " in it.second }

/** The name a song would get, from the same rows the desktop's dialog builds it from. */
@Composable
private fun FilenamePreview(state: AppState) {
    val style = state.rows.firstOrNull { it.namesFiles }
        ?.run { choices.firstOrNull { it.first == state.values[key] } }?.second.orEmpty()
    val stem = if (" - " in style) style else "Song"
    val number = if (state.values["include_track_number"] == "true") "01. " else ""
    Column(
        Modifier
            .column()
            .padding(horizontal = Margin)
            .padding(bottom = 14.dp)
            .clip(ButtonShape)
            .background(MaterialTheme.colorScheme.surfaceVariant)
            .padding(horizontal = 16.dp, vertical = 12.dp)
            .semantics(mergeDescendants = true) { liveRegion = LiveRegionMode.Polite },
    ) {
        Text(stringResource(R.string.filename_preview), color = MaterialTheme.colorScheme.onSurfaceVariant, style = Type.small)
        Text("$number$stem.${state.values["format"].orEmpty()}", style = Type.strong)
    }
}

@Composable
private fun FolderRow(label: String, hint: String, path: String, actions: Actions) {
    Block(label, hint) {
        PathValue(folderName(path)) {
            Tonal(stringResource(R.string.choose_folder), actions::chooseFolder)
            if (!isDefaultFolder(path)) Tonal(stringResource(R.string.reset_folder), actions::resetFolder, quiet = true)
        }
    }
}

@Composable
private fun CookiesRow(label: String, hint: String, path: String, actions: Actions) {
    Block(label, hint) {
        PathValue(path.substringAfterLast('/').ifEmpty { stringResource(R.string.cookies_none) }) {
            Tonal(stringResource(R.string.choose_file), actions::chooseCookies)
            if (path.isNotEmpty()) Tonal(stringResource(R.string.clear), actions::clearCookies, quiet = true)
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun PathValue(value: String, buttons: @Composable () -> Unit) {
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text(value, style = Type.body)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) { buttons() }
    }
}

@Composable
private fun Tonal(text: String, onClick: () -> Unit, quiet: Boolean = false) {
    val colors = MaterialTheme.colorScheme
    ActionButton(text, onClick, fill = if (quiet) Color.Transparent else colors.surfaceVariant, ink = colors.primary)
}

@Composable
private fun About(versions: Map<String, String>, actions: Actions, openLicences: () -> Unit) {
    Column(Modifier.column().padding(top = 20.dp)) {
        Row(
            Modifier
                .padding(horizontal = Margin)
                .fillMaxWidth()
                .clip(RoundedCornerShape(18.dp))
                .drawWithCache {
                    val brush = sunnifyGradient(size.width * 0.35f, size.width * 0.75f, size.height * 1.1f)
                    onDrawBehind { drawRect(brush) }
                }
                .padding(20.dp),
            horizontalArrangement = Arrangement.spacedBy(16.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(painterResource(R.drawable.ic_notification), null, Modifier.size(48.dp), Color.White)
            Column {
                val app = versions[APP].orEmpty()
                Text("${stringResource(R.string.app_name)} $app".trim(), color = Color.White, style = Type.section)
                Text(stringResource(R.string.created_by), color = Color.White, style = Type.small)
            }
        }
        Column(Modifier.padding(top = 10.dp)) {
            Link(stringResource(R.string.github)) { actions.open(GITHUB) }
            Link(stringResource(R.string.linkedin)) { actions.open(LINKEDIN) }
            Link(stringResource(R.string.report_problem)) { actions.open(NEW_ISSUE) }
            Link(stringResource(R.string.share_log), stringResource(R.string.share_log_hint)) { actions.shareLog() }
            Link(stringResource(R.string.licences), onClick = openLicences)
        }
        Text(
            versions.filterKeys { it != APP }.entries.joinToString("\n") { (name, version) -> "$name $version" },
            Modifier.padding(horizontal = Margin, vertical = 12.dp),
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            style = Type.small,
        )
    }
}

private const val APP = "Sunnify"

@Composable
internal fun Link(text: String, hint: String = "", ink: Color = MaterialTheme.colorScheme.primary, onClick: () -> Unit) {
    Column(
        Modifier
            .column()
            .clickable(onClick = onClick)
            .heightIn(min = 52.dp)
            .padding(horizontal = Margin, vertical = 12.dp),
        verticalArrangement = Arrangement.Center,
    ) {
        Text(text, color = ink, style = Type.strong)
        if (hint.isNotEmpty()) Hint(hint)
    }
}

/** A path the way somebody knows it: "Download/Sunnify", "SD card/Music". */
@Composable
internal fun folderName(path: String): String {
    if (isDefaultFolder(path)) return stringResource(R.string.folder_default)
    val context = LocalContext.current
    return remember(path) {
        val drives = context.getSystemService(StorageManager::class.java).storageVolumes
        val drive = drives.firstOrNull { it.directory != null && File(path).startsWith(it.directory!!) }
        val inside = drive?.let { File(path).relativeTo(it.directory!!).path }
        when {
            inside == null -> path
            drive.isPrimary -> inside
            else -> "${drive.getDescription(context)}/$inside"
        }
    }
}

internal fun isDefaultFolder(path: String) = path.isBlank() || path.trimEnd('/').endsWith("/0/Download/Sunnify")

