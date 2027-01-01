package org.optigate.app.core

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** The alerts the phone sends (internal #534 slice 2e, design note 7.1): text and numbers only. */
class PhoneAlertTest {

    private val record = TextRecord(
        category = "nudity", foundMs = 1_795_800_000_000, source = "index", name = "IMG_20261128_093012.jpg", folder = "DCIM/Camera/",
        mimeType = "image/jpeg", sizeBytes = 2_048, width = 4_000, height = 3_000, contentHash = "a".repeat(64),
        level = "STANDARD",
    )

    private fun keys(json: JSONObject): Set<String> = json.keys().asSequence().toSet()

    @Test
    fun aSexualPathAlertCarriesItsTextRecordAndNothingElse() {
        val json = checkNotNull(PhoneAlert.of(Verdict.SexualPath(record), "a-1")).toJson()

        assertEquals("sexual_path", json.getString("kind"))
        assertEquals("nudity", json.getString("category"))
        assertEquals(
            setOf("source", "name", "folder", "mime_type", "size_bytes", "width", "height", "content_hash", "level"),
            keys(json.getJSONObject("record")),
        )
        assertEquals("IMG_20261128_093012.jpg", json.getJSONObject("record").getString("name"))
        assertTrue(json.getJSONObject("record").keys().asSequence().all { json.getJSONObject("record").get(it) !is JSONObject })
    }

    @Test
    fun anOtherPathAlertNamesItsCategory() {
        val json = checkNotNull(PhoneAlert.of(Verdict.OtherFlag(record.copy(category = "weapons", categories = listOf("weapons")), MediaRef("images:42")), "a-2")).toJson()

        assertEquals("other_flag", json.getString("kind"))
        assertEquals("weapons", json.getString("category"))
        assertTrue("the ledger key isn't sent", "images:42" !in json.toString())
    }

    @Test
    fun aCleanPhotoRaisesNone() {
        assertNull(PhoneAlert.of(Verdict.Clean, "a-3"))
    }

    @Test
    fun aDeletionSaysOnlyWhereAndWhen() {
        val json = PhoneAlert.deleted("d-1", "index", "IMG_1.jpg", "DCIM/Camera/", 2_048, 1_000, 2_000).toJson()

        assertTrue(json.isNull("category"))
        assertEquals(setOf("source", "name", "folder", "size_bytes", "vanished_ms"), keys(json.getJSONObject("record")))
    }

    @Test
    fun anAlertReadsBackFromTheOutbox() {
        val alert = checkNotNull(PhoneAlert.of(Verdict.SexualPath(record), "a-1"))

        assertEquals(alert.toJson().toString(), PhoneAlert.fromJson(JSONObject(alert.toJson().toString())).toJson().toString())
    }

    @Test
    fun aBatchIsOneToFiftyAndTheAnswerNamesWhatTheBoxHolds() {
        val alert = PhoneAlert.deleted("d-1", "index", "IMG_1.jpg", "", 1, 1, 2)

        assertThrows(IllegalArgumentException::class.java) { PhoneAlert.body(emptyList()) }
        assertThrows(IllegalArgumentException::class.java) { PhoneAlert.body(List(PhoneAlert.MAX_PER_REQUEST + 1) { alert }) }
        assertEquals(setOf("d-1"), PhoneAlert.received(JSONObject("""{"received": ["d-1"]}""")))
    }

    @Test
    fun wordsTravelWithWhatTheyWereFlaggedFor() {
        val words = PictureWords("one\ntwo", listOf("two"), setOf("bullying"))
        val flagged = record.copy(category = "bullying", categories = listOf("bullying", "drugs"), flaggedBy = FlaggedBy.WORDS, words = words)
        val sent = checkNotNull(PhoneAlert.of(Verdict.OtherFlag(flagged, MediaRef("images:42")), "a-5")).toJson().getJSONObject("record")

        assertEquals("one\ntwo", sent.getString("words"))
        assertEquals("two", sent.getJSONArray("flagged_lines").getString(0))
        assertEquals("drugs", sent.getJSONArray("categories").getString(1))
        assertEquals("words", sent.getString("flagged_by"))
    }

    @Test
    fun aBatchIsNoLargerThanTheBoxReads() {
        val long = record.copy(words = PictureWords("\u0001".repeat(PictureWords.MAX_TEXT), emptyList(), emptySet()))
        val alerts = List(PhoneAlert.MAX_PER_REQUEST) { checkNotNull(PhoneAlert.of(Verdict.SexualPath(long), "a-$it")) }
        val batch = PhoneAlert.fitting(alerts + alerts)

        assertTrue(batch.size in 1..PhoneAlert.MAX_PER_REQUEST)
        assertTrue(PhoneAlert.body(batch).size <= BOX_BYTES)
        assertEquals(PhoneAlert.MAX_PER_REQUEST, PhoneAlert.fitting(List(99) { PhoneAlert.expired("e-$it", 1) }).size)
        assertTrue(PhoneAlert.fitting(emptyList()).isEmpty())
    }

    @Test
    fun theLargestAlertFitsABatch() {
        val line = "\u0001".repeat(PictureWords.MAX_LINE)
        val most = PictureWords("\u0001".repeat(PictureWords.MAX_TEXT), List(PictureWords.MAX_FLAGGED) { line }, setOf("bullying"))
        val alert = checkNotNull(PhoneAlert.of(Verdict.SexualPath(record.copy(words = most)), "a-6"))

        assertEquals(1, PhoneAlert.fitting(listOf(alert)).size)
    }

    @Test
    fun aLongPathIsCutToWhatTheBoxTakes() {
        val long = "x".repeat(PhoneAlert.MAX_FIELD + 1)
        val deleted = PhoneAlert.deleted("d-1", "hidden", long, long, 1, 1, 2)
        val flagged = checkNotNull(PhoneAlert.of(Verdict.SexualPath(record.copy(name = long, folder = long, mimeType = long)), "a-1"))

        assertEquals(List(2) { PhoneAlert.MAX_FIELD }, lengths(deleted, "name", "folder"))
        assertEquals(List(3) { PhoneAlert.MAX_FIELD }, lengths(flagged, "name", "folder", "mime_type"))
    }

    @Test
    fun aLongPathKeptByAnOlderVersionGoesOutCut() {
        val kept = PhoneAlert.deleted("d-1", "hidden", "a.jpg", "Pictures", 1, 1, 2).toJson()
        kept.getJSONObject("record").put("folder", "x".repeat(PhoneAlert.MAX_FIELD + 1))

        assertEquals(listOf("a.jpg".length, PhoneAlert.MAX_FIELD), lengths(PhoneAlert.fromJson(kept), "name", "folder"))
    }

    private fun lengths(alert: PhoneAlert, vararg fields: String): List<Int> =
        fields.map { alert.toJson().getJSONObject("record").getString(it).length }

    @Test
    fun anIdIsAShortWord() {
        assertThrows(IllegalArgumentException::class.java) { PhoneAlert.deleted("images:42", "index", "IMG_1.jpg", "", 1, 1, 2) }
    }

    private companion object {
        const val BOX_BYTES = 256 * 1024
    }
}
