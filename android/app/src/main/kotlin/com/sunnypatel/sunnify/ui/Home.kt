package com.sunnypatel.sunnify.ui

import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.displayCutout
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.systemBars
import androidx.compose.foundation.layout.union
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.layout.windowInsetsTopHeight
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListLayoutInfo
import androidx.compose.foundation.lazy.LazyListPrefetchScope
import androidx.compose.foundation.lazy.LazyListPrefetchStrategy
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.layout.NestedPrefetchScope
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.foundation.text.input.clearText
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.foundation.text.input.setTextAndPlaceCursorAtEnd
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.BiasAlignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithCache
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.BlendMode
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.layout
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.isTraversalGroup
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.text
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.max
import androidx.compose.ui.unit.min
import com.sunnypatel.sunnify.Actions
import com.sunnypatel.sunnify.AppState
import com.sunnypatel.sunnify.R
import com.sunnypatel.sunnify.Run
import com.sunnypatel.sunnify.Song
import kotlin.math.sqrt
import kotlinx.coroutines.delay

internal val Margin = 24.dp

private const val REPOSITORY = "https://github.com/sunnypatell/sunnify-spotify-downloader"
internal const val NEW_ISSUE = "$REPOSITORY/issues/new/choose"
internal const val GITHUB = REPOSITORY

@Composable
internal fun Home(state: AppState, actions: Actions, openSettings: (String) -> Unit) {
    val field = rememberTextFieldState()
    val submit = linkSender(state, field, actions)

    BoxWithConstraints(Modifier.fillMaxSize().background(Violet)) {
        // halves of a tall screen would both be mostly empty, so it gets the phone's page in a readable column
        val twoPanes = maxWidth > if (maxWidth < 600.dp) max(maxHeight, 480.dp) else maxHeight * 0.8f
        val column = min(maxWidth, 560.dp)
        val list = rememberSongList()
        val room = coverSide(state, column, maxHeight, LocalDensity.current.fontScale)
        // under a small gradient the clock is on the violet and needs white
        val light = gradientSide(room, maxWidth) >= maxWidth * 0.88f
        SystemBarIcons(darkStatus = !twoPanes && light && !list.scrolledAway().value, darkNavigation = false)
        val sides = WindowInsets.systemBars.union(WindowInsets.displayCutout).only(WindowInsetsSides.Horizontal)
        if (twoPanes) {
            val tall = maxHeight > maxWidth * 0.7f
            val roomy = maxHeight >= 480.dp
            val besideFrom = if (roomy) 360.dp else 220.dp
            // half of a low screen is too short for a card under the title, and the sleeve can spare its half
            val cardAside = !roomy && state.hasNotice && state.run?.current == null
            Row(Modifier.fillMaxSize().paneGradient(WindowInsets.statusBars, WindowInsets.navigationBars).windowInsetsPadding(sides)) {
                Controls(
                    state, actions, openSettings, field, submit, list, wide = true, card = !cardAside,
                    cover = 0.dp, margin = 0.dp, besideFrom, Modifier.weight(1f),
                )
                if (cardAside) {
                    CardAside(Modifier.weight(1f)) { NoticeCard(state, actions) }
                } else {
                    Preview(state, roomy, tall, Modifier.weight(1f))
                }
            }
        } else {
            val side by animateDpAsState(room, label = "cover side")
            val shade by animateFloatAsState(if (light) 0f else 1f, label = "shade")
            Controls(
                state, actions, openSettings, field, submit, list, wide = false, card = true, side,
                margin = (maxWidth - column) / 2, besideFrom = if (maxWidth > column) 360.dp else Dp.Infinity,
                Modifier.fillMaxSize().scrolledGradient(list, gradientSide(side, maxWidth), shade, WindowInsets.statusBars).windowInsetsPadding(sides),
            )
            StatusBarShade(list)
        }
    }
}

/** A list without rows made ahead: Compose keeps one more of those alive with every song a run puts on top. */
@OptIn(ExperimentalFoundationApi::class)
@Suppress("DEPRECATION")
@Composable
private fun rememberSongList() = rememberLazyListState(prefetchStrategy = NothingAhead)

@OptIn(ExperimentalFoundationApi::class)
@Suppress("DEPRECATION")
private object NothingAhead : LazyListPrefetchStrategy {
    override fun LazyListPrefetchScope.onScroll(delta: Float, layoutInfo: LazyListLayoutInfo) = Unit
    override fun LazyListPrefetchScope.onVisibleItemsUpdated(layoutInfo: LazyListLayoutInfo) = Unit
    override fun NestedPrefetchScope.onNestedPrefetch(firstVisibleItemIndex: Int) = Unit
}

