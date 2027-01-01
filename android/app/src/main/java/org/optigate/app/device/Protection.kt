package org.optigate.app.device

import android.util.Log

/**
 * Puts the whole lock policy in place: after enrolment and again on every
 * start, since nothing else restores always-on once it is lost. The VPN
 * and tunnel are as an emergency bypass has them, which ends here once its
 * time is up. The CA comes last and nothing waits for it. A tunnel that
 * doesn't start isn't thrown on either: the next check-in starts it again
 * (core/EndpointSearch.kt), and until then lockdown keeps the phone offline.
 */
class Protection(
    private val policy: PhonePolicy,
    private val bypass: EmergencyBypass,
    private val phoneCa: PhoneCa,
) {

    fun apply(enrolment: Enrolment) {
        policy.lock()
        connect(enrolment)

        if (enrolment.setupFinished) {
            policy.lockAccounts()
        }

        phoneCa.install(enrolment.ca)
    }

    private fun connect(enrolment: Enrolment) {
        try {
            bypass.apply(enrolment)
        } catch (e: Exception) {
            Log.w(TAG, "the tunnel didn't start", e)
        }
    }

    private companion object {
        const val TAG = "OptiGate"
    }
}
