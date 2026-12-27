package com.sunnypatel.sunnify.ui

import android.content.ClipDescription
import android.content.ClipboardManager
import android.content.Context
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.input.TextFieldLineLimits
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.foundation.text.input.clearText
import androidx.compose.foundation.text.input.setTextAndPlaceCursorAtEnd
import androidx.compose.foundation.text.selection.LocalTextSelectionColors
import androidx.compose.foundation.text.selection.TextSelectionColors
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalAccessibilityManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.sunnypatel.sunnify.R
import kotlinx.coroutines.delay

/** The bottom of the screen: a word from Sunnify, the link field, and the one thing to do next. */
@Composable
internal fun Dock(
    field: TextFieldState,
    running: Boolean,
    stopping: Boolean,
    queued: Int,
    message: String,
    dismissMessage: () -> Unit,
    submit: (String) -> Unit,
    stop: () -> Unit,
    besideFrom: Dp,
    modifier: Modifier = Modifier,
) {
    val context = LocalContext.current
    val focus = LocalFocusManager.current
    var nothingToPaste by remember { mutableStateOf(false) }
    val said = if (nothingToPaste) stringResource(R.string.nothing_to_paste) else message
    val filled = field.text.isNotBlank()
    val send = {
        if (field.text.isNotBlank() && !stopping) {
            nothingToPaste = false
            focus.clearFocus()
            submit(field.text.toString())
        }
    }
    val paste = {
        val link = copiedLink(context)
        nothingToPaste = link == null
        if (link != null) field.setTextAndPlaceCursorAtEnd(link)
    }

    // a run needs the room, and what is said during one is only ever about the queue
    val accessibility = LocalAccessibilityManager.current
    LaunchedEffect(said, running, stopping) {
        if (said.isEmpty() || !running || stopping) return@LaunchedEffect
        val time = 4_000L + said.length * 60
        delay(accessibility?.calculateRecommendedTimeoutMillis(time, containsText = true, containsControls = true) ?: time)
        nothingToPaste = false
        dismissMessage()
    }

    Column(modifier.padding(horizontal = Margin).padding(top = 8.dp, bottom = 16.dp)) {
        Message(said, Modifier.weight(1f, fill = false).wholeOrNothing { 60.dp.roundToPx() }) {
            if (nothingToPaste) nothingToPaste = false else dismissMessage()
        }
        if (queued > 0 && said.isEmpty()) {
            Text(
                pluralStringResource(R.plurals.queued, queued, queued),
                Modifier.padding(bottom = 8.dp).semantics { liveRegion = LiveRegionMode.Polite },
                style = Type.small,
            )
        }
        BoxWithConstraints {
            val beside = maxWidth / LocalDensity.current.fontScale >= if (running) minOf(260.dp, besideFrom) else besideFrom
            val link: @Composable (Modifier) -> Unit = { place ->
                LinkField(field, running, stopping, send, paste, place)
            }
            val action: @Composable (Modifier) -> Unit = { place ->
                if (running) {
                    ActionButton(
                        stringResource(if (stopping) R.string.stopping else R.string.stop),
                        stop,
                        place.dimmed(stopping),
                        icon = R.drawable.ic_stop,
                        enabled = !stopping,
                        height = 56.dp,
                    )
                } else {
                    ActionButton(
                        stringResource(if (filled) R.string.download else R.string.paste),
                        if (filled) send else paste,
                        place,
                        icon = if (filled) R.drawable.ic_download else R.drawable.ic_paste,
                        fill = Green,
                        ink = DeepViolet,
                        height = 56.dp,
                    )
                }
            }
            if (beside) {
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
                    link(Modifier.weight(1f))
                    action(Modifier)
                }
            } else {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    link(Modifier.fillMaxWidth())
                    action(Modifier.fillMaxWidth().wholeOrNothing { 48.dp.roundToPx() })
                }
            }
        }
    }
}

