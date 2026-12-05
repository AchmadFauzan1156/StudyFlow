package id.studyflow.android

import android.Manifest
import android.app.AlarmManager
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import id.studyflow.data.reminders.ReminderPlatform
import id.studyflow.data.reminders.ReminderService
import id.studyflow.data.sync.SyncManager
import id.studyflow.domain.Reminder
import id.studyflow.domain.reminderText
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import org.koin.core.component.KoinComponent
import org.koin.core.component.inject
import java.util.concurrent.TimeUnit

private const val CHANNEL_DEADLINES = "deadlines"
private const val SYNC_WORK = "background-sync"

/**
 * Notifikasi pengingat dan alarm untuk pengingat berikutnya. Alarm memakai setAndAllowWhileIdle: tanpa izin
 * alarm tepat waktu, tetap berbunyi saat Doze (paling lambat beberapa menit), dan dibatalkan saat jadwal kosong.
 */
class AndroidReminderPlatform(private val context: Context) : ReminderPlatform {
    init {
        val channel = NotificationChannel(CHANNEL_DEADLINES, "Pengingat tenggat", NotificationManager.IMPORTANCE_HIGH)
            .apply { description = "Tugas yang tenggatnya 24 jam atau 1 jam lagi" }
        context.getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
    }

    override fun notify(reminders: List<Reminder>) {
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            return
        }
        val open = PendingIntent.getActivity(
            context,
            0,
            Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val manager = NotificationManagerCompat.from(context)
        reminders.forEach { reminder ->
            val (title, body) = reminderText(reminder)
            val notification = NotificationCompat.Builder(context, CHANNEL_DEADLINES)
                .setSmallIcon(R.drawable.ic_launcher_monochrome)
                .setContentTitle(title)
                .setContentText(body)
                .setCategory(NotificationCompat.CATEGORY_REMINDER)
                .setPriority(NotificationCompat.PRIORITY_HIGH)
                .setContentIntent(open)
                .setAutoCancel(true)
                .build()
            // Satu notifikasi per tugas: pengingat 1 jam menggantikan pengingat 24 jam.
            manager.notify(reminder.task.id.hashCode(), notification)
        }
    }

    override fun scheduleNext(atMillis: Long?) {
        val alarms = context.getSystemService(AlarmManager::class.java)
        val pending = PendingIntent.getBroadcast(
            context,
            0,
            Intent(context, ReminderAlarmReceiver::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        if (atMillis == null) {
            alarms.cancel(pending)
            pending.cancel()
        } else {
            alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, atMillis, pending)
        }
    }
}

/** Dibangunkan alarm pengingat: kirim pengingat yang jatuh tempo lalu jadwalkan alarm berikutnya. */
class ReminderAlarmReceiver :
    BroadcastReceiver(),
    KoinComponent {
    private val reminders: ReminderService by inject()

    override fun onReceive(context: Context, intent: Intent) {
        val result = goAsync()
        CoroutineScope(Dispatchers.IO).launch {
            try {
                reminders.check()
            } finally {
                result.finish()
            }
        }
    }
}

/**
 * Sync latar belakang tiap jam saat ada jaringan, agar perubahan dari perangkat lain (termasuk tenggat baru)
 * sudah ada saat aplikasi dibuka dan pengingat tetap akurat. Juga memulihkan alarm setelah perangkat restart.
 */
class BackgroundSyncWorker(context: Context, params: WorkerParameters) :
    CoroutineWorker(context, params),
    KoinComponent {
    private val sync: SyncManager by inject()
    private val reminders: ReminderService by inject()

    override suspend fun doWork(): Result {
        val synced = sync.syncNow()
        runCatching { reminders.check() }
        return if (synced) Result.success() else Result.retry()
    }

    companion object {
        fun schedule(context: Context) {
            val request = PeriodicWorkRequestBuilder<BackgroundSyncWorker>(1, TimeUnit.HOURS)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build()
            WorkManager.getInstance(context).enqueueUniquePeriodicWork(SYNC_WORK, ExistingPeriodicWorkPolicy.KEEP, request)
        }
    }
}
