package org.optigate.app.core

import java.io.IOException

/**
 * Which of the box's addresses a request goes to: its home address or its
 * address in the tunnel, the one that answered last first, so only the
 * first request after a change waits for a dead one (internal #819). A request
 * goes on to the next address only while it was never sent: the box takes
 * a signed time once, and may have acted on a request whose answer was lost.
 */
class BoxReach {

    /** Nobody at that address took the request. */
    class Unreached(val why: IOException) : IOException(why)

    /** The check-ins' thread and the held connection's share it. */
    @Volatile
    private var answered: String? = null

    /** `send` throws Unreached when the request wasn't sent; any other failure ends it. */
    fun <T> first(addresses: List<String>, send: (String) -> T): T {
        require(addresses.isNotEmpty()) { "no address" }

        val failures = mutableListOf<IOException>()

        for (address in inOrder(addresses)) {
            try {
                return send(address).also { answered = address }
            } catch (e: Unreached) {
                failures += e.why
            }
        }

        throw failures.first()
    }

    private fun inOrder(addresses: List<String>): List<String> = addresses.sortedByDescending { it == answered }
}
