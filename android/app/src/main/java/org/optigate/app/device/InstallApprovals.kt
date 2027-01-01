package org.optigate.app.device

import android.util.Log
import java.io.IOException
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import org.optigate.app.core.AppPlan
import org.optigate.app.core.ApprovalList
import org.optigate.app.core.BoxError
import org.optigate.app.core.InstalledApp
import org.optigate.app.core.Sha256

/**
 * Install approvals on the phone (the internal design notes,
 * "Install approvals"): reports the phone's apps to the box, keeps the
 * child's list it answers with, and makes the phone match it. An app
 * waiting for a parent is paused; one a parent turned down is uninstalled,
 * or hidden when it came with the phone.
 */
class InstallApprovals(
    private val store: ApprovalStore,
    private val inventory: AppInventory,
    private val gate: AppGate,
    private val pauses: PauseLedger,
    private val notices: ChildNotices,
    private val link: BoxLink,
) {

    /** After each heartbeat, with the approvals version its policy carried; `full` reports and fetches regardless. */
    fun check(enrolment: Enrolment, version: String, nowMs: Long, full: Boolean) {
        report(enrolment, version, nowMs, full)
        apply()

        // Applying may have found apps Android won't pause, which the box must know.
        report(enrolment, version, nowMs, full = false)
    }

    /** Makes the phone match the list it last received; also right after an app is installed. */
    @Synchronized
    fun apply() {
        // A list that can't be read must not unpause and unhide everything: keep the apps as they are
        // until the box sends one (internal #463). The report fetches it, as it has no version.
        if (store.unreadable()) {
            return
        }

        val apps = inventory.apps()
        val paused = pauses.held(PauseLedger.Reason.APPROVALS)
        // Installing a hidden app again shows it, so it counts as hidden only while it still is.
        val hidden = store.hidden().filter { gate.isHidden(it) }.toSet()
        val plan = AppPlan.of(store.list(), apps, paused, hidden)

        if (plan.isEmpty()) {
            return
        }

        val labels = apps.associate { it.packageName to it.label }

        val unpausable = pauses.hold(PauseLedger.Reason.APPROVALS, paused + plan.pause - plan.unpause)

        val nowHidden = plan.hide.filter { gate.hide(it) }.toSet()
        val unhidden = plan.unhide.filter { gate.unhide(it) }.toSet()
        plan.uninstall.forEach { gate.uninstall(it) }

        // One Android won't hide stays paused, and the next check tries again (internal #463).
        store.saveHidden(hidden + nowHidden - unhidden)

        notices.waiting((plan.waiting - unpausable).mapNotNull { labels[it] })
        notices.removed((nowHidden + plan.uninstall).mapNotNull { labels[it] })
        notices.approved(plan.approved.mapNotNull { labels[it] })
    }

    /** Management is being removed: every app this app hid comes back; PauseLedger unpauses the rest. */
    fun lift() {
        store.hidden().forEach { gate.unhide(it) }
        store.clear()
    }

    /** Sends the phone's apps when the list changed, the apps changed, or once a day. */
    private fun report(enrolment: Enrolment, version: String, nowMs: Long, full: Boolean) {
        val apps = inventory.apps()
        val body = body(apps)
        val fingerprint = Sha256(body).toString()

        val listChanged = store.list()?.version != version
        val appsChanged = fingerprint != store.reported()
        val daily = nowMs - store.reportedAtMs() >= DAY_MS

        if (!full && !listChanged && !appsChanged && !daily) {
            return
        }

        try {
            val answer = link.to(enrolment).post(BoxLink.APPS, body) ?: throw IOException(EMPTY)
            store.saveList(ApprovalList.from(answer))
            store.saveReported(fingerprint, nowMs)
        } catch (e: BoxError) {
            Log.w(TAG, "apps report refused: ${e.code}")
        } catch (e: JSONException) {
            Log.w(TAG, "apps answer unreadable", e)
        } catch (e: IllegalArgumentException) {
            Log.w(TAG, "apps answer unreadable", e)
        } catch (e: IOException) {
            Log.w(TAG, "apps report failed", e)
        }
    }

    private fun body(apps: List<InstalledApp>): ByteArray =
        JSONObject()
            .put(APPS, JSONArray(apps.take(MAX_APPS).map { it.toJson() }))
            .toString()
            .toByteArray(Charsets.UTF_8)

    private companion object {
        const val TAG = "OptiGate"
        const val APPS = "apps"
        const val EMPTY = "The box sent an empty answer."

        // The most the box takes in one report.
        const val MAX_APPS = 1000

        const val DAY_MS = 24L * 60L * 60L * 1000L
    }
}