/** The cover takes the room the words of this state leave on the first screen. */
private fun coverSide(state: AppState, width: Dp, height: Dp, fontScale: Float): Dp {
    val run = state.run
    val words = when {
        // larger words also wrap more
        run == null -> 116.dp * sqrt(fontScale)
        run.running -> 210.dp
        run.current == null -> 240.dp
        run.single && run.failed == 0 -> 236.dp
        run.failed > 0 -> 370.dp
        else -> 300.dp
    }
    val card = if (state.hasNotice) 236.dp else 0.dp
    val dock = if (run?.running == true) 80.dp else 146.dp
    val bars = 144.dp
    val full = width - Margin * 2
    val room = height - bars - dock - (words + card) * fontScale
    return when {
        room >= full -> full
        // an empty sleeve makes way for words that would not fit
        run?.current == null && room < 96.dp * fontScale -> 0.dp
        // a cover that only just misses the right margin looks like a mistake
        else -> min(room, full * 0.82f).coerceAtLeast(96.dp)
    }
}

/** The words under a small cover are high up, and the light end has to stay above them. */
private fun gradientSide(cover: Dp, width: Dp) = min(width, 140.dp + cover * 0.94f)

/** Text shared to Sunnify lands in the field; a link leaves it once its download has started or is queued. */
@Composable
private fun linkSender(state: AppState, field: TextFieldState, actions: Actions): (String) -> Unit {
    var taken by rememberSaveable { mutableStateOf("") }
    var sent by rememberSaveable { mutableStateOf("") }
    LaunchedEffect(state.draft) {
        if (state.draft != taken && state.draft.isNotEmpty()) {
            val links = state.draft.replace('\n', ' ')
            // what is being typed meanwhile stays
            val typed = field.text.toString().takeIf { it.isNotBlank() && it != sent && it != links }
            field.setTextAndPlaceCursorAtEnd(listOfNotNull(links, typed).joinToString(" "))
        }
        taken = state.draft
    }
    LaunchedEffect(state.run?.link, state.run?.running, state.queued) {
        if (sent.isNotEmpty() && field.text.toString() == sent) field.clearText()
        sent = ""
    }
    return remember(actions, field) {
        { text ->
            sent = text
            actions.submit(text)
        }
    }
}

/** Everything but the preview: title, what is going on, the songs, and the dock. */
@Composable
private fun Controls(
    state: AppState,
    actions: Actions,
    openSettings: (String) -> Unit,
    field: TextFieldState,
    submit: (String) -> Unit,
    list: LazyListState,
    wide: Boolean,
    card: Boolean,
    cover: Dp,
    margin: Dp,
    besideFrom: Dp,
    modifier: Modifier,
) {
    val run = state.run
    val songs = run?.songs.orEmpty()
    val keys = remember(songs) { songKeys(songs) }
    // one lambda for the whole run, or every row would be drawn again with every change
    val play = remember(actions) { { song: Song -> actions.openSong(song) } }
    val closest = if (state.values["loose_match"] == "true") {
        ""
    } else {
        state.rows.firstOrNull { it.key == "loose_match" }?.label.orEmpty()
    }
    val statusBar = WindowInsets.statusBars
    Column(modifier) {
        LazyColumn(
            Modifier
                .weight(1f)
                .fillMaxWidth()
                .wholeOrNothing { statusBar.getTop(this) + HeaderHeight.roundToPx() }
                .fadeAtEdges(list, if (wide) statusBar else null),
            list,
            PaddingValues(horizontal = margin),
        ) {
            item("now", "now") {
                Column(Modifier.windowInsetsPadding(statusBar)) {
                    Header(if (wide) Color.White else Navy) { openSettings("") }
                    Now(state, actions, openSettings, wide, cover)
                }
            }
            if (card) item("card", "card") { NoticeCard(state, actions, Modifier.padding(horizontal = Margin)) }
            if (run != null) songs(run, keys, named = wide, closest, { openSettings("loose_match") }, play)
            item("end", "end") { Spacer(Modifier.height(24.dp)) }
        }
        if (state.ready && state.fatal.isEmpty()) {
            Dock(
                field,
                running = run?.running == true,
                stopping = run?.stopping == true,
                queued = state.queued.size,
                message = state.message,
                dismissMessage = actions::dismissMessage,
                submit = submit,
                stop = actions::stop,
                besideFrom,
                Modifier
                    .padding(horizontal = margin)
                    .below(statusBar)
                    .windowInsetsPadding(WindowInsets.navigationBars.only(WindowInsetsSides.Bottom).union(WindowInsets.ime)),
            )
        } else {
            Spacer(Modifier.windowInsetsPadding(WindowInsets.navigationBars))
        }
    }
}

