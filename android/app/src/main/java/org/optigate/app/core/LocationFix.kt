package org.optigate.app.core

import kotlin.math.roundToInt
import kotlin.math.roundToLong

/**
 * One position as the phone took it (internal #532), in the box's whole-number
 * form: degrees times 10^7 and the accuracy radius in whole metres.
 */
class LocationFix(
    val latitudeE7: Long,
    val longitudeE7: Long,
    val accuracyM: Int,
    val fixedMs: Long,
    val provider: String,
) {

    init {
        require(latitudeE7 in -MAX_LATITUDE_E7..MAX_LATITUDE_E7) { "latitude out of range" }
        require(longitudeE7 in -MAX_LONGITUDE_E7..MAX_LONGITUDE_E7) { "longitude out of range" }
        require(accuracyM in 0..MAX_ACCURACY_M) { "accuracy out of range" }
        require(fixedMs >= 0) { "negative fix time" }
        require(provider.isNotEmpty() && provider.length <= MAX_PROVIDER) { "bad provider" }
    }

    /**
     * Whether to keep this one instead of `other`: several providers report,
     * the newest wins. One dated in the future is never kept, and one kept
     * before the phone's clock was put right gives way (internal #819).
     */
    fun replaces(other: LocationFix?, nowMs: Long): Boolean =
        !ahead(nowMs) && (other == null || other.ahead(nowMs) || fixedMs > other.fixedMs)

    /** Dated in the future, beyond what clocks differ by: it would pass for the newest until then. */
    fun ahead(nowMs: Long): Boolean = fixedMs > nowMs + MAX_AHEAD_MS

    companion object {
        /** The box drops a position less precise than this. */
        const val MAX_ACCURACY_M = 100_000

        const val MAX_PROVIDER = 16

        /** The box leaves out a position further ahead of its own clock than this. */
        const val MAX_AHEAD_MS = 5 * 60 * 1000L

        private const val E7 = 10_000_000.0
        private const val MAX_LATITUDE_E7 = 900_000_000L
        private const val MAX_LONGITUDE_E7 = 1_800_000_000L

        /** From Android's reading; null when it is too imprecise to be worth sending. */
        fun of(latitude: Double, longitude: Double, accuracyM: Float, fixedMs: Long, provider: String): LocationFix? {
            val accuracy = accuracyM.roundToInt()

            if (accuracy > MAX_ACCURACY_M) {
                return null
            }

            return LocationFix(
                (latitude * E7).roundToLong(),
                (longitude * E7).roundToLong(),
                accuracy.coerceAtLeast(0),
                fixedMs,
                provider.take(MAX_PROVIDER),
            )
        }
    }
}
