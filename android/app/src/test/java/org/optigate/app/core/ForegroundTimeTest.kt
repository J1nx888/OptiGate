package org.optigate.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

/** Counting the time apps are open from usage events. */
class ForegroundTimeTest {

    private val game = "com.example.game"
    private val chat = "com.example.chat"

    private val window = ForegroundTime(START, END)

    private fun opened(app: String, at: Long, screen: String = MAIN) =
        ForegroundTime.Event(ForegroundTime.Event.Kind.OPENED, app, screen, at)

    private fun closed(app: String, at: Long, screen: String = MAIN) =
        ForegroundTime.Event(ForegroundTime.Event.Kind.CLOSED, app, screen, at)

    private fun screenOff(at: Long) = ForegroundTime.Event(ForegroundTime.Event.Kind.SCREEN_OFF, "android", "", at)

    @Test
    fun countsFromOpenToClose() {
        assertEquals(mapOf(game to 300L), window.of(listOf(opened(game, 1_000), closed(game, 1_300))))
    }

    @Test
    fun movingBetweenScreensOfOneAppKeepsItOpen() {
        val events = listOf(
            opened(game, 1_000),
            opened(game, 1_100, OTHER),
            closed(game, 1_101),
            closed(game, 1_400, OTHER),
        )

        assertEquals(mapOf(game to 400L), window.of(events))
    }

    @Test
    fun theScreenGoingOffClosesEveryApp() {
        val events = listOf(opened(game, 1_000), screenOff(1_200), closed(game, 1_900))

        assertEquals(mapOf(game to 200L), window.of(events))
    }

    @Test
    fun anAppStillOpenCountsUntilTheEnd() {
        assertEquals(mapOf(chat to END - 4_000), window.of(listOf(opened(chat, 4_000))))
    }

    @Test
    fun timeBeforeTheStartIsCutOff() {
        val events = listOf(opened(game, START - 500), closed(game, START + 100))

        assertEquals(mapOf(game to 100L), window.of(events))
    }

    @Test
    fun closingWithoutOpeningCountsNothing() {
        assertEquals(emptyMap<String, Long>(), window.of(listOf(closed(game, 1_500))))
    }

    @Test
    fun refusesAWindowEndingBeforeItStarts() {
        assertThrows(IllegalArgumentException::class.java) { ForegroundTime(END, START) }
    }

    private companion object {
        const val START = 500L
        const val END = 10_000L
        const val MAIN = "Main"
        const val OTHER = "Other"
    }
}
