package id.studyflow.domain

/** Asal potongan teks dalam perbandingan versi server dengan versi di perangkat. */
enum class DiffKind { SAME, SERVER_ONLY, LOCAL_ONLY }

data class DiffSegment(val kind: DiffKind, val text: String)

private val TOKEN = Regex("""\s+|[^\s]+""")

/**
 * Diff per kata (spasi dan baris baru ikut sebagai token) dari [server] ke [local], untuk dialog konflik.
 * Awalan dan akhiran yang sama dipangkas dulu; bagian tengah dibandingkan dengan LCS. Mengembalikan null bila
 * bagian yang berbeda terlalu panjang ([maxTokens] per sisi), agar tabel LCS tetap kecil di perangkat.
 * Pada titik perubahan, potongan server ditulis sebelum potongan lokal.
 */
fun wordDiff(server: String, local: String, maxTokens: Int = 1500): List<DiffSegment>? {
    val a = TOKEN.findAll(server).map { it.value }.toList()
    val b = TOKEN.findAll(local).map { it.value }.toList()
    var prefix = 0
    while (prefix < a.size && prefix < b.size && a[prefix] == b[prefix]) prefix++
    var suffix = 0
    while (suffix < a.size - prefix && suffix < b.size - prefix && a[a.size - 1 - suffix] == b[b.size - 1 - suffix]) suffix++
    val midA = a.subList(prefix, a.size - suffix)
    val midB = b.subList(prefix, b.size - suffix)
    if (midA.size > maxTokens || midB.size > maxTokens) return null

    val out = mutableListOf<DiffSegment>()
    fun emit(kind: DiffKind, token: String) {
        val last = out.lastOrNull()
        if (last != null && last.kind == kind) out[out.size - 1] = last.copy(text = last.text + token) else out += DiffSegment(kind, token)
    }

    a.subList(0, prefix).forEach { emit(DiffKind.SAME, it) }
    // lcs[i][j] = panjang LCS midA[i..] dan midB[j..], disimpan rata dalam satu array.
    val cols = midB.size + 1
    val lcs = IntArray((midA.size + 1) * cols)
    for (i in midA.size - 1 downTo 0) {
        for (j in midB.size - 1 downTo 0) {
            lcs[i * cols + j] = if (midA[i] == midB[j]) {
                lcs[(i + 1) * cols + j + 1] + 1
            } else {
                maxOf(lcs[(i + 1) * cols + j], lcs[i * cols + j + 1])
            }
        }
    }
    var i = 0
    var j = 0
    while (i < midA.size || j < midB.size) {
        when {
            i < midA.size && j < midB.size && midA[i] == midB[j] -> {
                emit(DiffKind.SAME, midA[i])
                i++
                j++
            }
            j >= midB.size || (i < midA.size && lcs[(i + 1) * cols + j] >= lcs[i * cols + j + 1]) -> emit(DiffKind.SERVER_ONLY, midA[i++])
            else -> emit(DiffKind.LOCAL_ONLY, midB[j++])
        }
    }
    a.subList(a.size - suffix, a.size).forEach { emit(DiffKind.SAME, it) }
    return out
}
