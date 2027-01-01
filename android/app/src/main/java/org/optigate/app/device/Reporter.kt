package org.optigate.app.device

import android.database.sqlite.SQLiteException
import android.util.Log
import java.io.IOException
import org.json.JSONException
import org.json.JSONObject
import org.optigate.app.core.BoxError
import org.optigate.app.core.BoxPolicy
import org.optigate.app.core.CaCertificate
import org.optigate.app.core.EndpointSearch
import org.optigate.app.core.Heartbeat

/**
 * Sends one heartbeat and acts on the policy the box answers with:
 * removal when a parent asked for it, otherwise the policy version, the box's name and home address, the
 * end of an emergency bypass, a parent's pause or lock, the end of single-app mode, location sharing, a USB debugging window, safety scanning, a parent's messages, the install
 * approvals, screen time, daily limits, the app's updates, where the box is and, once a day, the CA certificate. A full report
 * ("Check in now") fetches all of them fresh and checks for an update.
 */
class Reporter(
    private val store: EnrolmentStore,
    private val log: ReportLog,
    private val link: BoxLink,
    private val policy: PhonePolicy,
    private val status: PhoneStatus,
    private val caKeeper: CaKeeper,
    private val approvals: InstallApprovals,
    private val screenTime: ScreenTime,
    private val limits: Limits,
    private val parentHold: ParentHold,
    private val updater: AppUpdater,
    private val removal: Removal,
    private val overrides: PhoneOverrides,
    private val location: LocationSharing,
    private val debugging: Debugging,
    private val bypass: EmergencyBypass,
    private val singleApp: SingleAppMode,
    private val messages: Messages,
    private val safety: SafetyScan,
    private val search: EndpointSearch,
    private val wifi: WifiNetwork,
    private val appVersion: String,
    private val wallClock: () -> Long,
) {

    /** Enrolled and still the device owner: there is a box to report to. */
    fun isActive(): Boolean = store.load() != null && policy.isOwner()

    fun report(full: Boolean) {
        // Nothing the box asks may lock the phone again while it is being released (internal #819).
        if (removal.resume()) {
            return
        }

        val enrolment = store.load() ?: return

        if (!policy.isOwner()) {
            return
        }

        // A parent's changes on the phone first, so the box's answer already counts them.
        overrides.send(enrolment, wallClock())

        val heartbeat = Heartbeat(
            alwaysOn = policy.alwaysOn(),
            lockdown = policy.lockdown(),
            policyVersion = enrolment.policyVersion,
            appVersion = appVersion,
            batteryPercent = status.batteryPercent(),
            batteryUnrestricted = status.batteryUnrestricted(),
            dozeExempt = status.dozeExempt(),
            phoneTimeMs = wallClock(),
            uptimeSeconds = status.uptimeSeconds(),
            missed = log.missed(),
            location = location.report(),
            debugging = debugging.open(),
            safety = safety.report(),
            update = updater.report(),
            bypasses = bypass.recent(),
            wifiAddress = wifi.address(),
            singleApp = singleApp.last(),
        )

        loggingFailures { send(enrolment, heartbeat, full) }
    }

    /** Sends the heartbeat and acts on the box's answer; a failure is logged by the caller. */
    private fun send(enrolment: Enrolment, heartbeat: Heartbeat, full: Boolean) {
        val answer = answerTo(enrolment, heartbeat)
        val boxPolicy = BoxPolicy.from(answer.getJSONObject("policy"))
        log.sent(wallClock())

        if (boxPolicy.remove) {
            removal.askedByBox(enrolment)
            return
        }

        val current = enrolment.following(boxPolicy)

        if (current !== enrolment) {
            store.save(current)
        }

        // The bypass ends last, so its tunnel restart doesn't cut off the
        // rest of this check-in, and in any case, so one failing step can't keep it on.
        try {
            parentHold.check(boxPolicy.hold, boxPolicy.holdSince)
            singleApp.boxAnswered(boxPolicy.singleAppEnd)
            location.check(boxPolicy.location, boxPolicy.locate)
            debugging.check(boxPolicy.debuggingUntilMs)
            safety.check(boxPolicy.safetyScan, boxPolicy.safetyOff)
            sendSafetyAlerts(current)
            sendConversations(current)
            messages.check(current, boxPolicy.messages, full)
            // On its own (internal #463): a failed CA check is shown as the last
            // error but doesn't skip the steps after it, and is tried again next time.
            loggingFailures { caKeeper.refreshIfDue(current, wallClock(), full) }
            approvals.check(current, boxPolicy.apps, wallClock(), full)
            screenTime.check(current, boxPolicy.time, wallClock(), full)
            limits.check(current, boxPolicy.limits, wallClock(), full)
            updater.updateIfDue(current, wallClock(), boxPolicy.app, full)
        } finally {
            try {
                bypass.boxAnswered(current, boxPolicy.bypassEnd)
            } finally {
                // Also when the full tunnel couldn't start: the search tries again.
                search.offered(boxPolicy.endpoints)
            }
        }
    }

    /** A refusal counts too: with the tunnel down, a phone at home reaches the box outside it, which the box refuses. */
    private fun answerTo(enrolment: Enrolment, heartbeat: Heartbeat): JSONObject =
        try {
            link.to(enrolment).post(BoxLink.HEARTBEAT, heartbeat.body())
                ?: throw IOException("The box sent an empty answer.")
        } catch (e: BoxError) {
            search.noAnswer()
            throw e
        } catch (e: IOException) {
            search.noAnswer()
            throw e
        }

    /** Runs `step`; a refusal, an untrusted certificate or no connection becomes the report log's last error. */
    private fun loggingFailures(step: () -> Unit) {
        try {
            step()
        } catch (e: BoxError) {
            log.failed(e.code, wallClock())
        } catch (e: CaCertificate.Untrusted) {
            log.failed(e.message ?: UNTRUSTED, wallClock())
        } catch (e: JSONException) {
            log.failed(UNREADABLE, wallClock())
        } catch (e: IOException) {
            log.failed(e.message ?: OFFLINE, wallClock())
        }
    }

    /** Safety scanning's alerts (internal #534 slice 2e); one that isn't sent waits for the next check-in. */
    private fun sendSafetyAlerts(enrolment: Enrolment) {
        try {
            safety.sendAlerts { body -> link.to(enrolment).post(BoxLink.SAFETY_ALERTS, body) }
        } catch (e: BoxError) {
            Log.w(TAG, "safety alerts not sent: ${e.code}")
        } catch (e: JSONException) {
            Log.w(TAG, "safety alerts: $UNREADABLE")
        } catch (e: IOException) {
            Log.w(TAG, "safety alerts not sent: ${e.message ?: OFFLINE}")
        }
    }

    /** Conversations the phone filter tripped on (internal #535 step 7); those not sent wait for the next check-in. */
    private fun sendConversations(enrolment: Enrolment) {
        try {
            safety.sendConversations { body -> link.to(enrolment).post(BoxLink.SAFETY_CONVERSATIONS, body) }
        } catch (e: BoxError) {
            Log.w(TAG, "conversations not sent: ${e.code}")
        } catch (e: JSONException) {
            Log.w(TAG, "conversations: $UNREADABLE")
        } catch (e: IOException) {
            Log.w(TAG, "conversations not sent: ${e.message ?: OFFLINE}")
        } catch (e: SQLiteException) {
            Log.w(TAG, "conversations: the text ledger can't be read now", e)
        } catch (e: IllegalStateException) {
            // Scanning was turned off while they were read: the ledger closed under them.
            Log.w(TAG, "conversations: the text ledger closed", e)
        }
    }

    private companion object {
        const val TAG = "OptiGate"
        const val UNTRUSTED = "untrusted certificate"
        const val UNREADABLE = "the box's answer couldn't be read"
        const val OFFLINE = "the box couldn't be reached"
    }
}
