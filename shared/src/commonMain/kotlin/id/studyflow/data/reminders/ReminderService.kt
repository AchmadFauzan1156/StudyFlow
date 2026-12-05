package id.studyflow.data.reminders

import id.studyflow.data.AppClock
import id.studyflow.data.local.DatabaseManager
import id.studyflow.data.local.SettingEntity
import id.studyflow.domain.Reminder
import id.studyflow.domain.ReminderTask
import id.studyflow.domain.TaskStatus
import id.studyflow.domain.dueReminders
import id.studyflow.domain.nextReminderAt
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.flatMapLatest
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/** Kemampuan platform: menampilkan notifikasi dan membangunkan aplikasi pada waktu pengingat berikutnya. */
interface ReminderPlatform {
    fun notify(reminders: List<Reminder>)

    /** null = batalkan jadwal. Platform tanpa penjadwal (desktop) cukup mengandalkan pemeriksaan berkala. */
    fun scheduleNext(atMillis: Long?)
}

/**
 * Pengingat tenggat tugas: 24 jam dan 1 jam sebelum deadline, untuk tugas yang belum selesai.
 * Diperiksa saat aplikasi terbuka (tiap menit), dari alarm platform, dan setelah sync latar belakang.
 * Waktu pemeriksaan terakhir disimpan agar pengingat tidak terkirim dua kali.
 */
@OptIn(ExperimentalCoroutinesApi::class)
class ReminderService(
    private val databases: DatabaseManager,
    private val platform: ReminderPlatform,
    private val clock: AppClock,
    private val scope: CoroutineScope,
) {
    private val mutex = Mutex()
    private var started = false

    fun observeEnabled(): Flow<Boolean> = databases.local.settingsDao().observe(KEY_ENABLED).map { it != "false" }

    suspend fun setEnabled(enabled: Boolean) {
        databases.local.settingsDao().put(SettingEntity(KEY_ENABLED, enabled.toString()))
        if (!enabled) platform.scheduleNext(null)
    }

    private fun openTasks(): Flow<List<ReminderTask>> = databases.current
        .flatMapLatest { it.taskDao().observeOpenWithCourse() }
        .map { rows ->
            rows.map {
                ReminderTask(it.task.id, it.task.title, it.courseName, it.task.dueAt, it.task.status == TaskStatus.DONE.name)
            }
        }

    fun start() {
        if (started) return
        started = true
        // Jadwal ulang setiap kali daftar tugas, akun aktif, atau pengaturan berubah.
        scope.launch {
            combine(openTasks(), observeEnabled()) { tasks, enabled -> tasks to enabled }.collect { (tasks, enabled) ->
                platform.scheduleNext(if (enabled) nextReminderAt(tasks, clock.nowMillis()) else null)
            }
        }
        scope.launch {
            while (true) {
                runCatching { check() }
                delay(CHECK_INTERVAL_MS)
            }
        }
    }

    /** Mengirim pengingat yang jatuh tempo sejak pemeriksaan terakhir. Mengembalikan jumlah yang dikirim. */
    suspend fun check(): Int = mutex.withLock {
        val settings = databases.local.settingsDao()
        val now = clock.nowMillis()
        val since = settings.get(KEY_LAST_CHECK)?.toLongOrNull()
        settings.put(SettingEntity(KEY_LAST_CHECK, now.toString()))
        if (since == null || !observeEnabled().first()) return@withLock 0
        val tasks = openTasks().first()
        // Jendela dibatasi agar perangkat yang mati berhari-hari tidak mengirim tumpukan pengingat lama.
        val due = dueReminders(tasks, maxOf(since, now - MAX_CATCH_UP_MS), now)
        if (due.isNotEmpty()) platform.notify(due)
        platform.scheduleNext(nextReminderAt(tasks, now))
        due.size
    }

    companion object {
        const val KEY_ENABLED = "reminders_enabled"
        const val KEY_LAST_CHECK = "reminders_last_check"
        const val CHECK_INTERVAL_MS = 60_000L
        const val MAX_CATCH_UP_MS = 6 * 60 * 60_000L
    }
}
