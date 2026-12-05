package id.studyflow.android

import android.Manifest
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import androidx.lifecycle.Lifecycle
import androidx.test.core.app.ActivityScenario
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.rule.GrantPermissionRule
import androidx.work.ListenableWorker
import androidx.work.testing.TestListenableWorkerBuilder
import id.studyflow.data.repository.CourseRepository
import id.studyflow.data.repository.TaskInput
import id.studyflow.data.repository.TaskRepository
import id.studyflow.domain.Reminder
import id.studyflow.domain.ReminderKind
import id.studyflow.domain.ReminderTask
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.koin.core.context.GlobalContext

/**
 * Tes di perangkat/emulator sungguhan: hal yang tidak bisa diuji di JVM (SQLite bawaan Android lewat Room,
 * notifikasi, AlarmManager, WorkManager, dan aplikasi yang benar-benar terbuka).
 */
@RunWith(AndroidJUnit4::class)
class DeviceTest {
    private val context: Context = ApplicationProvider.getApplicationContext()

    @get:Rule
    val notifications: GrantPermissionRule =
        if (Build.VERSION.SDK_INT >= 33) GrantPermissionRule.grant(Manifest.permission.POST_NOTIFICATIONS) else GrantPermissionRule.grant()

    @Test
    fun appOpensWithoutCrashing() {
        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            assertEquals(Lifecycle.State.RESUMED, scenario.state)
        }
    }

    @Test
    fun roomDatabaseWorksOnDevice() = runBlocking {
        val koin = GlobalContext.get()
        val courses = koin.get<CourseRepository>()
        val tasks = koin.get<TaskRepository>()
        val courseId = courses.create("Uji Perangkat ${System.nanoTime()}", null)
        val taskId = tasks.create(courseId, TaskInput("Tugas uji", "", System.currentTimeMillis() + 86_400_000, "Asia/Jakarta"))
        assertEquals("Tugas uji", tasks.get(taskId)?.title)
        assertTrue(courses.observeCourses().first().any { it.id == courseId })
        courses.delete(courseId)
    }

    @Test
    fun reminderShowsNotificationAndSchedulesAlarm() {
        val platform = AndroidReminderPlatform(context)
        val task = ReminderTask("uji-${System.nanoTime()}", "Laporan uji", "Kalkulus", System.currentTimeMillis() + 3_600_000, false)
        platform.notify(listOf(Reminder(task, ReminderKind.HOUR_BEFORE)))
        val manager = context.getSystemService(NotificationManager::class.java)
        val shown = manager.activeNotifications.any { it.id == task.id.hashCode() }
        assertTrue("notifikasi pengingat tampil", shown)
        manager.cancel(task.id.hashCode())

        platform.scheduleNext(System.currentTimeMillis() + 3_600_000)
        assertNotNull(alarmIntent())
        platform.scheduleNext(null)
        assertNull(alarmIntent())
    }

    @Test
    fun backgroundSyncWorkerSucceedsWhenSignedOut() = runBlocking {
        val worker = TestListenableWorkerBuilder<BackgroundSyncWorker>(context).build()
        assertEquals(ListenableWorker.Result.success(), worker.doWork())
    }

    private fun alarmIntent(): PendingIntent? = PendingIntent.getBroadcast(
        context,
        0,
        Intent(context, ReminderAlarmReceiver::class.java),
        PendingIntent.FLAG_NO_CREATE or PendingIntent.FLAG_IMMUTABLE,
    )
}
