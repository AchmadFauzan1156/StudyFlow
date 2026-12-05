package id.studyflow.domain

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class RemindersTest {
    private val hour = 60 * 60_000L
    private fun task(id: String, dueAt: Long, done: Boolean = false) = ReminderTask(id, "Tugas $id", "Kalkulus", dueAt, done)

    @Test
    fun firesDayAndHourRemindersInsideWindow() {
        val tasks = listOf(task("a", 100 * hour), task("b", 30 * hour))
        val atDayBefore = dueReminders(tasks, sinceMillis = 75 * hour, nowMillis = 76 * hour)
        assertEquals(listOf("a" to ReminderKind.DAY_BEFORE), atDayBefore.map { it.task.id to it.kind })
        val atHourBefore = dueReminders(tasks, sinceMillis = 28 * hour, nowMillis = 29 * hour)
        assertEquals(listOf("b" to ReminderKind.HOUR_BEFORE), atHourBefore.map { it.task.id to it.kind })
    }

    @Test
    fun skipsDoneAndPastTasksAndKeepsOnlyMostUrgentPerTask() {
        val tasks = listOf(task("done", 10 * hour, done = true), task("past", 2 * hour), task("c", 10 * hour))
        val due = dueReminders(tasks, sinceMillis = 0, nowMillis = 9 * hour + 30 * 60_000L)
        assertEquals(listOf("c" to ReminderKind.HOUR_BEFORE), due.map { it.task.id to it.kind })
    }

    @Test
    fun windowIsExclusiveAtStartSoNothingFiresTwice() {
        val tasks = listOf(task("a", 25 * hour))
        assertEquals(1, dueReminders(tasks, 0, hour).size)
        assertEquals(0, dueReminders(tasks, hour, 2 * hour).size)
    }

    @Test
    fun nextReminderIsEarliestFutureFireTime() {
        val tasks = listOf(task("a", 50 * hour), task("b", 30 * hour), task("x", 5 * hour, done = true))
        assertEquals(6 * hour, nextReminderAt(tasks, nowMillis = 0))
        assertEquals(26 * hour, nextReminderAt(tasks, nowMillis = 7 * hour))
        assertNull(nextReminderAt(tasks, nowMillis = 60 * hour))
    }
}
