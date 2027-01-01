package org.optigate.app.core

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import org.optigate.app.core.UpdateRefused.Reason

/** What becomes of an update the phone can't take (internal #599). */
class UpdateReportTest {

    private val kept = UpdateRoom.KEPT_FREE_BYTES

    private val mb = 1024L * 1024L

    private fun reported(refused: RefusedUpdate?, freeBytes: Long = kept): JSONObject =
        JSONObject().also { UpdateReport(refused, UpdateRoom(freeBytes)).addTo(it) }

    private fun refusal(work: () -> Unit): Reason = assertThrows(UpdateRefused::class.java) { work() }.reason

    @Test
    fun theFreeStorageDecidesHowLargeAnUpdateFits() {
        assertEquals(100L * mb, UpdateRoom(kept + 200L * mb).largest())
        assertEquals(0L, UpdateRoom(kept + 1L).largest())
        assertEquals(1L, UpdateRoom(kept + 2L).largest())
    }

    @Test
    fun aFullPhoneHasNoRoom() {
        listOf(0L, 1L, kept - 1L, kept).forEach { free ->
            assertEquals("$free", 0L, UpdateRoom(free).largest())
        }
    }

    @Test
    fun noUpdateIsLargerThanTheSanityLimit() {
        assertEquals(UpdateRoom.MAX_BYTES, UpdateRoom(Long.MAX_VALUE).largest())
        assertEquals(1024L * mb, UpdateRoom.MAX_BYTES)
    }

    @Test
    fun anUpdateTheOldLimitRefusedFits() {
        UpdateRoom(kept + 600L * mb).check(300L * mb)
    }

    @Test
    fun oneThatDoesntFitSaysWhy() {
        val room = UpdateRoom(kept + 200L * mb)

        room.check(100L * mb)

        assertEquals(Reason.NO_ROOM, refusal { room.check(100L * mb + 1L) })
        assertEquals(Reason.TOO_LARGE, refusal { room.check(UpdateRoom.MAX_BYTES + 1L) })
        assertEquals(Reason.TOO_LARGE, refusal { UpdateRoom(Long.MAX_VALUE).check(UpdateRoom.MAX_BYTES + 1L) })
        UpdateRoom(Long.MAX_VALUE).check(UpdateRoom.MAX_BYTES)
    }

    @Test
    fun theFreeStorageCantBeNegative() {
        assertThrows(IllegalArgumentException::class.java) { UpdateRoom(-1L) }
    }

    @Test
    fun theHeartbeatSaysWhichUpdateWasRefusedAndWhy() {
        val json = reported(RefusedUpdate(120L, "0.1.120", Reason.NO_ROOM), kept + 2L * mb)

        assertEquals("0.1.120", json.getString("update_refused_version"))
        assertEquals("no_room", json.getString("update_refused_reason"))
        assertEquals(mb, json.getLong("update_max_bytes"))
    }

    @Test
    fun withNoneRefusedItSaysOnlyTheRoom() {
        assertEquals(setOf("update_max_bytes"), reported(null).keys().asSequence().toSet())
    }

    @Test
    fun aNameTheBoxWouldntTakeIsSentAsItsNumber() {
        listOf("", "0.1 120", "0.1.120\n", "v".repeat(33), "0.1.120<b>").forEach { name ->
            assertEquals(name, "120", reported(RefusedUpdate(120L, name, Reason.CHANGED)).getString("update_refused_version"))
        }

        assertEquals("1.0-rc.1+7", reported(RefusedUpdate(120L, "1.0-rc.1+7", Reason.CHANGED)).getString("update_refused_version"))
    }

    @Test
    fun aRefusalIsPastOnceThatVersionOrANewerOneRuns() {
        val refused = RefusedUpdate(120L, "0.1.120", Reason.OTHER_KEY)

        assertFalse(refused.isPast(119L))
        assertTrue(refused.isPast(120L))
        assertTrue(refused.isPast(121L))
    }

    @Test
    fun aRefusedVersionIsPositive() {
        assertThrows(IllegalArgumentException::class.java) { RefusedUpdate(0L, "0", Reason.CHANGED) }
    }

    @Test
    fun theWordsAreTheOnesTheBoxKnows() {
        assertEquals(
            setOf(
                "too_large", "no_room", "changed", "unreadable", "other_app", "other_version", "other_key",
                "not_downloaded", "not_installed",
            ),
            Reason.entries.map { it.word }.toSet(),
        )
    }

    @Test
    fun aWordIsReadBack() {
        Reason.entries.forEach { assertEquals(it, Reason.of(it.word)) }

        assertNull(Reason.of("another"))
        assertNull(Reason.of(null))
    }
}
