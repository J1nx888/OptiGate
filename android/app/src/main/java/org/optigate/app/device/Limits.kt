package org.optigate.app.device

import android.util.Log
import java.io.IOException
import java.time.LocalDate
import org.json.JSONException
import org.json.JSONObject
import org.optigate.app.core.Allowance
import org.optigate.app.core.BoxError
import org.optigate.app.core.InstalledApp
import org.optigate.app.core.LimitPlan
import org.optigate.app.core.LimitShare
import org.optigate.app.core.TimeRequest
import org.optigate.app.core.TimeToday
import org.optigate.app.core.UsageReport

/**
 * Daily and per-app limits on the phone (the internal design notes,
 * "Daily and per-app limits"): keeps the limits the box sends, counts the
 * time apps are open, reports it and hears back the person's other
 * phones, extra time and requests, then pauses like bedtime once the
 * day's time is used up, or pauses an app alone at its own limit. Without
 * usage access it can't count, so it acts as if the time is used up.
 */
class Limits(
    private val store: LimitStore,
    private val times: TimeStore,
    private val inventory: AppInventory,
    private val allowed: AlwaysAllowed,
    private val usage: UsageCounter,
    private val pauses: PauseLedger,
    private val notices: LimitNotices,
    private val link: BoxLink,
    private val overrides: PhoneOverrides,
    private val reminders: LimitReminders,
) {

    /** After each heartbeat, with the limits version its policy carried; `full` fetches regardless. */
    fun check(enrolment: Enrolment, version: String, nowMs: Long, full: Boolean) {
        if (full || store.unreadable() || version != store.plan().version) {
            fetch(enrolment, version)
        }

        report(enrolment, nowMs)
        apply(nowMs)
    }

    /** Makes the phone match the limits at `nowMs`; also every minute with the screen on, at start and after an install. */
    @Synchronized
    fun apply(nowMs: Long) {
        // Before the first unlock nothing can be counted, and nothing can be opened either:
        // keep what's paused until the phone is unlocked (internal #513).
        if (!usage.readable()) {
            return
        }

        // Nor, from a copy of the limits that can't be read, until the box sends one (internal #463).
        if (store.unreadable()) {
            return
        }

        val plan = store.plan()
        val day = plan.today(nowMs)
        val apps = inventory.apps()
        val always = allowed.packages()
        val share = shareOn(day)
        val labels = apps.associate { it.packageName to it.label }

        announce(day, share, labels)

        when {
            !plan.limited(day) -> nothingLimited()
            !usage.allowed() -> failClosed(apps, always)
            else -> enforce(Allowance(plan, share, day, counted(plan, apps, always, nowMs)), day, share, apps, always, labels)
        }
    }

    /** The household day at `nowMs`, as the limits count it. */
    fun dayAt(nowMs: Long): LocalDate = store.plan().today(nowMs)

    /** What the child's Today's time card shows at `nowMs` (internal #481), from what the phone pauses by. */
    fun today(nowMs: Long): TimeToday {
        val plan = store.plan()
        val day = plan.today(nowMs)
        val apps = inventory.apps()
        val counting = usage.allowed()
        val own = if (counting) counted(plan, apps, allowed.packages(), nowMs) else emptyMap()

        return TimeToday.of(plan, shareOn(day), day, own, apps.associate { it.packageName to it.label }, counting)
    }

    /** A child's "Ask for more time"; throws when the box can't be reached or refuses. */
    fun ask(enrolment: Enrolment, packageName: String?, nowMs: Long) {
        val day = store.plan().today(nowMs)
        val body = JSONObject()
            .put(DATE, day.toString())
            .put(PACKAGE, packageName ?: JSONObject.NULL)
            .toString()
            .toByteArray(Charsets.UTF_8)

        val answer = link.to(enrolment).post(BoxLink.TIME_REQUESTS, body) ?: throw IOException(EMPTY)
        store.saveShare(store.share(day).withRequest(TimeRequest.from(answer)))

        apply(nowMs)
    }

    /** The box's share for `day` with the time a parent added on the phone that it doesn't count yet. */
    private fun shareOn(day: LocalDate): LimitShare {
        // Read first: a check-in moves added time from here into the share, never back.
        val added = overrides.current()

        return added.addedTo(store.share(day))
    }

    /** Management is being removed; PauseLedger unpauses the apps. */
    fun lift() {
        notices.clear()
        reminders.clear()
        store.clear()
    }

    private fun enforce(
        allowance: Allowance,
        day: LocalDate,
        share: LimitShare,
        apps: List<InstalledApp>,
        always: Set<String>,
        labels: Map<String, String>,
    ) {
        notices.accessBack()

        val phoneUp = allowance.phoneUp()
        val appsUp = allowance.appsUp()

        val paused = if (phoneUp) {
            times.plan().bedtimePaused(apps, always)
        } else {
            InstalledApp.pausable(apps).intersect(appsUp) - always
        }

        val refused = pauses.hold(PauseLedger.Reason.LIMITS, paused)

        val up = if (phoneUp) {
            listOf(LimitNotices.Up(null, null, share.latest(null)))
        } else {
            (paused - refused).map { LimitNotices.Up(it, labels[it], share.latest(it)) }
        }

        notices.showUp(up)
        reminders.show(day, allowance, labels)
    }

    private fun failClosed(apps: List<InstalledApp>, always: Set<String>) {
        pauses.hold(PauseLedger.Reason.LIMITS, times.plan().bedtimePaused(apps, always))
        notices.noAccess()
        reminders.clear()
    }

    private fun nothingLimited() {
        pauses.hold(PauseLedger.Reason.LIMITS, emptySet())
        notices.accessBack()
        notices.showUp(emptyList())
        reminders.clear()
    }

    /** Tells the child once of each grant. */
    private fun announce(day: LocalDate, share: LimitShare, labels: Map<String, String>) {
        val announced = store.announced(day)
        val fresh = share.granted().filter { it.id.toString() !in announced }

        fresh.forEach { notices.granted(it, it.packageName?.let { app -> labels[app] ?: app }) }

        if (fresh.isNotEmpty()) {
            store.saveAnnounced(day, announced + fresh.map { it.id.toString() })
        }
    }

    /**
     * Today's time in the apps that count: the ones a used-up limit can
     * pause (internal #457), never the always-allowed. Settings and the Play
     * Store stay open when time runs out, so their minutes don't count.
     */
    private fun counted(plan: LimitPlan, apps: List<InstalledApp>, always: Set<String>, nowMs: Long): Map<String, Long> {
        val counting = InstalledApp.pausable(apps) - always

        return usage.foregroundMs(plan.startOfDayMs(nowMs), nowMs).filterKeys { it in counting }
    }

    /** Sends today's minutes; the answer is what the person's other phones used, extra time and requests. */
    private fun report(enrolment: Enrolment, nowMs: Long) {
        val plan = store.plan()

        if (plan.version == LimitPlan.NONE || !usage.readable()) {
            return
        }

        val access = usage.allowed()
        val own = if (access) counted(plan, inventory.apps(), allowed.packages(), nowMs) else emptyMap()
        val body = UsageReport(plan.today(nowMs), access, own).body()

        try {
            val answer = link.to(enrolment).post(BoxLink.USAGE, body) ?: throw IOException(EMPTY)
            val fresh = LimitShare.from(answer)
            val share = overrides.current().shareFrom(fresh, store.share(fresh.date))
            store.saveShare(share)
            overrides.shareKept(share, nowMs)
        } catch (e: BoxError) {
            Log.w(TAG, "usage report refused: ${e.code}")
        } catch (e: JSONException) {
            Log.w(TAG, "usage answer unreadable", e)
        } catch (e: IllegalArgumentException) {
            Log.w(TAG, "usage answer unreadable", e)
        } catch (e: IOException) {
            Log.w(TAG, "usage report failed", e)
        }
    }

    /** An older box has no limits to fetch: nothing is limited. */
    private fun fetch(enrolment: Enrolment, version: String) {
        if (version == LimitPlan.NONE) {
            store.savePlan(LimitPlan.EMPTY)
            return
        }

        try {
            val answer = link.to(enrolment).get(BoxLink.LIMITS) ?: throw IOException(EMPTY)
            store.savePlan(LimitPlan.from(answer))
        } catch (e: BoxError) {
            Log.w(TAG, "limits refused: ${e.code}")
        } catch (e: JSONException) {
            Log.w(TAG, "limits answer unreadable", e)
        } catch (e: IllegalArgumentException) {
            Log.w(TAG, "limits answer unreadable", e)
        } catch (e: IOException) {
            Log.w(TAG, "limits fetch failed", e)
        }
    }

    private companion object {
        const val TAG = "OptiGate"
        const val EMPTY = "The box sent an empty answer."
        const val DATE = "date"
        const val PACKAGE = "package"
    }
}
