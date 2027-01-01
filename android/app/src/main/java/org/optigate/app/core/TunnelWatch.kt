package org.optigate.app.core

/**
 * Tells a stuck tunnel from a box that only doesn't answer a request, each
 * time the held connection fails, so nothing is checked while it works. A
 * mobile network can stop carrying the tunnel's packets while everything
 * else works (found 2026-12-14); the tunnel keeps the same connection, so
 * only starting it again helps.
 *
 * Stuck: the tunnel heard nothing at all since the failure before. A
 * working one always does: 15 seconds after a request without a reply,
 * WireGuard starts a handshake, which the box answers.
 */
class TunnelWatch(
    /** The bytes the tunnel received since it was started; null while it is down. */
    private val received: () -> Long?,
    /** Without the time asleep, when no answer can be heard. */
    private val awakeMs: () -> Long,
    private val stuck: () -> Unit,
) {

    private var last: Long? = null

    private var lastHeardMs = 0L

    /** The held connection failed; says `stuck` each time for as long as it is. */
    fun requestFailed() {
        val now = received()

        if (now == null || now != last) {
            last = now
            lastHeardMs = awakeMs()
            return
        }

        if (awakeMs() - lastHeardMs >= SILENT_MS) {
            stuck()
        }
    }

    private companion object {
        /** WireGuard's 15 seconds and a slow network's answer. */
        const val SILENT_MS = 20_000L
    }
}
