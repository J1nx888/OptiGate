package org.optigate.app.core

/**
 * How long a found item that left the media index unchecked is held
 * before it counts as deleted before it could be checked (internal #534,
 * the internal design notes 4.6): Samsung's Gallery moves a deleted
 * photo to its Recycle bin, a hidden folder, where the next looks find it
 * again and it stays to check.
 */
class GoneHold(private val holdMs: Long = HOLD_MS) {

    init {
        require(holdMs > 0) { "a hold has a length" }
    }

    /** The gone items held long enough without turning up anywhere. */
    fun expired(gone: List<FoundItem>, nowMs: Long): Set<String> =
        gone.filter { item -> item.goneMs != null && nowMs - item.goneMs >= holdMs }.map { it.key }.toSet()

    private companion object {
        /** Several of the follow-up looks that run every few seconds while something is held. */
        const val HOLD_MS = 60_000L
    }
}
