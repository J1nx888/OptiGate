package org.optigate.app.core

/**
 * Whether a picture shows anything at all (internal #534, design note 5; owner,
 * 2026-11-29): one colour all over, as from a pocket or a covered lens,
 * which the nudity models can take for skin. One pixel further than
 * MOST_SPREAD from another is detail. `pixels`: opaque ARGB.
 */
class Detail(private val pixels: IntArray) {

    init {
        require(pixels.isNotEmpty()) { "a picture has pixels" }
    }

    fun none(): Boolean = CHANNELS.all { spread(it) <= MOST_SPREAD }

    private fun spread(channel: Int): Int {
        var lowest = MOST
        var highest = 0

        pixels.forEach { pixel ->
            val value = (pixel ushr channel) and MOST

            lowest = minOf(lowest, value)
            highest = maxOf(highest, value)
        }

        return highest - lowest
    }

    companion object {
        /** What sensor noise on a dark picture reaches. Of 2,259 ordinary photos, none was under 139. */
        const val MOST_SPREAD = 8

        private const val MOST = 255
        private val CHANNELS = listOf(16, 8, 0)
    }
}
