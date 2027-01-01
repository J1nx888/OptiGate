package org.optigate.app.device

import android.content.Context
import android.content.SharedPreferences
import org.optigate.app.core.AppRelease
import org.optigate.app.core.MissedReports
import org.optigate.app.core.RefusedUpdate
import org.optigate.app.core.TriedUpdate
import org.optigate.app.core.UpdateRefused

/**
 * When the last report reached the box, why the last one didn't and how
 * many failed since (internal #513), and which update was tried last and why it failed.
 */
class ReportLog(private val preferences: SharedPreferences) {

    constructor(context: Context) : this(context.getSharedPreferences(FILE, Context.MODE_PRIVATE))

    fun lastSentAtMs(): Long = preferences.getLong(SENT_AT, 0)

    fun lastError(): String? = preferences.getString(ERROR, null)

    /** The reports that failed since the last that reached the box. */
    fun missed(): MissedReports {
        val count = preferences.getInt(MISSED_COUNT, 0)

        return if (count > 0) {
            MissedReports(count, preferences.getLong(MISSED_SINCE, 0), lastError().orEmpty())
        } else {
            MissedReports.NONE
        }
    }

    fun sent(atMs: Long) {
        preferences.edit()
            .putLong(SENT_AT, atMs)
            .remove(ERROR)
            .remove(MISSED_COUNT)
            .remove(MISSED_SINCE)
            .apply()
    }

    fun failed(reason: String, atMs: Long) {
        val missed = missed().plus(reason, atMs)

        preferences.edit()
            .putString(ERROR, missed.reason)
            .putInt(MISSED_COUNT, missed.count)
            .putLong(MISSED_SINCE, missed.sinceMs)
            .apply()
    }

    fun caCheckedAtMs(): Long = preferences.getLong(CA_CHECKED_AT, 0)

    fun caChecked(atMs: Long) {
        preferences.edit().putLong(CA_CHECKED_AT, atMs).apply()
    }

    /** Android wouldn't install the CA: the next check-in tries again, whenever the last one looked. Not a missed report. */
    fun caRefused() {
        preferences.edit()
            .putString(ERROR, CA_NOT_INSTALLED)
            .remove(CA_CHECKED_AT)
            .apply()
    }

    /** Why the last update failed; null once this phone runs it. */
    fun updateError(installedVersion: Long): String? =
        preferences.getString(UPDATE_ERROR, null).takeUnless { preferences.getLong(UPDATE_CODE, 0) in 1..installedVersion }

    /** The offered update this phone couldn't take; null once it runs it. */
    fun refusedUpdate(installedVersion: Long): RefusedUpdate? {
        val reason = UpdateRefused.Reason.of(preferences.getString(UPDATE_REASON, null)) ?: return null
        val code = preferences.getLong(UPDATE_CODE, 0)

        if (code <= 0) {
            return null
        }

        return RefusedUpdate(code, preferences.getString(UPDATE_NAME, null).orEmpty(), reason)
            .takeUnless { it.isPast(installedVersion) }
    }

    /** Nothing newer is on offer. */
    fun updateChecked() {
        forgetUpdate().apply()
    }

    /** This one is about to be fetched and installed. Refused before, it stays so until this try has an outcome. */
    fun updateOffered(release: AppRelease) {
        if (preferences.getLong(UPDATE_CODE, 0) == release.versionCode) {
            return
        }

        forgetUpdate()
            .putLong(UPDATE_CODE, release.versionCode)
            .putString(UPDATE_NAME, release.versionName)
            .apply()
    }

    /** The release tried last; null on a phone that never tried one, or not since the app keeps it. */
    fun triedUpdate(): TriedUpdate? =
        preferences.getString(TRIED_SHA256, null)?.let { TriedUpdate(it, preferences.getLong(TRIED_AT, 0)) }

    /** Written before this returns: Android may end the app as soon as it has the update. */
    fun updateTried(tried: TriedUpdate) {
        preferences.edit()
            .putString(TRIED_SHA256, tried.sha256)
            .putLong(TRIED_AT, tried.atMs)
            .commit()
    }

    /** The offered one couldn't be installed. */
    fun updateRefused(reason: UpdateRefused.Reason, why: String) {
        preferences.edit()
            .putString(UPDATE_REASON, reason.word)
            .putString(UPDATE_ERROR, why)
            .apply()
    }

    /** The box's offer couldn't be read, so there is nothing new to say of an update: one refused before stays so. */
    fun updateFailed(why: String, installedVersion: Long) {
        if (refusedUpdate(installedVersion) == null) {
            forgetUpdate().putString(UPDATE_ERROR, why).apply()
        }
    }

    private fun forgetUpdate(): SharedPreferences.Editor =
        preferences.edit()
            .remove(UPDATE_ERROR)
            .remove(UPDATE_REASON)
            .remove(UPDATE_CODE)
            .remove(UPDATE_NAME)

    fun clear() {
        preferences.edit().clear().commit()
    }

    companion object {
        /** A `lastError` the app's screen has words for. */
        const val CA_NOT_INSTALLED = "ca.not_installed"

        private const val FILE = "reports"
        private const val SENT_AT = "sent_at_ms"
        private const val ERROR = "error"
        private const val MISSED_COUNT = "missed_count"
        private const val MISSED_SINCE = "missed_since_ms"
        private const val CA_CHECKED_AT = "ca_checked_at_ms"
        private const val UPDATE_ERROR = "update_error"
        private const val UPDATE_REASON = "update_reason"
        private const val UPDATE_CODE = "update_code"
        private const val UPDATE_NAME = "update_name"
        private const val TRIED_SHA256 = "update_tried_sha256"
        private const val TRIED_AT = "update_tried_at_ms"
    }
}
