package id.studyflow.domain

/** Kapan pengingat dikirim relatif terhadap deadline. */
enum class ReminderKind(val leadMillis: Long, val label: String) {
    DAY_BEFORE(24 * 60 * 60_000L, "24 jam lagi"),
    HOUR_BEFORE(60 * 60_000L, "1 jam lagi"),
}

data class ReminderTask(val id: String, val title: String, val courseName: String, val dueAt: Long, val done: Boolean)

data class Reminder(val task: ReminderTask, val kind: ReminderKind) {
    val fireAt: Long get() = task.dueAt - kind.leadMillis
}

/**
 * Pengingat yang waktunya jatuh di (sinceMillis, nowMillis] untuk tugas yang belum selesai dan belum lewat.
 * Jika dua pengingat satu tugas jatuh di jendela yang sama (mis. perangkat lama mati), hanya yang paling
 * mendesak yang dikirim.
 */
fun dueReminders(tasks: List<ReminderTask>, sinceMillis: Long, nowMillis: Long): List<Reminder> =
    tasks.filter { !it.done && it.dueAt > nowMillis }.mapNotNull { task ->
        ReminderKind.entries
            .map { Reminder(task, it) }
            .filter { it.fireAt in (sinceMillis + 1)..nowMillis }
            .minByOrNull { it.kind.leadMillis }
    }.sortedBy { it.task.dueAt }

/** Waktu pengingat berikutnya setelah [nowMillis], atau null jika tidak ada. */
fun nextReminderAt(tasks: List<ReminderTask>, nowMillis: Long): Long? = tasks.asSequence()
    .filter { !it.done && it.dueAt > nowMillis }
    .flatMap { task -> ReminderKind.entries.asSequence().map { task.dueAt - it.leadMillis } }
    .filter { it > nowMillis }
    .minOrNull()

fun reminderText(reminder: Reminder): Pair<String, String> {
    val title = "Tenggat ${reminder.kind.label}: ${reminder.task.title}"
    return title to reminder.task.courseName
}
