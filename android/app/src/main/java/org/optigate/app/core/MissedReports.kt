package org.optigate.app.core

/**
 * The reports that didn't reach the box since the last one that did: how
 * many, when the first failed and why the last did (internal #513). The next
 * heartbeat that gets through carries them, so the box can tell a phone
 * that tried and failed from one Android didn't wake.
 */
class MissedReports(val count: Int, val sinceMs: Long, reason: String) {

    /** Cut to what the box takes, also one an older version kept whole (internal #819). */
    val reason: String = reason.take(MAX_REASON)

    init {
        require(count >= 0 && sinceMs >= 0) { "negative missed reports" }
    }

    fun any(): Boolean = count > 0

    /** One more failed report at `atMs`. */
    fun plus(reason: String, atMs: Long): MissedReports =
        MissedReports(count + 1, if (any()) sinceMs else atMs, reason)

    companion object {
        /** The box keeps at most this much of the reason; one before internal #819 refuses the check-in over it. */
        const val MAX_REASON = 200

        val NONE = MissedReports(0, 0, "")
    }
}
