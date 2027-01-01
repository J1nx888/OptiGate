package org.optigate.app.core

/** The tunnel as a search for the box uses it. */
interface EndpointLink {

    /** Null once the phone isn't managed. */
    fun endpoints(): TunnelEndpoints?

    fun keep(endpoints: TunnelEndpoints)

    /** Keeps them and starts the tunnel again at the current one. */
    fun use(endpoints: TunnelEndpoints)

    fun tunnelUp(): Boolean

    /** What the tunnel carries is what it should: everything, or only the box during a bypass. */
    fun carriesWanted(): Boolean

    /** Since the tunnel last heard from the box; null when it hasn't since it was started. */
    fun handshakeAgeMs(): Long?

    /** A parent's emergency bypass is on: the phone has internet without the box. */
    fun bypassed(): Boolean
}

/**
 * Finds the box again when it stops answering or the tunnel is stuck, or
 * moves to the endpoint it offers now: starts the tunnel at each endpoint the phone knows until one
 * connects, else goes back to the box's first. So a changed home address
 * mends itself on the home Wi-Fi, and a wrong one never strands the phone.
 * The same way it mends a tunnel that kept an emergency bypass's narrow
 * route after the bypass ended, because it couldn't start again then: with
 * lockdown back on, the phone would have no internet (internal #819).
 *
 * Each step is its own task on the work thread, so a check-in or a
 * parent's code never waits for a whole search.
 */
class EndpointSearch(
    private val link: EndpointLink,
    private val sinceBootMs: () -> Long,
    private val later: (Long, () -> Unit) -> Unit,
    private val found: () -> Unit,
    private val failed: (Exception) -> Unit,
) {

    private var round = 0

    private var searching = false

    /** Null: the next search may start at once. The network callback's thread clears it. */
    @Volatile
    private var endedAtMs: Long? = null

    /** Searches in a row that didn't find the box: those for a stuck tunnel move further apart. */
    @Volatile
    private var fruitless = 0

    /** Another network may reach the box where the last one didn't. */
    fun networkChanged() {
        endedAtMs = null
        fruitless = 0
    }

    /** A check-in got through: `latest` is where the box says it is. */
    fun offered(latest: List<String>) {
        val known = link.endpoints() ?: return
        val next = known.offeredNow(latest)

        if (next != known) {
            link.keep(next)
        }

        if (next.current != known.current || mendDue()) {
            start(next)
        }
    }

    /**
     * A check-in failed; nothing to look for while the tunnel itself reaches
     * the box. At another endpoint than the first that says little: the home
     * one stops working the moment the phone leaves.
     */
    fun noAnswer() {
        val known = link.endpoints() ?: return

        if (searching || (known.atPreferred() && connectedLately() && link.carriesWanted()) || !due()) {
            return
        }

        start(known)
    }

    /**
     * The tunnel sends and hears nothing back (TunnelWatch): starting it
     * again, at the same endpoint first, gets it a new connection. During
     * a bypass the phone has internet without it.
     */
    fun stuck() {
        val known = link.endpoints() ?: return

        if (searching || link.bypassed() || !pastGap(stuckGapMs())) {
            return
        }

        start(known)
    }

    private fun connectedLately(): Boolean = link.handshakeAgeMs()?.let { it in 0..HANDSHAKE_FRESH_MS } ?: false

    private fun due(): Boolean = !link.tunnelUp() || mendDue() || pastGap(if (link.bypassed()) BYPASSED_GAP_MS else GAP_MS)

    /** Tries that don't help move further apart, as for a stuck tunnel. */
    private fun mendDue(): Boolean = !searching && !link.carriesWanted() && pastGap(stuckGapMs())

    private fun stuckGapMs(): Long = STUCK_GAPS_MS[minOf(fruitless, STUCK_GAPS_MS.lastIndex)]

    private fun pastGap(gapMs: Long): Boolean {
        val endedMs = endedAtMs ?: return true

        return sinceBootMs() - endedMs >= gapMs
    }

    private fun start(known: TunnelEndpoints) {
        round += 1
        searching = true
        step { tryNext(known.candidates()) }
    }

    private fun tryNext(left: List<String>) {
        val known = link.endpoints()

        if (known == null) {
            finish()
            return
        }

        if (left.isEmpty()) {
            link.use(known.using(known.preferred()))
            fruitless += 1
            finish()
            return
        }

        link.use(known.using(left.first()))
        look(left.drop(1), LOOKS)
    }

    private fun look(left: List<String>, looks: Int) {
        val started = round

        later(LOOK_MS) {
            // A newer search took over meanwhile.
            if (started == round) {
                step { afterLook(left, looks - 1) }
            }
        }
    }

    private fun afterLook(left: List<String>, looks: Int) {
        when {
            // One that couldn't be started leaves the tunnel before it, which may connect but not carry the rest.
            link.handshakeAgeMs() != null && link.carriesWanted() -> {
                fruitless = 0
                finish()
                found()
            }
            looks == 0 -> tryNext(left)
            else -> look(left, looks)
        }
    }

    private fun finish() {
        searching = false
        endedAtMs = sinceBootMs()
    }

    /**
     * A step that fails ends the search, so a later check-in can start
     * another. Any exception: the tunnel library's own is a checked one. It
     * isn't thrown on, or it would hide why the check-in failed.
     */
    private fun step(task: () -> Unit) {
        try {
            task()
        } catch (e: Exception) {
            fruitless += 1
            finish()
            failed(e)
        }
    }

    private companion object {
        /** WireGuard starts a new handshake every 2 minutes and gives up on an old one at 3. */
        const val HANDSHAKE_FRESH_MS = 3L * 60L * 1000L

        /** It sends its first handshake at once and again every 5 seconds: 12 seconds are three tries. */
        const val LOOK_MS = 3_000L
        const val LOOKS = 4

        const val GAP_MS = 15L * 60L * 1000L

        /** After a search that found the box, then after one, two and more that didn't: it is down, or there is no signal. */
        val STUCK_GAPS_MS = longArrayOf(60_000L, 60_000L, 2L * 60_000L, 5L * 60_000L)

        /** Starting the tunnel again may cut off what the phone is doing without the box. */
        const val BYPASSED_GAP_MS = 60L * 60L * 1000L
    }
}
