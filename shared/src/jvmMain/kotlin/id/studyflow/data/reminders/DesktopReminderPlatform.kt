package id.studyflow.data.reminders

import id.studyflow.domain.Reminder
import id.studyflow.domain.reminderText
import java.awt.GraphicsEnvironment
import java.awt.SystemTray
import java.awt.TrayIcon
import java.awt.image.BufferedImage

/**
 * Notifikasi desktop lewat system tray (Windows: toast). Hanya saat aplikasi terbuka; ReminderService
 * memeriksa tiap menit, jadi tidak ada penjadwal terpisah.
 */
class DesktopReminderPlatform : ReminderPlatform {
    private val trayIcon: TrayIcon? by lazy {
        if (GraphicsEnvironment.isHeadless() || !SystemTray.isSupported()) return@lazy null
        runCatching {
            val size = SystemTray.getSystemTray().trayIconSize
            val image = BufferedImage(size.width.coerceAtLeast(16), size.height.coerceAtLeast(16), BufferedImage.TYPE_INT_ARGB)
            val g = image.createGraphics()
            g.color = java.awt.Color(0x0F, 0x76, 0x6E) // warna primer merek
            g.fillOval(0, 0, image.width - 1, image.height - 1)
            g.dispose()
            TrayIcon(image, "StudyFlow").apply {
                isImageAutoSize = true
                SystemTray.getSystemTray().add(this)
            }
        }.getOrNull()
    }

    override fun notify(reminders: List<Reminder>) {
        val icon = trayIcon ?: return
        reminders.forEach { reminder ->
            val (title, body) = reminderText(reminder)
            icon.displayMessage(title, body, TrayIcon.MessageType.INFO)
        }
    }

    override fun scheduleNext(atMillis: Long?) = Unit
}