@Composable
private fun LinkField(
    field: TextFieldState,
    running: Boolean,
    stopping: Boolean,
    send: () -> Unit,
    paste: () -> Unit,
    modifier: Modifier,
) {
    val label = stringResource(R.string.link_field)
    val filled = field.text.isNotBlank()
    CompositionLocalProvider(LocalTextSelectionColors provides TextSelectionColors(Violet, Violet.copy(alpha = 0.25f))) {
        BasicTextField(
            field,
            modifier.semantics { contentDescription = label }.dimmed(stopping),
            enabled = !stopping,
            textStyle = Type.body.copy(color = DeepViolet),
            cursorBrush = SolidColor(Violet),
            lineLimits = TextFieldLineLimits.SingleLine,
            keyboardOptions = KeyboardOptions(
                keyboardType = KeyboardType.Uri, imeAction = ImeAction.Go, autoCorrectEnabled = false,
            ),
            onKeyboardAction = { send() },
            decorator = { input ->
                Row(
                    Modifier
                        .clip(ButtonShape)
                        .background(Color.White)
                        .heightIn(min = 56.dp)
                        .padding(start = 16.dp, end = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    BoxWithConstraints(Modifier.weight(1f)) {
                        if (field.text.isEmpty()) {
                            val measurer = rememberTextMeasurer()
                            val wordings = listOf(
                                stringResource(if (running) R.string.link_placeholder_running else R.string.link_placeholder),
                                label,
                                stringResource(R.string.link_placeholder_short),
                            )
                            Text(
                                wordings.firstOrNull { measurer.measure(it, Type.body, maxLines = 1).size.width <= constraints.maxWidth }
                                    ?: wordings.last(),
                                color = DeepViolet.copy(alpha = 0.66f),
                                style = Type.body,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                        input()
                    }
                    when {
                        running && filled -> ActionButton(
                            stringResource(R.string.add_link),
                            send,
                            fill = Green,
                            ink = DeepViolet,
                            enabled = !stopping,
                            description = stringResource(R.string.add_link_description),
                        )
                        running -> IconButton(
                            R.drawable.ic_paste, stringResource(R.string.paste), paste, ink = Violet, enabled = !stopping,
                        )
                        filled -> IconButton(
                            R.drawable.ic_close, stringResource(R.string.clear_field), { field.clearText() }, ink = Violet,
                        )
                    }
                }
            },
        )
    }
}

/** What Sunnify has to say about the last thing somebody did. */
@Composable
private fun Message(text: String, modifier: Modifier, dismiss: () -> Unit) {
    // the words stay while the card closes
    var shown by remember { mutableStateOf(text) }
    if (text.isNotEmpty()) shown = text
    val scroll = rememberScrollState()
    AnimatedVisibility(
        text.isNotEmpty(),
        modifier,
        enter = fadeIn() + expandVertically(expandFrom = Alignment.Bottom),
        exit = fadeOut() + shrinkVertically(shrinkTowards = Alignment.Bottom),
    ) {
        Row(
            Modifier
                .padding(bottom = 10.dp)
                .fillMaxWidth()
                .clip(RoundedCornerShape(14.dp))
                .background(DeepViolet.copy(alpha = 0.86f))
                .padding(start = 16.dp, end = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                // a long link stays behind its bullet
                shown.replace("• ", "•\u00A0"),
                Modifier
                    .weight(1f)
                    .heightIn(max = 260.dp)
                    .fadeAtEnd { scroll.canScrollForward }
                    .verticalScroll(scroll)
                    .padding(vertical = 14.dp)
                    .semantics { liveRegion = LiveRegionMode.Polite },
                style = Type.body,
            )
            IconButton(R.drawable.ic_close, stringResource(R.string.dismiss), dismiss, Modifier.align(Alignment.Top))
        }
    }
}

/** The text somebody copied, when it is about Spotify; anything else stays unread on the clipboard. */
private fun copiedLink(context: Context): String? {
    val clipboard = context.getSystemService(ClipboardManager::class.java)
    val kind = clipboard.primaryClipDescription ?: return null
    if (!kind.hasMimeType(ClipDescription.MIMETYPE_TEXT_PLAIN) && !kind.hasMimeType(ClipDescription.MIMETYPE_TEXT_HTML)) {
        return null
    }
    val text = clipboard.primaryClip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(context)?.toString()?.trim()
    // short links are on spoti.fi
    return text?.takeIf { "spoti" in it.lowercase() }
}
