import java.util.Properties

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.compose.multiplatform)
    alias(libs.plugins.compose.compiler)
}

// Tanda tangan release dibaca dari keystore.properties (tidak di-commit) atau environment variable CI.
val keystoreProps = Properties().apply {
    rootProject.file("keystore.properties").takeIf { it.exists() }?.inputStream()?.use { load(it) }
}

fun signingValue(key: String, env: String): String? = providers.environmentVariable(env).orNull ?: keystoreProps.getProperty(key)

android {
    namespace = "id.studyflow.android"
    compileSdk = libs.versions.android.compileSdk.get().toInt()

    defaultConfig {
        applicationId = "id.studyflow"
        minSdk = libs.versions.android.minSdk.get().toInt()
        targetSdk = libs.versions.android.targetSdk.get().toInt()
        // Naikkan setiap rilis agar APK baru bisa dipasang menimpa versi lama.
        versionCode = 4
        versionName = providers.gradleProperty("studyflow.version").get()
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    val storeFilePath = signingValue("storeFile", "STUDYFLOW_KEYSTORE_FILE")
    signingConfigs {
        if (storeFilePath != null) {
            create("release") {
                storeFile = file(storeFilePath)
                storePassword = signingValue("storePassword", "STUDYFLOW_KEYSTORE_PASSWORD")
                keyAlias = signingValue("keyAlias", "STUDYFLOW_KEY_ALIAS")
                keyPassword = signingValue("keyPassword", "STUDYFLOW_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            // R8: buang kode dan resource yang tidak dipakai, perkecil APK. Aturan tambahan di proguard-rules.pro.
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            // Tanpa keystore, APK release tetap dibuat tetapi tidak bertanda tangan (tidak bisa dipasang).
            signingConfigs.findByName("release")?.let { signingConfig = it }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    implementation(projects.shared)
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.work.runtime)
    implementation(platform(libs.koin.bom))
    implementation(libs.koin.android)

    androidTestImplementation(libs.androidx.test.core)
    androidTestImplementation(libs.androidx.test.runner)
    androidTestImplementation(libs.androidx.test.rules)
    androidTestImplementation(libs.androidx.test.junit)
    androidTestImplementation(libs.androidx.work.testing)
    androidTestImplementation(libs.kotlinx.coroutines.test)
}
