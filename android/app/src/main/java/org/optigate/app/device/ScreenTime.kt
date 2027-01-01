package org.optigate.app.device

import android.util.Log
import java.io.IOException
import org.json.JSONException
import org.optigate.app.core.BoxError
import org.optigate.app.core.TimePlan

/**
 * Bedtime and downtime on the phone (the internal design notes,
 * "Bedtime and downtime"): keeps the plan the box sends, pauses the apps
 * it calls for now, tells the child, reminds them of the next change, and
 * sets an alarm for what comes next so the phone keeps to it with no signal.
 */
class ScreenTime(
    private val store: TimeStore,
    private val inventory: AppInventory,
    private val allowed: AlwaysAllowed,
    private val pauses: PauseLedger,
    private val notices: ScreenTimeNotices,
    private val alarm: ScreenTimeAlarm,
    private val link: BoxLink,
    private val overrides: PhoneOverrides,
    private val reminders: ChangeReminders,
) {

    /** After each heartbeat, with the plan version its policy carried; `full` fetches regardless. */
    fun check(enrolment: Enrolment, version: String, nowMs: Long, full: Boolean) {
        if (full || store.unreadable() || version != store.plan().version) {
            fetch(enrolment, version, nowMs)
        }

        apply(nowMs)
    }

    /** Makes the phone match the plan at `nowMs`; also on the alarm, at start and after an install. */
    @Synchronized
    fun apply(nowMs: Long) {
        // A copy that can't be read must not unpause everything: keep what's paused until the box sends one (internal #463).
        if (store.unreadable()) {
            return
        }

        val plan = store.plan()
        val apps = inventory.apps()
        val always = allowed.packages()
        val calls = allowed.calls()

        // A parent turned bedtime and downtime off on the phone until `offUntil`.
        val offUntil = overrides.screenTimeOffUntil(nowMs)
        val period = if (offUntil == null) plan.at(nowMs) else null

        val paused = if (offUntil == null) plan.pausedAt(nowMs, apps, always, calls) else emptySet()
        val refused = pauses.hold(PauseLedger.Reason.SCREEN_TIME, paused)

        val labels = apps.filter { it.packageName in paused - refused }.map { it.label }
        val working = period?.only?.let { only -> apps.filter { it.packageName in only - paused }.map { it.label } }
        notices.show(period, labels, working, nowMs)

        val next = plan.changeAhead(nowMs, offUntil, apps, always, calls)

        alarm.at(listOfNotNull(offUntil, plan.nextChangeMs(nowMs), reminders.nextMs(next, nowMs)).minOrNull())
        reminders.show(next, nowMs)
    }

    /** The bedtime or downtime in force at `nowMs`, ignoring a parent's pause of it, or null. */
    fun periodAt(nowMs: Long) = store.plan().at(nowMs)

    /** A parent turns bedtime and downtime off here until `untilMs`; nothing to do once the period on the screen is over. */
    fun turnOff(untilMs: Long, nowMs: Long) {
        store.plan().offUntil(untilMs, nowMs)?.let { overrides.screenTimeOff(it, nowMs) }

        apply(nowMs)
    }

    /** Management is being removed; PauseLedger unpauses the apps. */
    fun lift() {
        alarm.cancel()
        notices.clear()
        reminders.clear()
        store.clear()
    }

    /** An older box has no plan to fetch: nothing is paused. */
    private fun fetch(enrolment: Enrolment, version: String, nowMs: Long) {
        if (version == TimePlan.NONE) {
            store.savePlan(TimePlan.EMPTY)
            return
        }

        try {
            val answer = link.to(enrolment).get(BoxLink.TIME) ?: throw IOException(EMPTY)
            store.savePlan(TimePlan.from(answer))
            overrides.planRefreshed(nowMs)
        } catch (e: BoxError) {
            Log.w(TAG, "screen time refused: ${e.code}")
        } catch (e: JSONException) {
            Log.w(TAG, "screen time answer unreadable", e)
        } catch (e: IllegalArgumentException) {
            Log.w(TAG, "screen time answer unreadable", e)
        } catch (e: IOException) {
            Log.w(TAG, "screen time fetch failed", e)
        }
    }

    private companion object {
        const val TAG = "OptiGate"
        const val EMPTY = "The box sent an empty answer."
    }
}
