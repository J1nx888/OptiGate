package org.optigate.app.core

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** Finding new photos and videos (internal #534, the internal design notes 4.2, 4.6), metadata only. */
class MediaFindingTest {

    private val nowMs = 1_800_000_000_000L

    private fun row(id: Long, sizeBytes: Long = PHOTO_BYTES, pending: Boolean = false, generation: Long = id) =
        MediaRow(IMAGES, id, "photo$id.jpg", sizeBytes, pending, trashed = false, "image/jpeg", "DCIM/Camera/", "", generation)

    private fun hidden(path: String, sizeBytes: Long = PHOTO_BYTES, modifiedMs: Long = nowMs, settled: Boolean = false) =
        HiddenFile(path, sizeBytes, modifiedMs, "image/jpeg", settled)

    private fun seenOnce(vararg files: HiddenFile) = files.associateBy { it.path }

    private fun gone(name: String, sizeBytes: Long = PHOTO_BYTES, goneMs: Long = nowMs) =
        FoundItem("images:9", FoundItem.Source.INDEX, FOUND_MS, name, sizeBytes, "image/jpeg", "DCIM/Camera/", "", goneMs = goneMs)

    private fun nothingTracked(generation: Long = 0) = IndexReconciliation(emptySet(), emptySet(), generation)

    @Test
    fun aFinishedNewRowIsFound() {
        val outcome = nothingTracked().of(listOf(row(1)), present = emptySet(), nowMs)

        assertEquals(listOf("images:1"), outcome.found.map { it.key })
        assertEquals(nowMs, outcome.found.single().foundMs)
        assertEquals(FoundItem.Source.INDEX, outcome.found.single().source)
        assertTrue(outcome.found.single().checks.isEmpty())
    }

    @Test
    fun aRowStillBeingWrittenWaitsAsPending() {
        val outcome = nothingTracked().of(listOf(row(1, pending = true, sizeBytes = 0)), emptySet(), nowMs)

        assertTrue(outcome.found.isEmpty())
        assertEquals(setOf("images:1"), outcome.pending)
    }

    @Test
    fun pendingClearedBeforeTheSizeIsSetStillWaits() {
        val outcome = nothingTracked().of(listOf(row(1, pending = false, sizeBytes = 0)), emptySet(), nowMs)

        assertTrue(outcome.found.isEmpty())
        assertEquals(setOf("images:1"), outcome.pending)
    }

    @Test
    fun aPendingRowThatFinishedIsFound() {
        val ledger = IndexReconciliation(emptySet(), setOf("images:1"), generation = 1)

        val outcome = ledger.of(listOf(row(1, generation = 2)), present = setOf("images:1"), nowMs)

        assertEquals(listOf("images:1"), outcome.found.map { it.key })
        assertTrue(outcome.pending.isEmpty())
    }

    @Test
    fun aPendingRowThatVanishedGoesQuietly() {
        val ledger = IndexReconciliation(emptySet(), setOf("images:1"), generation = 1)

        val outcome = ledger.of(emptyList(), present = emptySet(), nowMs)

        assertTrue(outcome.pending.isEmpty())
        assertTrue(outcome.gone.isEmpty())
    }

    @Test
    fun aPendingRowNotChangedSinceStaysPending() {
        val ledger = IndexReconciliation(emptySet(), setOf("images:1"), generation = 1)

        val outcome = ledger.of(emptyList(), present = setOf("images:1"), nowMs)

        assertEquals(setOf("images:1"), outcome.pending)
    }

    @Test
    fun aFoundRowThatVanishedIsGoneAndHeld() {
        val ledger = IndexReconciliation(setOf("images:1", "images:2"), emptySet(), generation = 2)

        val outcome = ledger.of(emptyList(), present = setOf("images:2"), nowMs)

        assertEquals(setOf("images:1"), outcome.gone)
    }

    @Test
    fun aFoundRowChangedAgainIsNotFoundTwice() {
        val ledger = IndexReconciliation(setOf("images:1"), emptySet(), generation = 1)

        val outcome = ledger.of(listOf(row(1, generation = 3)), present = setOf("images:1"), nowMs)

        assertTrue(outcome.found.isEmpty())
        assertEquals(3, outcome.generation)
    }

    @Test
    fun theGenerationNeverGoesBack() {
        val outcome = nothingTracked(generation = 9).of(emptyList(), emptySet(), nowMs)

        assertEquals(9, outcome.generation)
    }

    @Test
    fun aNewHiddenFileWaitsForASecondLook() {
        val file = hidden("WhatsApp/Media/.Statuses/a.jpg")

        val outcome = HiddenReconciliation(emptyMap(), emptySet(), emptyList()).of(listOf(file), nowMs)

        assertTrue(outcome.found.isEmpty())
        assertFalse(outcome.known.single().settled)
    }

    @Test
    fun aHiddenFileUnchangedOnTheSecondLookIsFound() {
        val file = hidden("WhatsApp/Media/.Statuses/a.jpg")

        val outcome = HiddenReconciliation(seenOnce(file), emptySet(), emptyList()).of(listOf(file), nowMs)

        assertEquals(listOf("hidden:WhatsApp/Media/.Statuses/a.jpg"), outcome.found.map { it.key })
        assertEquals("WhatsApp/Media/.Statuses", outcome.found.single().folder)
        assertEquals("a.jpg", outcome.found.single().name)
        assertEquals(FoundItem.Source.HIDDEN, outcome.found.single().source)
        assertTrue(outcome.known.single().settled)
    }

    @Test
    fun aHiddenFilePassingThroughIsNeverFoundOrMissed() {
        val brief = hidden("Android/.Trash/tmp/a.jpg")

        val outcome = HiddenReconciliation(seenOnce(brief), emptySet(), emptyList()).of(emptyList(), nowMs)

        assertTrue(outcome.found.isEmpty())
        assertTrue(outcome.vanished.isEmpty())
    }

    @Test
    fun aHiddenFileStillGrowingWaits() {
        val before = hidden("Hidden/a.mp4", sizeBytes = PHOTO_BYTES)
        val after = hidden("Hidden/a.mp4", sizeBytes = PHOTO_BYTES * 2, modifiedMs = nowMs + 1)

        val outcome = HiddenReconciliation(seenOnce(before), emptySet(), emptyList()).of(listOf(after), nowMs)

        assertTrue(outcome.found.isEmpty())
    }

    @Test
    fun aSettledHiddenFileIsNotFoundAgain() {
        val file = hidden("Hidden/a.jpg", settled = true)

        val outcome = HiddenReconciliation(seenOnce(file), emptySet(), emptyList()).of(listOf(file), nowMs)

        assertTrue(outcome.found.isEmpty())
    }

    @Test
    fun aSettledHiddenFileWrittenOverIsFoundOnceItSettlesAgain() {
        val before = hidden("Hidden/a.jpg", settled = true)
        val after = hidden("Hidden/a.jpg", sizeBytes = PHOTO_BYTES * 2, modifiedMs = nowMs + 1)

        val changed = HiddenReconciliation(seenOnce(before), emptySet(), emptyList()).of(listOf(after), nowMs)
        val settled = HiddenReconciliation(seenOnce(changed.known.single()), emptySet(), emptyList()).of(listOf(after), nowMs)

        assertTrue(changed.found.isEmpty())
        assertEquals(1, settled.found.size)
    }

    @Test
    fun anEmptyHiddenFileIsNotFoundYet() {
        val file = hidden("Hidden/a.jpg", sizeBytes = 0)

        assertTrue(HiddenReconciliation(seenOnce(file), emptySet(), emptyList()).of(listOf(file), nowMs).found.isEmpty())
    }

    @Test
    fun aFoundHiddenFileThatVanishedWasDeletedBeforeItsCheck() {
        val outcome = HiddenReconciliation(emptyMap(), setOf("hidden:Hidden/a.jpg"), emptyList()).of(emptyList(), nowMs)

        assertEquals(setOf("hidden:Hidden/a.jpg"), outcome.vanished)
    }

    @Test
    fun aPhotoFoundAgainInTheRecycleBinIsStillToCheck() {
        val inBin = hidden("Android/.Trash/gallery/DCIM/Camera/.!%#@$/photo9.jpg")

        val outcome = HiddenReconciliation(seenOnce(inBin), emptySet(), listOf(gone("photo9.jpg"))).of(listOf(inBin), nowMs)

        assertEquals(setOf("images:9"), outcome.moved)
        val item = outcome.found.single()
        assertEquals(inBin.key, item.key)
        assertEquals(FOUND_MS, item.foundMs)
        assertEquals(null, item.goneMs)
    }

    @Test
    fun anotherFileWithTheSameNameIsNotTheGonePhoto() {
        val other = hidden("Chat/.Media/photo9.jpg", sizeBytes = PHOTO_BYTES * 3)

        val outcome = HiddenReconciliation(seenOnce(other), emptySet(), listOf(gone("photo9.jpg"))).of(listOf(other), nowMs)

        assertTrue(outcome.moved.isEmpty())
        assertEquals(nowMs, outcome.found.single().foundMs)
    }

    @Test
    fun aGoneItemCountsAsDeletedOnlyAfterItsHold() {
        val hold = GoneHold(holdMs = HOLD_MS)
        val item = gone("photo9.jpg", goneMs = nowMs)

        assertTrue(hold.expired(listOf(item), nowMs + HOLD_MS - 1).isEmpty())
        assertEquals(setOf("images:9"), hold.expired(listOf(item), nowMs + HOLD_MS))
    }

    @Test
    fun theBacklogGoesInTheHeartbeat() {
        val json = JSONObject()

        SafetyReport(SafetyReport.State.WAITING, emptySet(), SafetyBacklog(2, nowMs, 1, checked = 5)).addTo(json)

        assertEquals(2, json.getInt("safety_waiting"))
        assertEquals(nowMs, json.getLong("safety_oldest_found_ms"))
        assertEquals(1, json.getInt("safety_vanished"))
        assertEquals(5, json.getInt("safety_checked"))
    }

    @Test
    fun onlyPhotosTheModelsLookedAtCountAsChecked() {
        assertEquals(
            setOf(CheckOutcome.CLEAN, CheckOutcome.SEXUAL, CheckOutcome.OTHER, CheckOutcome.AGAIN),
            CheckOutcome.entries.filter { it.checked }.toSet(),
        )
        assertEquals(CheckOutcome.SEXUAL, CheckOutcome.of(Verdict.SexualPath(TextRecord("nudity", 1, "index", "IMG_1.jpg", "", "image/jpeg", 1, 1, 1, "ab", "STANDARD"))))
        assertThrows(IllegalArgumentException::class.java) { SafetyBacklog(0, null, 0, checked = -1) }
    }

    @Test
    fun nothingWaitingHasNoOldest() {
        val json = JSONObject()

        SafetyBacklog(0, null, 0).addTo(json)

        assertTrue(json.isNull("safety_oldest_found_ms"))
    }

    @Test
    fun beforeTheFirstUnlockThereIsNoBacklog() {
        val json = JSONObject()

        SafetyReport.of(MediaAccessState(granted = true, readable = true, allFiles = true)).addTo(json)

        assertFalse(json.has("safety_waiting"))
    }

    @Test
    fun theOldestWaitingItemGoesWithAWaitingCount() {
        assertThrows(IllegalArgumentException::class.java) { SafetyBacklog(0, nowMs, 0) }
        assertThrows(IllegalArgumentException::class.java) { SafetyBacklog(1, null, 0) }
    }

    private companion object {
        const val IMAGES = "images"
        const val PHOTO_BYTES = 2_048L
        const val FOUND_MS = 1_799_000_000_000L
        const val HOLD_MS = 60_000L
    }
}
