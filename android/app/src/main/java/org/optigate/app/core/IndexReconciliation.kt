package org.optigate.app.core

/**
 * One look at the media index against the ledger (internal #534,
 * the internal design notes 4.2 #3 and 4.6). `rows` changed since the
 * ledger's `generation`; `present` says which of the keys the ledger tracks
 * still exist.
 *
 * A finished row not found before is found now. A row still being written
 * is remembered as pending. A found row that vanished unchecked is gone:
 * held in case it turns up in a Recycle bin (`GoneHold`). A row that
 * vanished while pending was never a photo to check (Samsung's short-lived
 * screenshot copy) and goes quietly.
 */
class IndexReconciliation(
    private val found: Set<String>,
    private val pending: Set<String>,
    private val generation: Long,
) {

    init {
        require(generation >= 0) { "negative generation" }
    }

    fun of(rows: List<MediaRow>, present: Set<String>, nowMs: Long): Outcome {
        val finished = rows.filter { it.finished() }.map { it.key }.toSet()

        val fresh = rows.filter { it.finished() && it.key !in found }.map { it.found(nowMs) }

        val writing = rows.filter { !it.finished() }.map { it.key }.toSet()

        val stillPending = (pending.filter { it in present }.toSet() + writing) - finished

        val highest = rows.maxOfOrNull { it.generation }?.coerceAtLeast(generation) ?: generation

        return Outcome(fresh, stillPending, found - present, highest)
    }

    /** What the ledger saves, in one go, with the generation it moves to. */
    class Outcome(
        val found: List<FoundItem>,
        val pending: Set<String>,
        val gone: Set<String>,
        val generation: Long,
    )
}
