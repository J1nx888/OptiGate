package org.optigate.app.device

import android.content.Context
import android.content.SharedPreferences
import org.optigate.app.core.ApprovalList

/**
 * The install approvals' state on the phone: the child's list as last
 * received, the apps this app hid, and what was last reported to the box
 * and when. The apps it paused are in PauseLedger.
 */
class ApprovalStore(context: Context) {

    private val preferences: SharedPreferences =
        context.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    private val stored = StoredJson(preferences, LIST) { ApprovalList.from(it) }

    /** Null before the first, or when the copy can't be read; the next report fetches it again. */
    fun list(): ApprovalList? = stored.read()

    /** Until the box sends a copy that can be read, the apps stay as they are (internal #463). */
    fun unreadable(): Boolean = stored.unreadable()

    fun saveList(list: ApprovalList) = stored.save(list.toJson())

    fun hidden(): Set<String> = set(HIDDEN)

    fun saveHidden(packages: Set<String>) = saveSet(HIDDEN, packages)

    fun reported(): String? = preferences.getString(REPORTED, null)

    fun reportedAtMs(): Long = preferences.getLong(REPORTED_AT, 0)

    fun saveReported(fingerprint: String, atMs: Long) {
        preferences.edit()
            .putString(REPORTED, fingerprint)
            .putLong(REPORTED_AT, atMs)
            .commit()
    }

    fun clear() {
        preferences.edit().clear().commit()
    }

    /** A copy, since SharedPreferences hands out its own set. */
    private fun set(key: String): Set<String> = preferences.getStringSet(key, emptySet()).orEmpty().toSet()

    private fun saveSet(key: String, packages: Set<String>) {
        preferences.edit().putStringSet(key, packages).commit()
    }

    private companion object {
        const val FILE = "approvals"
        const val LIST = "list"
        const val HIDDEN = "hidden"
        const val REPORTED = "reported"
        const val REPORTED_AT = "reported_at_ms"
    }
}
