package com.sunnypatel.sunnify.ui

import androidx.annotation.DrawableRes
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.ExitTransition
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.draw.dropShadow
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.BlendMode
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.layout
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.ProgressBarRangeInfo
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.progressBarRangeInfo
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay

internal val CoverShape = RoundedCornerShape(16.dp)
internal val ButtonShape = RoundedCornerShape(12.dp)

/** One button for the whole app: green for the thing to do, tinted for the rest. */
@Composable
internal fun ActionButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    @DrawableRes icon: Int? = null,
    fill: Color = Tint,
    ink: Color = Color.White,
    enabled: Boolean = true,
    height: Dp = 48.dp,
    description: String? = null,
) {
    Row(
        modifier
            .clip(ButtonShape)
            .background(fill)
            .clickable(enabled = enabled, role = Role.Button, onClick = onClick)
            .then(if (description != null) Modifier.semantics { contentDescription = description } else Modifier)
            .heightIn(min = height)
            .padding(horizontal = if (fill == Color.Transparent) 12.dp else 16.dp, vertical = 8.dp),
        horizontalArrangement = Arrangement.Center,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (icon != null) {
            Icon(painterResource(icon), null, Modifier.size(with(LocalDensity.current) { 20.sp.toDp() }), ink)
            Spacer(Modifier.width(8.dp))
        }
        Text(text, color = ink, style = Type.strong, textAlign = TextAlign.Center)
    }
}

