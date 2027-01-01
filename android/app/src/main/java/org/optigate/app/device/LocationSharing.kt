package org.optigate.app.device

import android.content.Context
import android.content.Intent
import org.optigate.app.LocationService
import org.optigate.app.core.GpsFixDue
import org.optigate.app.core.LocationPlan
import org.optigate.app.core.LocationReport

/**
 * Shares the phone's location while a parent turned it on (internal #532): the
 * permissions, the Location lock and the location service follow the
 * plan last heard from the box, and every check-in says how it stands.
 * Applied again at each check-in, so a change made around it is undone.
 * A check-in also asks for a GPS position when one is due (core/GpsFixDue).
 */
class LocationSharing(
    private val context: Context,
    private val store: LocationStore,
    private val control: LocationControl,
    private val wallClock: () -> Long,
    private val gpsDue: GpsFixDue = GpsFixDue(),
) {

    /** `locate`: the Locate now the box is waiting on, or null. */
    fun check(plan: LocationPlan, locate: Long?) {
        store.savePlan(plan)
        apply()

        val wanted = locate.takeIf { plan.share }
        val fresh = wanted != null && wanted != store.wanted()
        store.saveWanted(wanted)

        if (!plan.share || !control.allowed()) {
            return
        }

        // Locate now looks with GPS too, so it counts as the GPS position due.
        val nowMs = wallClock()
        val action = when {
            fresh -> LocationService.LOCATE
            gpsDue.due(store.gpsTriedMs(), nowMs) -> LocationService.REFRESH
            else -> return
        }
        store.saveGpsTried(nowMs)
        context.startForegroundService(Intent(context, LocationService::class.java).setAction(action))
    }

    fun apply() {
        val plan = store.plan()

        if (!plan.share) {
            stop()
            return
        }

        if (plan.lock) {
            control.lockOn()
        } else {
            control.unlock()
        }

        if (control.allow()) {
            context.startForegroundService(Intent(context, LocationService::class.java))
        }
    }

    fun sharing(): Boolean = store.plan().share

    /**
     * For the heartbeat; null while sharing is off. Location off comes
     * first: while it is off, Android doesn't report the permission as
     * granted either (seen on Test-S23).
     */
    fun report(): LocationReport? {
        if (!store.plan().share) {
            return null
        }

        if (!control.enabled()) {
            return LocationReport(LocationReport.State.LOCATION_OFF, null)
        }

        if (!control.allowed()) {
            return LocationReport(LocationReport.State.NO_PERMISSION, null)
        }

        val located = store.answered()?.takeIf { it == store.wanted() }

        return LocationReport.withPosition(store.fix(), wallClock(), located)
    }

    /** Management is removed: nothing of sharing is left; the permissions go with the removal (GrantRelease). */
    fun lift() {
        halt()
        store.clear()
    }

    private fun stop() {
        halt()
        control.deny()
    }

    private fun halt() {
        context.stopService(Intent(context, LocationService::class.java))
        control.unlock()
    }
}
