package org.optigate.app.spike

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class MediaLedgerTest {

    private fun item(id: Long, generation: Long, collection: String = "images", pending: Boolean = false) =
        MediaItem(
            collection = collection,
            id = id,
            relativePath = "DCIM/Camera/",
            ownerPackage = "",
            mimeType = "image/jpeg",
            sizeBytes = if (pending) 0L else 1_000L,
            addedMs = 5_000L,
            generation = generation,
            trashed = false,
            pending = pending,
        )

    @Test
    fun anItemSeenPendingIsReadyOnceItIsWritten() {
        val ledger = MediaLedger.EMPTY.reconcile("v1", emptyList()).next

        val first = ledger.reconcile("v1", listOf(item(1, 10, pending = true)))

        assertEquals(listOf("images:1"), first.added.map { it.key })
        assertTrue(first.ready.isEmpty())
        assertEquals(setOf("images:1"), first.next.pending)

        val second = first.next.reconcile("v1", listOf(item(1, 11)))

        assertTrue(second.added.isEmpty())
        assertEquals(listOf("images:1"), second.ready.map { it.key })
        assertTrue(second.next.pending.isEmpty())
    }

    @Test
    fun anItemStillPendingIsNotReady() {
        val ledger = MediaLedger.EMPTY.reconcile("v1", listOf(item(1, 10, pending = true))).next

        val change = ledger.reconcile("v1", listOf(item(1, 10, pending = true)))

        assertTrue(change.ready.isEmpty())
        assertEquals(setOf("images:1"), change.next.pending)
    }

    @Test
    fun aPendingItemThatVanishesIsRemovedNotReady() {
        val ledger = MediaLedger.EMPTY.reconcile("v1", listOf(item(1, 10, pending = true))).next

        val change = ledger.reconcile("v1", emptyList())

        assertTrue(change.ready.isEmpty())
        assertEquals(setOf("images:1"), change.removed)
        assertTrue(change.next.pending.isEmpty())
    }

    @Test
    fun anItemAddedAlreadyWrittenIsNeverReadyAgain() {
        val ledger = MediaLedger.EMPTY.reconcile("v1", emptyList()).next

        val change = ledger.reconcile("v1", listOf(item(1, 10)))

        assertEquals(listOf("images:1"), change.added.map { it.key })
        assertTrue(change.ready.isEmpty())
    }

    @Test
    fun theFirstReconciliationIsTheBaseline() {
        val change = MediaLedger.EMPTY.reconcile("v1", listOf(item(1, 10), item(2, 11)))

        assertTrue(change.baseline)
        assertFalse(change.resynced)
        assertEquals(2, change.added.size)
        assertEquals(11L, change.next.generation)
    }

    @Test
    fun newAndVanishedItemsAreFound() {
        val ledger = MediaLedger.EMPTY.reconcile("v1", listOf(item(1, 10), item(2, 11))).next

        val change = ledger.reconcile("v1", listOf(item(2, 11), item(3, 12)))

        assertFalse(change.baseline)
        assertEquals(listOf("images:3"), change.added.map { it.key })
        assertEquals(setOf("images:1"), change.removed)
        assertEquals(12L, change.next.generation)
    }

    @Test
    fun theSameIdInAnotherCollectionIsAnotherItem() {
        val ledger = MediaLedger.EMPTY.reconcile("v1", listOf(item(1, 10))).next

        val change = ledger.reconcile("v1", listOf(item(1, 10), item(1, 11, "video")))

        assertEquals(listOf("video:1"), change.added.map { it.key })
    }

    @Test
    fun aNewIndexVersionIsAResync() {
        val ledger = MediaLedger.EMPTY.reconcile("v1", listOf(item(1, 10))).next

        assertTrue(ledger.reconcile("v2", listOf(item(1, 10))).resynced)
    }

    @Test
    fun anEmptyIndexKeepsTheLastGeneration() {
        val ledger = MediaLedger.EMPTY.reconcile("v1", listOf(item(1, 10))).next

        val change = ledger.reconcile("v1", emptyList())

        assertEquals(setOf("images:1"), change.removed)
        assertEquals(10L, change.next.generation)
    }
}
