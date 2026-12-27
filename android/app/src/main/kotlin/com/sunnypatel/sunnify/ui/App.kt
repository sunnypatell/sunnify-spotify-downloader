package com.sunnypatel.sunnify.ui

import androidx.activity.compose.PredictiveBackHandler
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.core.SeekableTransitionState
import androidx.compose.animation.core.rememberTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.unit.LayoutDirection
import com.sunnypatel.sunnify.Actions
import com.sunnypatel.sunnify.AppState
import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.launch

private enum class Screen { Home, Settings, Licences, Licence }

@Composable
fun SunnifyApp(state: AppState, actions: Actions) {
    var screen by rememberSaveable { mutableStateOf(Screen.Home) }
    var licence by rememberSaveable { mutableIntStateOf(0) }
    var wanted by rememberSaveable { mutableStateOf("") }
    val moving = remember { SeekableTransitionState(screen) }
    val scope = rememberCoroutineScope()
    val saved = rememberSaveableStateHolder()
    val back = { screen = Screen.entries[maxOf(0, screen.ordinal - 1)] }

    // a link shared from another app is worth seeing, whatever screen was open
    var seen by rememberSaveable { mutableLongStateOf(state.shared) }
    LaunchedEffect(state.shared) {
        if (state.shared > seen) screen = Screen.Home
        seen = state.shared
    }

    LaunchedEffect(screen) { if (moving.currentState != screen || moving.targetState != screen) moving.animateTo(screen) }
    PredictiveBackHandler(enabled = screen != Screen.Home) { gesture ->
        val behind = Screen.entries[screen.ordinal - 1]
        try {
            gesture.collect { moving.seekTo(it.progress, behind) }
            back()
        } catch (cancelled: CancellationException) {
            scope.launch { moving.animateTo(screen) }
            throw cancelled
        }
    }

    val rtl = LocalLayoutDirection.current == LayoutDirection.Rtl
    rememberTransition(moving, label = "screen").AnimatedContent(
        transitionSpec = {
            // a deeper screen lies on top of the one before it, which only moves a little underneath
            val end = if (rtl) -1 else 1
            val deeper = targetState > initialState
            val enter = slideInHorizontally(tween(320)) { if (deeper) end * it else -end * it / 6 }
            val exit = slideOutHorizontally(tween(320)) { if (deeper) -end * it / 6 else end * it }
            (enter togetherWith exit).apply { targetContentZIndex = targetState.ordinal.toFloat() }
        },
    ) { shown ->
        saved.SaveableStateProvider(shown) {
            CompositionLocalProvider(LocalInFront provides (shown == screen)) {
                when (shown) {
                    Screen.Home -> GradientTheme {
                        Home(state, actions) { row ->
                            wanted = row
                            saved.removeState(Screen.Settings)
                            screen = Screen.Settings
                        }
                    }
                    Screen.Settings -> PageTheme { Settings(state, actions, wanted, back) { screen = Screen.Licences } }
                    Screen.Licences -> PageTheme {
                        Licences(back) {
                            licence = it
                            screen = Screen.Licence
                        }
                    }
                    Screen.Licence -> PageTheme { LicenceText(licence, state.versions["Sunnify"].orEmpty(), actions, back) }
                }
            }
        }
    }
}
