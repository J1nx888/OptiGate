package org.optigate.app.spike

/**
 * What the spike had already seen in the media index: its version, the
 * highest generation, and every item's key. Reconciling it with the index
 * as it is now gives what appeared, what vanished, and what finished
 * being written (section 4.2's "reconciliation is the truth").
 * `pending` holds the items last seen still being written.
 */
class MediaLedger(
    val version: String,
    val generation: Long,
    val known: Set<String>,
    val pending: Set<String> = emptySet(),
) {

    init {
        require(generation >= 0) { "negative generation" }
        require(known.containsAll(pending)) { "a pending item the ledger doesn't know" }
    }

    fun empty(): Boolean = version.isEmpty() && known.isEmpty()

    fun reconcile(currentVersion: String, items: List<MediaItem>): Change {
        val keys = items.map { it.key }.toSet()

        val added = items.filter { it.key !in known }

        val removed = known - keys

        val ready = items.filter { it.key in pending && !it.pending }

        val stillPending = items.filter { it.pending }.map { it.key }.toSet()

        val highest = items.maxOfOrNull { it.generation } ?: generation

        return Change(
            added = added,
            ready = ready,
            removed = removed,
            resynced = !empty() && currentVersion != version,
            baseline = empty(),
            next = MediaLedger(currentVersion, highest, keys, stillPending),
        )
    }

    /** One reconciliation's result; `next` replaces the ledger. `ready`: seen pending before, finished now. */
    class Change(
        val added: List<MediaItem>,
        val ready: List<MediaItem>,
        val removed: Set<String>,
        val resynced: Boolean,
        val baseline: Boolean,
        val next: MediaLedger,
    )

    companion object {
        val EMPTY = MediaLedger("", 0, emptySet())
    }
}
