package org.optigate.app.core

import java.io.IOException
import org.json.JSONException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class InPartsTest {

    private val taken = mutableListOf<Int>()

    private val sizes = mutableListOf<Int>()

    private val failures = mutableListOf<Exception>()

    /** A box that takes parts `answer` has nothing against. */
    private fun parts(most: Int = 100, answer: (List<Int>) -> Unit = {}): InParts<Int> =
        InParts(
            most,
            { part ->
                sizes.add(part.size)
                answer(part)
                taken.addAll(part)
            },
            { failures.add(it) },
        )

    private fun refusal(status: Int) = BoxError(status, "validation.invalid", "no")

    @Test
    fun aLongListGoesInPartsInOrder() {
        parts().send((1..250).toList())

        assertEquals(listOf(100, 100, 50), sizes)
        assertEquals((1..250).toList(), taken)
    }

    @Test
    fun nothingToSendAsksNothing() {
        parts().send(emptyList())

        assertTrue(sizes.isEmpty())
    }

    @Test
    fun oneBadItemStopsNoneOfTheOthers() {
        parts { if (BAD in it) throw refusal(400) }.send((1..250).toList())

        assertEquals((1..250).toList() - BAD, taken)
        assertEquals(1, failures.size)
    }

    @Test
    fun aPartTheBoxCantTakeNowIsntAskedForAgain() {
        parts(most = 10) { if (BAD in it) throw refusal(500) }.send((1..50).toList())

        assertEquals(5, sizes.size)
        assertEquals((1..50).toList() - (41..50).toSet(), taken)
    }

    @Test
    fun anAnswerThatCantBeReadStopsNoneOfTheOthers() {
        parts(most = 10) { if (1 in it) throw JSONException("no") }.send((1..30).toList())

        assertEquals((11..30).toList(), taken)
    }

    @Test
    fun withoutAConnectionItStops() {
        assertThrows(IOException::class.java) { parts(most = 10) { throw IOException("offline") }.send((1..30).toList()) }

        assertEquals(1, sizes.size)
    }

    private companion object {
        const val BAD = 42
    }
}