/** Keeps a long message over an open keyboard from growing into the clock. */
private fun Modifier.below(top: WindowInsets) = layout { content, room ->
    val placed = content.measure(room.copy(maxHeight = maxOf(room.minHeight, room.maxHeight - top.getTop(this))))
    layout(placed.width, placed.height) { placed.place(0, 0) }
}

private val HeaderHeight = 64.dp

@Composable
private fun Header(gear: Color, openSettings: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().heightIn(min = HeaderHeight).padding(start = Margin, end = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(stringResource(R.string.app_name), Modifier.weight(1f).semantics { heading() }, style = Type.brand)
        IconButton(R.drawable.ic_settings, stringResource(R.string.settings), openSettings, ink = gear)
    }
}

/** What the big card says, from the state of the app. */
@Composable
private fun Now(state: AppState, actions: Actions, openSettings: (String) -> Unit, wide: Boolean, cover: Dp) {
    val run = state.run
    val song = run?.current
    // two panes show the song next door, so this side names the whole run
    val named = run != null && (!run.running || wide) && !(run.single && !wide)
    val title = when {
        state.fatal.isNotEmpty() -> stringResource(R.string.fatal_title)
        !state.ready -> stringResource(R.string.starting)
        run == null -> stringResource(R.string.idle_title)
        named && run.name.isNotBlank() && !run.single -> run.title
        song != null -> song.title
        run.running -> stringResource(R.string.looking_up)
        else -> stringResource(R.string.nothing_downloaded)
    }
    Column(Modifier.fillMaxWidth().padding(horizontal = Margin)) {
        if (cover > 0.dp) {
            CoverArt(song?.cover.orEmpty(), cover, stringResource(R.string.cover_art))
            Spacer(Modifier.height(20.dp))
        } else {
            Spacer(Modifier.height(4.dp))
        }
        Text(title, Modifier.semantics { heading() }, style = Type.title, maxLines = 3, overflow = TextOverflow.Ellipsis)
        when {
            state.fatal.isNotEmpty() -> Fatal(state.fatal, actions)
            !state.ready -> Starting()
            run == null -> Text(stringResource(R.string.idle_hint), Modifier.padding(top = 4.dp), color = SoftWhite, style = Type.body)
            else -> {
                if (named) {
                    if (!run.single && song != null) {
                        Byline(stringResource(if (run.kind == "album") R.string.album else R.string.playlist), "")
                    }
                } else if (song != null) {
                    Byline(song.artists, song.year)
                }
                Progress(run, wide)
                if (!run.running) Afterwards(run, actions, openSettings)
            }
        }
    }
}

@Composable
private fun Starting() {
    // most starts are over before these words are read
    var slow by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) {
        delay(600)
        slow = true
    }
    Text(
        if (slow) stringResource(R.string.starting_hint) else "",
        Modifier.padding(top = 4.dp, bottom = 16.dp),
        color = SoftWhite,
        style = Type.body,
    )
    ProgressLine(null, 0f, stringResource(R.string.starting))
}

@Composable
private fun Fatal(reason: String, actions: Actions) {
    Text(reason, Modifier.padding(top = 8.dp), style = Type.body)
    Text(stringResource(R.string.fatal_hint), Modifier.padding(top = 8.dp, bottom = 20.dp), color = SoftWhite, style = Type.body)
    Buttons {
        ActionButton(stringResource(R.string.share_log), actions::shareLog, fill = Green, ink = DeepViolet)
        ActionButton(stringResource(R.string.report_problem), { actions.open(NEW_ISSUE) })
    }
}

