package org.optigate.app.core

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** The USB debugging window (internal #549): at most an hour from when the phone hears of it, and never opened twice. */
class DebugWindowTest {

    private val nowMs = 1_763_900_000_000L

    private val minuteMs = 60 * 1000L

    private val hourMs = 60 * minuteMs

    private val policy = JSONObject("""{"version": 1, "remove": false}""")

    @Test
    fun theBoxsEndIsKeptWhenItIsWithinTheHour() {
        val window = checkNotNull(DebugWindow.next(null, nowMs + hourMs / 2, nowMs))

        assertEquals(nowMs + hourMs / 2, window.endMs)
    }

    @Test
    fun aLaterEndFromTheBoxIsCutToAnHour() {
        val window = checkNotNull(DebugWindow.next(null, nowMs + 24 * hourMs, nowMs))

        assertEquals(nowMs + hourMs, window.endMs)
    }

    @Test
    fun itIsOpenUntilItsEndAndLockedFromThen() {
        val window = checkNotNull(DebugWindow.next(null, nowMs + hourMs, nowMs))

        assertTrue(window.openAt(nowMs + hourMs - 1))
        assertFalse(window.openAt(nowMs + hourMs))
    }

    @Test
    fun theSameEndHeardLaterKeepsThePinnedWindow() {
        val boxEndMs = nowMs + 24 * hourMs
        val first = DebugWindow.next(null, boxEndMs, nowMs)

        val later = DebugWindow.next(first, boxEndMs, nowMs + 30 * minuteMs)

        assertSame(first, later)
    }

    @Test
    fun anEndedWindowIsNotOpenedAgainWhileTheBoxSendsTheSameEnd() {
        // The box's clock runs 2 minutes ahead of the phone's.
        val boxEndMs = nowMs + hourMs + 2 * minuteMs
        val first = checkNotNull(DebugWindow.next(null, boxEndMs, nowMs))
        val afterEnd = nowMs + hourMs + minuteMs

        val later = checkNotNull(DebugWindow.next(first, boxEndMs, afterEnd))

        assertFalse(later.openAt(afterEnd))
    }

    @Test
    fun aNewEndFromTheBoxIsANewWindow() {
        val first = DebugWindow.next(null, nowMs + hourMs, nowMs)

        val again = DebugWindow.next(first, nowMs + 2 * hourMs, nowMs + hourMs)

        assertNotNull(again)
        assertTrue(checkNotNull(again).openAt(nowMs + hourMs))
    }

    @Test
    fun noEndFromTheBoxForgetsTheWindow() {
        val first = DebugWindow.next(null, nowMs + hourMs, nowMs)

        assertNull(DebugWindow.next(first, null, nowMs + minuteMs))
    }

    @Test
    fun anEndAlreadyPastOpensNothing() {
        assertNull(DebugWindow.next(null, nowMs - 1, nowMs))
    }

    @Test
    fun aWindowCantEndAfterTheBoxsEnd() {
        assertThrows(IllegalArgumentException::class.java) {
            DebugWindow(nowMs, nowMs + 1)
        }
    }

    @Test
    fun anOlderBoxsPolicyKeepsDebuggingLocked() {
        assertNull(BoxPolicy.from(policy).debuggingUntilMs)
        assertNull(BoxPolicy.from(JSONObject(policy.toString()).put("debugging_until_ms", JSONObject.NULL)).debuggingUntilMs)
    }

    @Test
    fun readsTheWindowsEnd() {
        val until = BoxPolicy.from(JSONObject(policy.toString()).put("debugging_until_ms", nowMs)).debuggingUntilMs

        assertEquals(nowMs, until)
    }
}
