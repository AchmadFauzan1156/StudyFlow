# Aturan R8 untuk build rilis. Room, kotlinx.serialization, Koin, dan Compose sudah membawa consumer rules sendiri.

# SQLite bundled dipanggil dari kode native lewat JNI: nama kelas dan methodnya harus tetap.
-keep class androidx.sqlite.driver.bundled.** { *; }

# Ktor merujuk kelas JVM yang tidak ada di Android (deteksi debugger, logging SLF4J).
-dontwarn java.lang.management.**
-dontwarn org.slf4j.**

# Pesan galat dan stack trace tetap terbaca saat melapor bug.
-keepattributes SourceFile,LineNumberTable
-renamesourcefileattribute SourceFile
