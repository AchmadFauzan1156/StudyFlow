package id.studyflow.android

import android.app.Application
import id.studyflow.data.reminders.ReminderPlatform
import id.studyflow.di.androidPlatformModule
import id.studyflow.di.initKoin
import org.koin.android.ext.koin.androidContext
import org.koin.dsl.module

class StudyFlowApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        initKoin(androidPlatformModule(this)) {
            androidContext(this@StudyFlowApplication)
            modules(module { single<ReminderPlatform> { AndroidReminderPlatform(this@StudyFlowApplication) } })
        }
        BackgroundSyncWorker.schedule(this)
    }
}
