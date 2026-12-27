package com.sunnypatel.sunnify

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.IBinder
import android.os.PowerManager
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.conflate
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.filterNotNull
import kotlinx.coroutines.flow.takeWhile
import kotlinx.coroutines.launch

/** Keeps the process alive and the phone awake while [Downloads] works, and says how far it is. */
class DownloadService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val notices by lazy { getSystemService(NotificationManager::class.java) }
    private val awake by lazy {
        getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "sunnify:download")
            .apply { setReferenceCounted(false) }
    }
    private var newest = 0
    private var watching: Job? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        newest = startId
        if (intent?.action == STOP) Downloads.stop()
        ServiceCompat.startForeground(
            this,
            PROGRESS,
            progress(Downloads.state.value),
            ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC,
        )
        awake.acquire(LONGEST_SILENCE)
        if (watching?.isActive != true) watching = scope.launch { watch() }
        return START_NOT_STICKY
    }

    private suspend fun watch() {
        combine(Downloads.state, Downloads.busy) { state, busy -> if (busy) state else null }
            .distinctUntilChanged()
            .conflate()
            .takeWhile { it != null }
            .filterNotNull()
            .collect { state ->
                // a run may take days, one that has nothing to say any more may not keep the phone up
                awake.acquire(LONGEST_SILENCE)
                notices.notify(PROGRESS, progress(state))
                delay(500) // android drops updates that come faster
            }
        finish(Downloads.state.value)
    }

    private fun finish(state: AppState) {
        watching?.cancel()
        ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
        if (!MainActivity.visible) notices.notify(RESULT, result(state))
        stopSelf(newest)
    }

    // from android 15; the app is stopped by force when the service is still there seconds later
    override fun onTimeout(startId: Int, fgsType: Int) {
        Downloads.outOfTime()
        finish(Downloads.state.value)
    }

    override fun onDestroy() {
        scope.cancel()
        if (awake.isHeld) awake.release()
    }

    private fun progress(state: AppState): Notification {
        val run = state.run
        val lost = if (run != null && run.failed > 0) ", ${run.failed} failed" else ""
        val counting = run != null && run.total > 1 && run.done < run.total && !run.stopping
        return notice(ONGOING)
            .setContentTitle(run?.let(::title) ?: "Starting the download")
            .setContentText(if (counting) "${run.done} of ${run.total}$lost" else run?.status)
            .setProgress(run?.total ?: 0, run?.done ?: 0, run == null || run.done == 0)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .apply {
                if (run?.stopping != true) addAction(R.drawable.ic_stop, getString(R.string.stop), stop())
            }
            .build()
    }

    private fun result(state: AppState): Notification {
        val words = state.message.ifEmpty { state.run?.status.orEmpty() }
        return notice(FINISHED)
            .setContentTitle(state.run?.let(::title) ?: getString(R.string.app_name))
            .setContentText(words)
            .setStyle(NotificationCompat.BigTextStyle().bigText(words))
            .setAutoCancel(true)
            .build()
    }

    private fun title(run: Run) =
        run.name.takeIf { run.kind != "track" && it.isNotEmpty() }
            ?: run.songs.firstOrNull()?.title
            ?: getString(R.string.app_name)

    private fun notice(channel: String): NotificationCompat.Builder {
        notices.createNotificationChannels(
            listOf(
                NotificationChannel(ONGOING, "Download progress", NotificationManager.IMPORTANCE_LOW),
                NotificationChannel(FINISHED, "Finished downloads", NotificationManager.IMPORTANCE_DEFAULT),
            ),
        )
        val open = Intent(this, MainActivity::class.java)
        return NotificationCompat.Builder(this, channel)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentIntent(PendingIntent.getActivity(this, 0, open, PendingIntent.FLAG_IMMUTABLE))
    }

    private fun stop() = PendingIntent.getService(
        this,
        0,
        Intent(this, DownloadService::class.java).setAction(STOP),
        PendingIntent.FLAG_IMMUTABLE,
    )

    companion object {
        fun start(context: Context) =
            ContextCompat.startForegroundService(context, Intent(context, DownloadService::class.java))

        private const val STOP = "stop"
        private const val ONGOING = "progress"
        private const val FINISHED = "finished"
        private const val PROGRESS = 1
        private const val RESULT = 2
        private const val LONGEST_SILENCE = 60 * 60 * 1000L
    }
}
