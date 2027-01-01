package org.optigate.app.device

import android.util.Log
import org.optigate.app.core.RemovalProgress
import org.optigate.app.core.RemovalSteps

/**
 * Frees the phone: lifts every restriction, brings back every app held
 * back for approval, screen time or limits, stops the tunnel, removes the
 * CA, forgets every key and stops being device owner. After it, the app
 * can be uninstalled like any other.
 *
 * Android ends the app's process the moment a permission it holds is
 * revoked, so the permissions go only once everything else is done
 * (GrantRelease), and a removal cut short is finished at the next start or
 * check-in (`resume`) instead of protecting the phone again.
 *
 * The box is told first, while the tunnel still works, but nothing it
 * answers, or doesn't, keeps the phone (internal #819): it drops the phone
 * before its answer is on the way, so a phone that waited for the answer
 * could stay locked with no way to the box. What decides is only a parent:
 * their request in a policy from the pinned box, or their code on the phone.
 */
class Removal(
    private val store: EnrolmentStore,
    private val log: ReportLog,
    private val link: BoxLink,
    private val signingKey: SigningKey,
    private val tunnelKeys: TunnelKeyVault,
    private val recovery: RecoveryVault,
    private val policy: PhonePolicy,
    private val tunnel: PhoneTunnel,
    private val approvals: InstallApprovals,
    private val screenTime: ScreenTime,
    private val limits: Limits,
    private val parentHold: ParentHold,
    private val pauses: PauseLedger,
    private val overrides: PhoneOverrides,
    private val location: LocationSharing,
    private val debugging: Debugging,
    private val bypass: EmergencyBypass,
    private val singleApp: SingleAppMode,
    private val messages: Messages,
    private val safety: SafetyScan,
    private val grants: GrantRelease,
    private val progress: RemovalStore,
    private val changes: PhoneChanges,
) {

    /** The parent pressed Remove management on the dashboard, and the box's policy said so. */
    fun askedByBox(enrolment: Enrolment) {
        remove(enrolment, BoxLink.REMOVED)
    }

    /**
     * A parent removed management in the app, after the parent code or the
     * recovery code. Telling the box makes Events record it and the device
     * page show the phone unmanaged (internal #487).
     */
    fun onPhone() {
        remove(store.load(), BoxLink.REMOVED_ON_PHONE)
    }

    /** At every start, before protection is applied, and before every report; true when a removal was under way. */
    fun resume(): Boolean {
        when (RemovalProgress(progress.started(), policy.isOwner()).next()) {
            RemovalProgress.Next.NOTHING -> return false
            RemovalProgress.Next.RELEASE -> release(store.load())
            RemovalProgress.Next.FINISH -> finish()
        }

        Log.i(TAG, "a removal cut short was finished")
        return true
    }

    private fun remove(enrolment: Enrolment?, told: String) {
        steps().run(
            mark = progress::start,
            tellBox = { enrolment?.let { link.to(it).post(told) } },
            release = { release(enrolment) },
        )
    }

    /**
     * Always-on is cleared before the tunnel stops, or Android would start it
     * again. Under PhoneChanges, so no alarm pauses an app meanwhile (internal #463).
     */
    private fun release(enrolment: Enrolment?) {
        val steps = steps()

        changes.holding {
            steps.need("lifting the restrictions") { policy.release() }
            steps.need("ending single-app mode") { singleApp.lift() }
            steps.need("bringing back unapproved apps") { approvals.lift() }
            steps.attempt("screen time") { screenTime.lift() }
            steps.attempt("daily limits") { limits.lift() }
            steps.attempt("a parent's pause") { parentHold.lift() }
            steps.attempt("changes made on the phone") { overrides.lift() }
            steps.attempt("location sharing") { location.lift() }
            steps.attempt("USB debugging") { debugging.lift() }
            steps.attempt("the emergency bypass") { bypass.lift() }
            steps.attempt("messages") { messages.lift() }
            steps.attempt("safety scanning") { safety.lift() }
            steps.need("bringing back paused apps") { pauses.release() }
            steps.attempt("stopping the tunnel") { tunnel.down() }

            // Before anything is forgotten: the enrolment kept is what makes the next report try again.
            steps.checkNothingOwed()

            steps.attempt("removing the CA") { enrolment?.let { policy.removeCa(it.ca) } }
            steps.attempt("forgetting the signing key") { signingKey.delete() }
            steps.attempt("forgetting the tunnel key") { tunnelKeys.delete() }
            steps.attempt("forgetting the codes") { recovery.delete() }
            log.clear()
            store.clear()

            steps.attempt("taking back permissions") { grants.whileOwner() }
            policy.stopBeingOwner()
            finish()
        }
    }

    private fun steps() = RemovalSteps { what, failure -> Log.w(TAG, "removal: $what failed", failure) }

    private fun finish() {
        grants.afterOwner()
        progress.done()
    }

    private companion object {
        const val TAG = "OptiGate"
    }
}
