package com.sunnypatel.sunnify.ui

import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.SizeTransform
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.sunnypatel.sunnify.Actions
import com.sunnypatel.sunnify.AppState
import com.sunnypatel.sunnify.R
import com.sunnypatel.sunnify.Update

private enum class Kind { None, Access, Update, Star }

private data class Notice(val kind: Kind, val folder: String, val update: Update)

internal val AppState.hasNotice get() = needsFolderAccess || update != null || askStar

/** One card at a time, the one that blocks downloads first. */
@Composable
internal fun NoticeCard(state: AppState, actions: Actions, modifier: Modifier = Modifier) {
    val kind = when {
        state.needsFolderAccess -> Kind.Access
        state.update != null -> Kind.Update
        state.askStar -> Kind.Star
        else -> Kind.None
    }
    AnimatedContent(
        Notice(kind, state.values["download_path"].orEmpty(), state.update ?: Update("", "")),
        modifier,
        transitionSpec = {
            fadeIn() + expandVertically() togetherWith fadeOut() + shrinkVertically() using SizeTransform(clip = false)
        },
        label = "notice",
        contentKey = { it.kind },
    ) { (shown, folder, update) ->
        when (shown) {
            Kind.None -> Unit
            Kind.Access -> Card(
                stringResource(R.string.access_title),
                stringResource(if (isDefaultFolder(folder)) R.string.access_body_default else R.string.access_body, folderName(folder)),
            ) {
                Main(stringResource(R.string.access_action), actions::allowFolderAccess)
                if (!isDefaultFolder(folder)) Other(stringResource(R.string.access_default), actions::resetFolder)
            }
            Kind.Update -> Card(stringResource(R.string.update_title, update.version), stringResource(R.string.update_body)) {
                Main(stringResource(R.string.update_action)) { actions.open(update.url) }
                if (update.page.isNotEmpty()) Other(stringResource(R.string.update_news)) { actions.open(update.page) }
                Other(stringResource(R.string.update_later), actions::dismissUpdate)
            }
            Kind.Star -> Card(stringResource(R.string.star_title), stringResource(R.string.star_body)) {
                Main(stringResource(R.string.star_action)) {
                    actions.open(GITHUB)
                    actions.dismissStar()
                }
                Other(stringResource(R.string.star_later), actions::dismissStar)
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Card(title: String, body: String, buttons: @Composable () -> Unit) {
    Column(
        Modifier
            .padding(top = 24.dp)
            .fillMaxWidth()
            .clip(RoundedCornerShape(18.dp))
            .background(Color.White)
            .padding(start = 20.dp, end = 20.dp, top = 18.dp, bottom = 14.dp),
    ) {
        Text(title, Modifier.semantics { heading() }, color = DeepViolet, style = Type.section)
        Text(body, Modifier.padding(top = 6.dp, bottom = 14.dp), color = Color(0xFF56506E), style = Type.small)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(4.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) { buttons() }
    }
}

@Composable
private fun Main(text: String, onClick: () -> Unit) = ActionButton(text, onClick, fill = Green, ink = DeepViolet)

@Composable
private fun Other(text: String, onClick: () -> Unit) = ActionButton(text, onClick, fill = Color.Transparent, ink = Violet)
