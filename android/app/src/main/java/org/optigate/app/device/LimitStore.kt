package org.optigate.app.device

import android.content.Context
import android.content.SharedPreferences
import java.time.LocalDate
import org.optigate.app.core.LimitPlan
import org.optigate.app.core.LimitShare
import org.optigate.app.core.RemindersTold

/**
 * The limits as last received from the box, its last answer to a usage
 * report, and which reminders and grants the child was already told of.
 */
class LimitStore(context: Context) {

    private val preferences: SharedPreferences =
        context.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    private val storedPlan = StoredJson(preferences, PLAN) { LimitPlan.from(it) }

    private val storedShare = StoredJson(preferences, SHARE) { LimitShare.from(it) }

    /** A copy that can't be read has no version, so the next report fetches it again. */
    fun plan(): LimitPlan = storedPlan.read() ?: LimitPlan.EMPTY

    /** Until the box sends a copy that can be read, the apps stay as they are (internal #463). */
    fun unreadable(): Boolean = storedPlan.unreadable()

    fun savePlan(plan: LimitPlan) = storedPlan.save(plan.toJson())

    /** The last share, or an empty one for `day` when there is none. */
    fun share(day: LocalDate): LimitShare = (storedShare.read() ?: LimitShare.empty(day)).on(day)

    fun saveShare(share: LimitShare) = storedShare.save(share.toJson())

    /** The reminders already given on `day`. */
    fun told(day: LocalDate): RemindersTold = RemindersTold.from(dated(WARNED, day))

    fun saveTold(day: LocalDate, told: RemindersTold) = saveDated(WARNED, day, told.toSet())

    /** The grants already announced on `day`, by request id. */
    fun announced(day: LocalDate): Set<String> = dated(ANNOUNCED, day)

    fun saveAnnounced(day: LocalDate, ids: Set<String>) = saveDated(ANNOUNCED, day, ids)

    fun clear() {
        preferences.edit().clear().commit()
    }

    /** A set kept for one day only: another day's reads as empty. */
    private fun dated(key: String, day: LocalDate): Set<String> =
        if (preferences.getString(key + DAY, null) == day.toString()) {
            preferences.getStringSet(key, emptySet()).orEmpty().toSet()
        } else {
            emptySet()
        }

    private fun saveDated(key: String, day: LocalDate, values: Set<String>) {
        preferences.edit()
            .putString(key + DAY, day.toString())
            .putStringSet(key, values)
            .commit()
    }

    private companion object {
        const val FILE = "limits"
        const val PLAN = "plan"
        const val SHARE = "share"
        const val WARNED = "warned"
        const val ANNOUNCED = "announced"
        const val DAY = "_day"
    }
}
