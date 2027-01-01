package org.optigate.app.core

/**
 * How large an update the phone can take (internal #599): its free storage
 * decides, not a size compiled into the app, which only an update could
 * raise. MAX_BYTES only stops a runaway offer.
 */
class UpdateRoom(private val freeBytes: Long) {

    init {
        require(freeBytes >= 0) { "negative free storage" }
    }

    fun largest(): Long = ((freeBytes - KEPT_FREE_BYTES) / COPIES).coerceIn(0, MAX_BYTES)

    fun check(size: Long) {
        if (size > MAX_BYTES) {
            throw UpdateRefused(UpdateRefused.Reason.TOO_LARGE)
        }

        if (size > largest()) {
            throw UpdateRefused(UpdateRefused.Reason.NO_ROOM)
        }
    }

    companion object {
        const val MAX_BYTES = 1024L * 1024L * 1024L

        /** The download, and Android's own copy of it. */
        const val COPIES = 2L

        /** Left for the rest of the phone, and for what Android unpacks. */
        const val KEPT_FREE_BYTES = 256L * 1024L * 1024L
    }
}