@Composable
private fun Byline(text: String, year: String) {
    Row(
        Modifier.fillMaxWidth().padding(top = 4.dp).heightIn(min = 28.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(text, Modifier.weight(1f), style = Type.body, maxLines = 2, overflow = TextOverflow.Ellipsis)
        if (year.isNotEmpty()) Tag(year, stringResource(R.string.released, year))
    }
}

/** The line, the counter and the words under it. */
@Composable
private fun Progress(run: Run, wide: Boolean) {
    val counter = run.counter()
    // two panes draw it under the cover, once there is one
    if ((!wide || run.current == null) && (run.running || run.savedAny || run.failed > 0 || run.total > 0)) {
        ProgressLine(run.progress(), run.failedShare(), stringResource(R.string.progress), Modifier.padding(top = 18.dp))
    }
    if (counter.isNotEmpty()) Text(counter, Modifier.padding(top = 14.dp), style = Type.strong)
    if (run.status.isNotEmpty()) {
        Text(
            run.status,
            Modifier.padding(top = if (counter.isEmpty()) 14.dp else 4.dp).spokenSlowly(run.status, run.running),
            color = if (run.running) SoftWhite else Color.White,
            style = Type.body,
            maxLines = if (run.running) 3 else Int.MAX_VALUE,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

/** A live region that speaks at most every few seconds: a run changes its words several times a second. */
@Composable
private fun Modifier.spokenSlowly(words: String, busy: Boolean): Modifier {
    val latest by rememberUpdatedState(words)
    var spoken by remember { mutableStateOf(words) }
    LaunchedEffect(busy) {
        snapshotFlow { latest }.collect {
            spoken = it
            if (busy) delay(6_000)
        }
    }
    return clearAndSetSemantics {
        text = AnnotatedString(spoken)
        liveRegion = LiveRegionMode.Polite
    }
}

/** What can be done with a run that is over. */
@Composable
private fun Afterwards(run: Run, actions: Actions, openSettings: (String) -> Unit) {
    val song = run.current
    Buttons(Modifier.padding(top = 18.dp)) {
        if (run.single && song != null && song.playable) {
            ActionButton(stringResource(R.string.play), { actions.openSong(song) }, icon = R.drawable.ic_play)
        }
        if (run.failed > 0 || run.unfinished || !run.savedAny) {
            ActionButton(
                stringResource(if (run.unfinished && run.failed == 0 && run.savedAny) R.string.carry_on else R.string.try_again),
                { actions.submit(run.link) },
                icon = R.drawable.ic_retry,
            )
        }
        // the engine names them only when YouTube refuses this network
        if ("YouTube cookies" in run.status || "your cookies" in run.status) {
            ActionButton(stringResource(R.string.cookies), { openSettings(COOKIES) })
        }
        if (run.savedAny) {
            ActionButton(stringResource(R.string.open_folder), actions::openFolder, icon = R.drawable.ic_folder)
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Buttons(modifier: Modifier = Modifier, buttons: @Composable () -> Unit) {
    FlowRow(
        modifier,
        horizontalArrangement = Arrangement.spacedBy(10.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) { buttons() }
}

/** The right half of a wide screen: the cover and the song on it, like the desktop's drawer. */
@Composable
private fun Preview(state: AppState, roomy: Boolean, tall: Boolean, modifier: Modifier) {
    val run = state.run
    val song = run?.current
    val bars = WindowInsets.systemBars.only(WindowInsetsSides.Vertical).asPaddingValues()
    BoxWithConstraints(
        modifier
            .fillMaxHeight()
            .padding(bars)
            .padding(horizontal = if (roomy) 44.dp else 32.dp, vertical = if (roomy) 56.dp else 20.dp)
            .semantics { isTraversalGroup = true },
        // on a tall screen the art stays where the gradient is light
        contentAlignment = BiasAlignment(0f, if (tall) -1f else 0f),
    ) {
        val words = if (song == null) 0.dp else 120.dp * LocalDensity.current.fontScale
        val side = min(maxWidth, maxHeight - words).coerceIn(96.dp, 520.dp)
        // large type leaves a low screen a cover too narrow to write under
        Column(Modifier.widthIn(max = if (side < 160.dp) maxWidth else side)) {
            CoverArt(song?.cover.orEmpty(), side, stringResource(R.string.cover_art))
            if (run != null && song != null) {
                Text(
                    song.title,
                    Modifier.padding(top = 18.dp),
                    style = Type.section,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Byline(song.artists, song.year)
                ProgressLine(run.progress(), run.failedShare(), stringResource(R.string.progress), Modifier.padding(top = 14.dp))
            }
        }
    }
}

@Composable
private fun CardAside(modifier: Modifier, card: @Composable () -> Unit) {
    Box(
        modifier
            .fillMaxHeight()
            .windowInsetsPadding(WindowInsets.statusBars)
            .verticalScroll(rememberScrollState())
            .windowInsetsPadding(WindowInsets.navigationBars)
            // a card keeps this much above itself
            .padding(start = 32.dp, end = 32.dp, bottom = 24.dp),
        contentAlignment = Alignment.Center,
    ) { card() }
}

/** True once the light end of the gradient has left the top of the screen. */
@Composable
private fun LazyListState.scrolledAway() = remember(this) {
    derivedStateOf { firstVisibleItemIndex > 0 || firstVisibleItemScrollOffset > 240 }
}

/** The gradient behind the big card. It scrolls with the page, so text keeps the contrast of its own spot. */
private fun Modifier.scrolledGradient(list: LazyListState, side: Dp, shade: Float, statusBar: WindowInsets) = drawWithCache {
    val brush = sunnifyGradient(size.width - side.toPx(), side.toPx(), side.toPx())
    val dark = clockShade(statusBar)
    onDrawBehind {
        val card = list.layoutInfo.visibleItemsInfo.firstOrNull()?.takeIf { it.index == 0 } ?: return@onDrawBehind
        val away = -card.offset.toFloat()
        translate(top = -away) {
            drawRect(brush, size = Size(size.width, size.height + away))
            if (shade > 0f) drawRect(dark, alpha = shade)
        }
        // all violet by the time the card is gone, so nothing jumps
        drawRect(Violet, alpha = (away / card.size * 2 - 1).coerceIn(0f, 1f))
    }
}

/** On two panes the gradient belongs to the preview; its height is capped to keep the controls on the violet end. */
private fun Modifier.paneGradient(statusBar: WindowInsets, buttons: WindowInsets) = drawWithCache {
    val brush = sunnifyGradient(size.width / 2, size.width / 2, minOf(size.height, size.width * 0.45f))
    val shade = clockShade(statusBar)
    // a phone on its side has back and home at one side, where they may be on the cyan too
    val sides = listOf(0f to buttons.getLeft(this, layoutDirection), size.width to -buttons.getRight(this, layoutDirection))
        .filter { it.second != 0 }
        .map { (edge, inwards) -> Brush.horizontalGradient(Shade, edge, edge + inwards * 2f) }
    onDrawBehind {
        drawRect(brush)
        drawRect(shade)
        sides.forEach { drawRect(it) }
    }
}

/** For a clock on the violet and a battery on the cyan, which both have to be white. */
private fun Density.clockShade(statusBar: WindowInsets) = Brush.verticalGradient(Shade, 0f, statusBar.getTop(this) * 2f + 1f)

private val Shade = listOf(DeepViolet.copy(alpha = 0.66f), Color.Transparent)

/** Keeps songs from running through the clock once the page has scrolled. */
@Composable
private fun StatusBarShade(list: LazyListState) {
    Spacer(
        Modifier.fillMaxWidth().windowInsetsTopHeight(WindowInsets.statusBars).graphicsLayer {
            alpha = if (list.firstVisibleItemIndex > 0) 1f else (list.firstVisibleItemScrollOffset / 240f).coerceIn(0f, 1f)
        }.background(Violet),
    )
}

/** Whether words are cut off at the bottom; the empty last item does not count. */
private fun LazyListState.goesOn() = layoutInfo.run { (visibleItemsInfo.lastOrNull()?.index ?: 0) < totalItemsCount - 1 }

/** Fades the last lines of a longer list instead of cutting them, and the ones that would run into the [clock]. */
private fun Modifier.fadeAtEdges(list: LazyListState, clock: WindowInsets?) = this
    .graphicsLayer {
        val fades = list.goesOn() || (clock != null && list.canScrollBackward)
        compositingStrategy = if (fades) CompositingStrategy.Offscreen else CompositingStrategy.Auto
    }
    .drawWithContent {
        drawContent()
        if (list.goesOn()) {
            val top = size.height - 32.dp.toPx()
            drawRect(Brush.verticalGradient(listOf(Color.Black, Color.Transparent), top, size.height), blendMode = BlendMode.DstIn)
        }
        val bar = clock?.getTop(this) ?: 0
        if (bar > 0 && list.canScrollBackward) {
            val end = bar * 1.4f
            drawRect(
                Brush.verticalGradient(listOf(Color.Transparent, Color.Black), bar * 0.9f, end),
                size = Size(size.width, end),
                blendMode = BlendMode.DstIn,
            )
        }
    }
