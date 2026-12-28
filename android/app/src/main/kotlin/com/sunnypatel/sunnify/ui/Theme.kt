package com.sunnypatel.sunnify.ui

import android.app.Activity
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.text.selection.LocalTextSelectionColors
import androidx.compose.foundation.text.selection.TextSelectionColors
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.ReadOnlyComposable
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.CacheDrawScope
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.LineBreak
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.em
import androidx.compose.ui.unit.sp
import androidx.core.view.WindowCompat

// the desktop window's palette
internal val Cyan = Color(0xFF50D6FF)
internal val Violet = Color(0xFF7020D5)
internal val DeepViolet = Color(0xFF190A46)
internal val Navy = Color(0xFF0A0F9B)
internal val Green = Color(0xFF1ED760)
internal val Yellow = Color(0xFFFADF0B)

/** Quieter white for second lines; still 4.5:1 on the violet. */
internal val SoftWhite = Color(0xFFE3D6F8)

/** The tint behind a value or a second button, so white type reads anywhere on the gradient. */
internal val Tint = DeepViolet.copy(alpha = 0.42f)

internal class Styles(side: TextAlign) {
    // English words and titles in any script sit side by side, so each text reads in its own direction
    private val base = TextStyle(textAlign = side, textDirection = TextDirection.Content)
    val title = base.copy(
        fontSize = 26.sp, lineHeight = 32.sp, fontWeight = FontWeight.Bold,
        letterSpacing = (-0.02).em, lineBreak = LineBreak.Heading,
    )
    val brand = base.copy(fontSize = 24.sp, lineHeight = 30.sp, fontWeight = FontWeight.Bold, letterSpacing = (-0.02).em)
    val section = base.copy(fontSize = 19.sp, lineHeight = 25.sp, fontWeight = FontWeight.Bold, letterSpacing = (-0.01).em)
    val strong = base.copy(fontSize = 16.sp, lineHeight = 22.sp, fontWeight = FontWeight.SemiBold)
    val body = base.copy(fontSize = 16.sp, lineHeight = 23.sp)
    val small = base.copy(fontSize = 14.sp, lineHeight = 20.sp)
}

private val LeftStyles = Styles(TextAlign.Left)
private val RightStyles = Styles(TextAlign.Right)

internal val Type
    @Composable @ReadOnlyComposable
    get() = if (LocalLayoutDirection.current == LayoutDirection.Rtl) RightStyles else LeftStyles

/** The desktop stylesheet's gradient over a [width] by [height] box that starts at [left]. */
internal fun CacheDrawScope.sunnifyGradient(left: Float, width: Float, height: Float): Brush {
    fun x(share: Float) = (left + share * width).let {
        if (layoutDirection == LayoutDirection.Rtl) size.width - it else it
    }
    return Brush.linearGradient(
        0.227273f to Cyan,
        0.806818f to Violet,
        start = Offset(x(1.072045f), 0.124f * height),
        end = Offset(x(0.368f), height),
    )
}

/** Colours for everything drawn on the gradient; the same in a light and a dark system theme. */
@Composable
internal fun GradientTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = darkColorScheme(
            primary = Green, onPrimary = DeepViolet, background = Violet, onBackground = Color.White,
            surface = Violet, onSurface = Color.White, onSurfaceVariant = SoftWhite,
        ),
    ) {
        CompositionLocalProvider(LocalContentColor provides Color.White, content = content)
    }
}

/** Settings and licences follow the system: the gradient's violet end by day, its cyan end by night. */
@Composable
internal fun PageTheme(content: @Composable () -> Unit) {
    val dark = isSystemInDarkTheme()
    val scheme = if (dark) {
        darkColorScheme(
            primary = Cyan, onPrimary = DeepViolet, background = Color(0xFF130A2C), onBackground = Color(0xFFF4F0FF),
            surface = Color(0xFF130A2C), onSurface = Color(0xFFF4F0FF), onSurfaceVariant = Color(0xFFBDB4D9),
            surfaceVariant = Color(0xFF241844), outline = Color(0xFF7F73A6),
        )
    } else {
        lightColorScheme(
            primary = Violet, onPrimary = Color.White, background = Color.White, onBackground = Color(0xFF15151F),
            surface = Color.White, onSurface = Color(0xFF15151F), onSurfaceVariant = Color(0xFF5A5870),
            surfaceVariant = Color(0xFFF1ECFA), outline = Color(0xFF85809A),
        )
    }
    MaterialTheme(scheme) {
        CompositionLocalProvider(
            LocalContentColor provides scheme.onBackground,
            LocalTextSelectionColors provides TextSelectionColors(scheme.primary, scheme.primary.copy(alpha = 0.3f)),
            content = content,
        )
    }
}

/** False for a screen that only shows while a back gesture uncovers it; the system bars follow the one in front. */
internal val LocalInFront = compositionLocalOf { true }

/** Dark or light icons in the system bars, for what this screen puts behind them. */
@Composable
internal fun SystemBarIcons(darkStatus: Boolean, darkNavigation: Boolean) {
    val view = LocalView.current
    val window = (view.context as? Activity)?.window ?: return
    if (!LocalInFront.current) return
    SideEffect {
        window.isNavigationBarContrastEnforced = false
        WindowCompat.getInsetsController(window, view).apply {
            isAppearanceLightStatusBars = darkStatus
            isAppearanceLightNavigationBars = darkNavigation
        }
    }
}