@Composable
internal fun IconButton(
    @DrawableRes icon: Int,
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    ink: Color = LocalContentColor.current,
    enabled: Boolean = true,
) {
    Box(
        modifier
            .size(48.dp)
            .clip(CircleShape)
            .clickable(enabled = enabled, role = Role.Button, onClickLabel = null, onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        Icon(painterResource(icon), label, Modifier.size(24.dp), ink)
    }
}

/** A thin rounded line like the desktop's, with what failed at its end; null while there is nothing to count yet. */
@Composable
internal fun ProgressLine(progress: Float?, failed: Float, label: String, modifier: Modifier = Modifier) {
    val shown by animateFloatAsState(progress ?: 0f, tween(450), label = "progress")
    val lost by animateFloatAsState(failed, tween(450), label = "failed")
    val sweep = if (progress == null) {
        rememberInfiniteTransition(label = "sweep").animateFloat(
            0f, 1f, infiniteRepeatable(tween(1400, easing = LinearEasing), RepeatMode.Restart), label = "sweep",
        )
    } else {
        null
    }
    Canvas(
        modifier
            .fillMaxWidth()
            .height(6.dp)
            .semantics {
                contentDescription = label
                progressBarRangeInfo =
                    if (progress == null) ProgressBarRangeInfo.Indeterminate else ProgressBarRangeInfo(progress, 0f..1f)
            },
    ) {
        line(Color.White.copy(alpha = 0.27f), 0f, size.width)
        if (sweep != null) {
            val length = size.width * 0.3f
            val head = (size.width + length) * sweep.value
            line(Green, maxOf(0f, head - length), minOf(size.width, head))
        } else if (shown > 0f) {
            val end = maxOf(size.height, size.width * shown.coerceAtMost(1f))
            if (lost > 0f) line(Yellow, 0f, end)
            line(Green, 0f, end - size.width * lost)
        }
    }
}

private fun DrawScope.line(color: Color, from: Float, to: Float) {
    if (to <= from) return
    val left = if (layoutDirection == LayoutDirection.Rtl) size.width - to else from
    drawRoundRect(color, Offset(left, 0f), Size(to - from, size.height), CornerRadius(size.height / 2))
}

/** A short value on a tinted pill, such as the year. */
@Composable
internal fun Tag(text: String, description: String, modifier: Modifier = Modifier) {
    Text(
        text,
        modifier
            .clip(CircleShape)
            .background(Tint)
            .padding(horizontal = 12.dp, vertical = 4.dp)
            .semantics { contentDescription = description },
        style = Type.small,
    )
}

/** The big square of cover art; an empty record sleeve until there is some. */
@Composable
internal fun CoverArt(url: String, side: Dp, description: String, modifier: Modifier = Modifier) {
    val pixels = with(LocalDensity.current) { side.roundToPx() }
    val art by rememberCover(url, pixels)
    var shown by remember { mutableStateOf(art) }
    LaunchedEffect(art, url) {
        // the last picture stays up for a moment, so quick changes do not flash the empty sleeve
        if (art == null && shown != null) delay(300)
        shown = art
    }
    // around the pictures, because what fades is cut off at its own edge
    val depth by animateFloatAsState(if (shown == null) 0f else 0.55f, tween(300), label = "shadow")
    AnimatedContent(
        shown,
        modifier
            .size(side)
            .then(
                if (shown == null && depth == 0f) {
                    Modifier
                } else {
                    Modifier.dropShadow(CoverShape) {
                        radius = 26.dp.toPx()
                        offset = Offset(0f, 10.dp.toPx())
                        color = DeepViolet
                        alpha = depth
                    }
                },
            )
            .then(
                if (url.isEmpty()) {
                    Modifier
                } else {
                    Modifier.semantics(mergeDescendants = true) {
                        contentDescription = description
                        role = Role.Image
                    }
                },
            ),
        transitionSpec = {
            // a new picture covers the last one, so the background never shows through
            val leave = if (targetState == null) fadeOut(tween(300)) else ExitTransition.KeepUntilTransitionsFinished
            fadeIn(tween(300)) togetherWith leave using null
        },
        label = "cover",
    ) { picture ->
        if (picture == null) {
            Sleeve(CoverShape, Modifier.fillMaxSize())
        } else {
            Image(
                picture,
                null,
                Modifier
                    .fillMaxSize()
                    .clip(CoverShape)
                    .hairline(CoverShape),
                contentScale = ContentScale.Crop,
            )
        }
    }
}

/** A song's own small cover in the list. */
@Composable
internal fun Thumbnail(url: String, side: Dp, modifier: Modifier = Modifier) {
    val pixels = with(LocalDensity.current) { side.roundToPx() }
    val art by rememberCover(url, pixels)
    val shape = RoundedCornerShape(8.dp)
    val picture = art
    if (picture == null) {
        Sleeve(shape, modifier.size(side))
    } else {
        Image(picture, null, modifier.size(side).clip(shape).hairline(shape), contentScale = ContentScale.Crop)
    }
}

/** The desktop's empty sleeve: a disc, its label, the spindle and two grooves. */
@Composable
private fun Sleeve(shape: Shape, modifier: Modifier) {
    Canvas(modifier.clip(shape).background(Color.White.copy(alpha = 34 / 255f)).hairline(shape)) {
        val side = size.minDimension
        for ((share, alpha) in listOf(0.29f to 30, 0.105f to 56, 0.02f to 150)) {
            drawCircle(Color.White.copy(alpha = alpha / 255f), side * share)
        }
        for (share in listOf(0.17f, 0.23f)) {
            drawCircle(Color.White.copy(alpha = 30 / 255f), side * share, style = Stroke(1.dp.toPx()))
        }
    }
}

/** An edge for art that is the colour of what is behind it. */
private fun Modifier.hairline(shape: Shape) = border(1.dp, Color.White.copy(alpha = 46 / 255f), shape)

/** Leaves out what an open keyboard has left less than [least] for, instead of cutting it. */
internal fun Modifier.wholeOrNothing(least: Density.() -> Int) = layout { content, room ->
    if (room.maxHeight < least()) return@layout layout(room.minWidth, room.minHeight) {}
    val placed = content.measure(room)
    layout(placed.width, placed.height) { placed.place(0, 0) }
}

/** Fades the last lines of something that [goesOn] instead of cutting them. */
internal fun Modifier.fadeAtEnd(goesOn: () -> Boolean) = this
    .graphicsLayer {
        compositingStrategy = if (goesOn()) CompositingStrategy.Offscreen else CompositingStrategy.Auto
    }
    .drawWithContent {
        drawContent()
        if (goesOn()) {
            val top = size.height - minOf(32.dp.toPx(), size.height / 3)
            drawRect(Brush.verticalGradient(listOf(Color.Black, Color.Transparent), top, size.height), blendMode = BlendMode.DstIn)
        }
    }

/** Dims what cannot be used right now. */
internal fun Modifier.dimmed(off: Boolean) = if (off) alpha(0.45f) else this
