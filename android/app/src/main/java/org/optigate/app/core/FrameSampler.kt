package org.optigate.app.core

import org.json.JSONObject

/**
 * Which decoded frames of a video are checked (internal #534 step 4b, design
 * note 13): the first and the last, one at least every second, and each
 * scene change, told by a difference hash that moved from the last frame
 * checked, at most four a second. The nudity models see each. SigLIP and
 * the words see the first, then a frame showing what they haven't seen,
 * at most one every 5 s. The numbers are fixed by a measurement on
 * Test-S23 before it ships. Its state goes with a paused check, so one
 * resumed samples as if it never stopped.
 */
class FrameSampler(state: SamplerState = SamplerState.START) {

    enum class Look { NONE, NUDITY, FULL }

    var state: SamplerState = state
        private set

    fun look(timeUs: Long, hash: Long, last: Boolean): Look {
        val now = state

        if (!due(now, timeUs, hash, last)) {
            return Look.NONE
        }

        val full = now.fullUs == null || (timeUs - now.fullUs >= FULL_EVERY_US && moved(now.fullHash, hash))

        state = SamplerState(timeUs, hash, if (full) timeUs else now.fullUs, if (full) hash else now.fullHash)

        return if (full) Look.FULL else Look.NUDITY
    }

    private fun due(now: SamplerState, timeUs: Long, hash: Long, last: Boolean): Boolean {
        val checkedUs = now.checkedUs ?: return true
        val since = timeUs - checkedUs

        return last || since >= EVERY_US || (since >= LEAST_GAP_US && moved(now.checkedHash, hash))
    }

    private fun moved(before: Long, after: Long): Boolean = DifferenceHash.distance(before, after) > SCENE_BITS

    companion object {
        const val EVERY_US = 1_000_000L
        const val LEAST_GAP_US = 250_000L
        const val FULL_EVERY_US = 5_000_000L

        /** Of the hash's 64; more is a new scene. */
        const val SCENE_BITS = 12
    }
}

/** Where the sampler stands: the last frame checked, and the last SigLIP and the words saw. */
data class SamplerState(val checkedUs: Long?, val checkedHash: Long, val fullUs: Long?, val fullHash: Long) {

    init {
        require((checkedUs == null) == (fullUs == null)) { "the first frame checked is seen whole" }
    }

    fun toJson(): JSONObject =
        JSONObject()
            .put(CHECKED_US, checkedUs ?: JSONObject.NULL)
            .put(CHECKED_HASH, checkedHash)
            .put(FULL_US, fullUs ?: JSONObject.NULL)
            .put(FULL_HASH, fullHash)

    companion object {
        val START = SamplerState(null, 0L, null, 0L)

        private const val CHECKED_US = "checked_us"
        private const val CHECKED_HASH = "checked_hash"
        private const val FULL_US = "full_us"
        private const val FULL_HASH = "full_hash"

        fun fromJson(json: JSONObject): SamplerState =
            SamplerState(
                if (json.isNull(CHECKED_US)) null else json.getLong(CHECKED_US),
                json.getLong(CHECKED_HASH),
                if (json.isNull(FULL_US)) null else json.getLong(FULL_US),
                json.getLong(FULL_HASH),
            )
    }
}

/**
 * A frame's difference hash: a grid of its brightness, each bit whether a
 * cell is darker than the one to its right. Two frames of one scene differ
 * in a few bits.
 */
class DifferenceHash(private val luma: IntArray) {

    init {
        require(luma.size == GRID_WIDTH * GRID_HEIGHT) { "a $GRID_WIDTH by $GRID_HEIGHT grid" }
    }

    fun value(): Long {
        var bits = 0L

        for (row in 0 until GRID_HEIGHT) {
            for (column in 0 until GRID_WIDTH - 1) {
                val at = row * GRID_WIDTH + column

                bits = bits shl 1 or (if (luma[at] < luma[at + 1]) 1L else 0L)
            }
        }

        return bits
    }

    companion object {
        const val GRID_WIDTH = 9
        const val GRID_HEIGHT = 8

        fun distance(first: Long, second: Long): Int = java.lang.Long.bitCount(first xor second)
    }
}
