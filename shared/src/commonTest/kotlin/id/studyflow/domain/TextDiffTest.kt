package id.studyflow.domain

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class TextDiffTest {
    private fun render(segments: List<DiffSegment>) = segments.joinToString("") {
        when (it.kind) {
            DiffKind.SAME -> it.text
            DiffKind.SERVER_ONLY -> "[-${it.text}-]"
            DiffKind.LOCAL_ONLY -> "{+${it.text}+}"
        }
    }

    @Test
    fun identicalTextIsOneSameSegment() {
        assertEquals(listOf(DiffSegment(DiffKind.SAME, "sama persis")), wordDiff("sama persis", "sama persis"))
    }

    @Test
    fun replacedWordShowsServerThenLocal() {
        val diff = wordDiff("Integral tentu dari fungsi", "Integral tak tentu dari fungsi")!!
        assertEquals("Integral {+tak +}tentu dari fungsi", render(diff))
    }

    @Test
    fun changesOnBothEndsAndAcrossLines() {
        val server = "Bab 1\nLimit fungsi\nContoh soal"
        val local = "Bab 2\nLimit fungsi\nContoh soal latihan"
        assertEquals("Bab [-1-]{+2+}\nLimit fungsi\nContoh soal{+ latihan+}", render(wordDiff(server, local)!!))
    }

    @Test
    fun emptySides() {
        assertEquals("{+baru+}", render(wordDiff("", "baru")!!))
        assertEquals("[-lama-]", render(wordDiff("lama", "")!!))
        assertEquals(emptyList(), wordDiff("", ""))
    }

    @Test
    fun reconstructsBothSides() {
        val server = "a b c d e f g"
        val local = "a x c d y f g z"
        val diff = wordDiff(server, local)!!
        assertEquals(server, diff.filter { it.kind != DiffKind.LOCAL_ONLY }.joinToString("") { it.text })
        assertEquals(local, diff.filter { it.kind != DiffKind.SERVER_ONLY }.joinToString("") { it.text })
    }

    @Test
    fun tooLongDifferenceReturnsNull() {
        val server = (1..50).joinToString(" ") { "s$it" }
        val local = (1..50).joinToString(" ") { "l$it" }
        assertNull(wordDiff(server, local, maxTokens = 20))
    }
}
