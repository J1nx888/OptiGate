package org.optigate.app.device

import org.optigate.app.core.BoxReach
import org.optigate.app.core.CaCertificate
import org.optigate.app.core.RequestClock

/**
 * Opens connections to the box that share one request clock, so every
 * request's time goes up whichever connection sends it, and `saveTime`
 * keeps the last through restarts. Callers send from one thread (Phone.work
 * for the requests, the channel's own thread for the held connection), so
 * requests also arrive in that order. `reach` remembers which of the box's
 * addresses answers.
 */
class BoxLink(
    private val key: SigningKey,
    private val clock: RequestClock,
    private val saveTime: (Long) -> Unit,
    private val reach: BoxReach,
) {

    fun to(enrolment: Enrolment): BoxConnection =
        to(enrolment.host, enrolment.addresses(), enrolment.ca)

    fun to(host: String, addresses: List<String>, ca: CaCertificate): BoxConnection =
        BoxConnection(host, addresses, ca, key, clock, saveTime, reach)

    companion object {
        const val ENROL = "/managed/api/v1/enrol"
        const val HEARTBEAT = "/managed/api/v1/heartbeat"
        const val WAIT = "/managed/api/v1/wait"
        const val MESSAGES = "/managed/api/v1/messages"
        const val CA = "/managed/api/v1/ca"
        const val REMOVED = "/managed/api/v1/removed"
        const val REMOVED_ON_PHONE = "/managed/api/v1/removed-on-phone"
        const val OVERRIDES = "/managed/api/v1/overrides"
        const val APP = "/managed/api/v1/app"
        const val APP_FILE = "/managed/api/v1/app/apk"
        const val SAFETY_MODELS = "/managed/api/v1/safety/models"
        const val SAFETY_ALERTS = "/managed/api/v1/safety/alerts"
        const val SAFETY_MEDIA = "/managed/api/v1/safety/media"
        const val SAFETY_CONVERSATIONS = "/managed/api/v1/safety/conversations"
        const val APPS = "/managed/api/v1/apps"
        const val TIME = "/managed/api/v1/time"
        const val LIMITS = "/managed/api/v1/limits"
        const val USAGE = "/managed/api/v1/usage"
        const val TIME_REQUESTS = "/managed/api/v1/time-requests"
    }
}
