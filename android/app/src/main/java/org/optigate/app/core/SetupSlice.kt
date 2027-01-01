package org.optigate.app.core

/**
 * One slice of the 60-day setup scan (internal #534 slice 3e): its photos, one
 * at a time, while the gate is open, for at most `sliceMs`, so the next
 * look for new photos isn't held up. A photo it can't read now is passed
 * over until the next slice, so it holds up none of the others. A video
 * checked in it (step 4b) has as long again from when its file was read
 * (`going`), then pauses and goes on in the next: a large file takes longer
 * to read than a slice.
 *
 * Not thread-safe: the phone's work thread only.
 */
class SetupSlice(private val gate: SetupGate, private val clock: () -> Long, private val sliceMs: Long) {

    init {
        require(sliceMs > 0) { "a slice takes some time" }
    }

    /** When the slice running now ends. */
    private var untilMs = 0L

    /** The video whose time was up in it: it goes on in the next slice, unlike one that couldn't be read. */
    private var paused: String? = null

    /**
     * `next`: the next photo other than those passed; `check`: checks one,
     * and when it can, takes it off the list. True when it may go on now.
     */
    fun run(next: (Set<String>) -> FoundItem?, wanted: () -> Boolean, check: (FoundItem) -> Unit): Boolean {
        untilMs = clock() + sliceMs
        paused = null

        val tried = mutableSetOf<String>()

        while (wanted() && clock() < untilMs) {
            val item = next(tried)

            if (item == null || gate.waiting(item) != null) {
                return false
            }

            tried.add(item.key)
            check(item)
        }

        return wanted() && open(next(tried - setOfNotNull(paused)))
    }

    /** While a check of `item` that starts now may go on. */
    fun going(item: FoundItem, wanted: () -> Boolean): () -> Boolean {
        val endMs = clock() + sliceMs

        return {
            val inTime = clock() < endMs

            if (!inTime) {
                paused = item.key
            }

            inTime && wanted() && gate.waiting(item) == null
        }
    }

    /** Whether there's a photo it may check now. */
    fun open(item: FoundItem?): Boolean = item != null && gate.waiting(item) == null
}
