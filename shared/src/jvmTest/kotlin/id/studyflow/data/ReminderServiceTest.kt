package id.studyflow.data

import id.studyflow.data.reminders.ReminderService
import id.studyflow.data.repository.TaskInput
import id.studyflow.domain.ReminderKind
import id.studyflow.domain.TaskStatus
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respondError
import io.ktor.http.HttpStatusCode
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals

class ReminderServiceTest {
    private val hour = 60 * 60_000L
    private val device = Device(MockEngine { respondError(HttpStatusCode.ServiceUnavailable) })
    private val platform = RecordingReminderPlatform()
    private val service = ReminderService(device.databases, platform, device.clock, CoroutineScope(Dispatchers.Unconfined))

    @AfterTest
    fun close() = device.close()

    @Test
    fun sendsEachReminderOnceAndNotBeforeFirstCheck() = runBlocking {
        val course = device.courses.create("Kalkulus", null)
        val start = device.clock.now
        val taskId = device.tasks.create(course, TaskInput("Laporan", "", start + 30 * hour, "Asia/Jakarta"))

        assertEquals(0, service.check()) // pemeriksaan pertama hanya menandai waktu
        device.clock.now = start + 7 * hour // lewat 24 jam sebelum tenggat
        assertEquals(1, service.check())
        assertEquals(ReminderKind.DAY_BEFORE, platform.notified.single().kind)
        assertEquals(start + 29 * hour, platform.scheduled.last())

        device.clock.now += hour
        assertEquals(0, service.check())

        device.tasks.setStatus(taskId, TaskStatus.DONE)
        device.clock.now = start + 29 * hour + 1
        assertEquals(0, service.check())
    }

    @Test
    fun disabledRemindersSendNothingAndCancelAlarm() = runBlocking {
        val course = device.courses.create("Kalkulus", null)
        device.tasks.create(course, TaskInput("Laporan", "", device.clock.now + 2 * hour, "Asia/Jakarta"))
        service.check()
        service.setEnabled(false)
        device.clock.now += 2 * hour - 1
        assertEquals(0, service.check())
        assertEquals(null, platform.scheduled.last())
    }
}
