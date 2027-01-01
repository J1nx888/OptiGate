package org.optigate.app.core

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Each reader's count of texts and searches (internal #535, design note 11.3), against docs/dashboard/api.md. */
class ReadCountsTest {

    private val text = TextMessage(MessageSource.SMS, Direction.IN, "Pat", "pancake", 1_000)

    private val onScreen = TextMessage(MessageSource.SCREEN, Direction.OUT, "Pat", "fiddle", 2_000)

    private val search = Search(Browser.GOOGLE_APP, SearchEngines.GOOGLE, "purple elephant", 3_000)

    private fun reported(counts: ReadCounts): Map<String, JSONObject> {
        val json = JSONObject()

        counts.addTo(json)

        val items = json.getJSONArray(ReadCounts.FIELD)

        return (0 until items.length()).map { items.getJSONObject(it) }.associateBy { it.getString("reader") }
    }

    @Test
    fun everyReaderIsReportedAtZeroBeforeItsFirst() {
        val reads = reported(ReadCounts.NONE)

        assertEquals(listOf("sms", "mms", "screen", "notification", "chrome", "google_app", "conversation"), reads.keys.toList())
        reads.values.forEach {
            assertEquals(0, it.getLong("count"))
            assertTrue(it.isNull("last_ms"))
        }
    }

    @Test
    fun eachReaderCountsItsOwnAndKeepsItsLastTime() {
        val counts = ReadCounts.NONE
            .heard(listOf(text, text, search), 10_000)
            .heard(listOf(onScreen), 20_000)

        val reads = reported(counts)

        assertEquals(2, reads.getValue("sms").getLong("count"))
        assertEquals(10_000, reads.getValue("sms").getLong("last_ms"))
        assertEquals(1, reads.getValue("google_app").getLong("count"))
        assertEquals(1, reads.getValue("screen").getLong("count"))
        assertEquals(20_000, reads.getValue("screen").getLong("last_ms"))
        assertEquals(0, reads.getValue("chrome").getLong("count"))
    }

    @Test
    fun nothingHeardChangesNothing() {
        val counts = ReadCounts.NONE.heard(listOf(text), 10_000)

        assertEquals(counts.toJson().toString(), counts.heard(emptyList(), 20_000).toJson().toString())
    }

    @Test
    fun keptCountsReadBack() {
        val counts = ReadCounts.NONE.heard(listOf(text, search), 10_000)

        val back = ReadCounts.fromText(counts.toJson().toString())

        assertEquals(counts.toJson().toString(), back.toJson().toString())
    }

    @Test
    fun whatCantBeReadStartsAgainFromZero() {
        assertEquals("{}", ReadCounts.fromText(null).toJson().toString())
        assertEquals("{}", ReadCounts.fromText("not json").toJson().toString())
        assertEquals("{}", ReadCounts.fromText("""{"sms": {"count": -1, "last_ms": 5}}""").toJson().toString())
    }

    @Test
    fun aReaderTheAppNoLongerHasIsDropped() {
        val back = ReadCounts.fromText("""{"sms": {"count": 2, "last_ms": 5}, "fax": {"count": 1, "last_ms": 5}}""")

        assertFalse(back.toJson().has("fax"))
        assertEquals(2, back.toJson().getJSONObject("sms").getLong("count"))
    }

    @Test
    fun theReadersKeysDontOverlap() {
        assertEquals(ReadCounts.READERS.size, ReadCounts.READERS.toSet().size)
    }

    @Test
    fun theyGoWithScanningOnlyWhileItIsOn() {
        val counts = ReadCounts.NONE.heard(listOf(text), 10_000)
        val on = JSONObject()
        val off = JSONObject()

        SafetyReport(SafetyReport.State.SCANNING, emptySet(), reads = counts).addTo(on)
        SafetyReport(SafetyReport.State.OFF, emptySet(), reads = counts).addTo(off)

        assertTrue(on.has(ReadCounts.FIELD))
        assertFalse(off.has(ReadCounts.FIELD))
    }

    @Test
    fun theyGoWithAnyStateWhileOn() {
        val counts = ReadCounts.NONE.heard(listOf(text), 10_000)
        val access = MediaAccessState(granted = false, readable = false, allFiles = false)

        assertEquals(counts, SafetyReport.of(access, reads = counts).reads)
    }
}
