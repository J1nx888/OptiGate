package org.optigate.app.device

import org.optigate.app.core.CaCertificate

/**
 * Once a day, or on a full check-in, asks the box for its CA certificate
 * and installs it when it has been renewed, removing the old one. The
 * request itself is pinned to the certificate the app has, so only the box
 * can hand out the new one, and the app trusts it from then on even when
 * Android won't install it, or it would lose the box.
 */
class CaKeeper(
    private val store: EnrolmentStore,
    private val log: ReportLog,
    private val link: BoxLink,
    private val policy: PhonePolicy,
    private val phoneCa: PhoneCa,
) {

    fun refreshIfDue(enrolment: Enrolment, nowMs: Long, full: Boolean) {
        if (!full && nowMs - log.caCheckedAtMs() < DAY_MS) {
            return
        }

        val answer = link.to(enrolment).get(BoxLink.CA) ?: return
        val current = CaCertificate(answer.getString("pem").toByteArray(Charsets.US_ASCII))
            .pinnedTo(answer.getString("sha256"))

        val installed = phoneCa.install(current)

        if (current.sha256() != enrolment.ca.sha256()) {
            policy.removeCa(enrolment.ca)
            store.save(enrolment.withCa(current))
        }

        if (installed) {
            log.caChecked(nowMs)
        }
    }

    private companion object {
        const val DAY_MS = 24L * 60L * 60L * 1000L
    }
}
