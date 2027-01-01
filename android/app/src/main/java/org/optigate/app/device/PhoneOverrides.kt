package org.optigate.app.device

import android.util.Log
import java.io.IOException
import java.time.LocalDate
import java.util.UUID
import org.json.JSONArray
import org.json.JSONObject
import org.optigate.app.core.InParts
import org.optigate.app.core.LimitShare
import org.optigate.app.core.Overrides
import org.optigate.app.core.PhoneOverride

/**
 * What a parent did on the phone itself, behind the parent code: added
 * time, ended a pause or lock, or turned bedtime or downtime off for a
 * while. It counts on the phone at once, signal or not, and goes to the
 * box at the start of the next report, before the heartbeat, so the box's
 * answer already reflects it.
 */
class PhoneOverrides(private val store: OverrideStore, private val link: BoxLink) {

    fun addTime(day: LocalDate, packageName: String?, minutes: Int, nowMs: Long) {
        record(PhoneOverride(newId(), PhoneOverride.Kind.EXTRA_TIME, nowMs, day = day, packageName = packageName, minutes = minutes))
    }

    /** `since`: the box's name for the pause or lock that was ended. */
    fun endHold(since: String?, nowMs: Long) {
        record(PhoneOverride(newId(), PhoneOverride.Kind.HOLD_ENDED, nowMs, holdSince = since))
    }

    fun screenTimeOff(untilMs: Long, nowMs: Long) {
        record(PhoneOverride(newId(), PhoneOverride.Kind.SCREEN_TIME_OFF, nowMs, untilMs = untilMs))
    }

    /** What still counts now. */
    fun current(): Overrides = store.overrides()

    fun holdEnded(since: String?): Boolean = store.overrides().holdEnded(since)

    fun screenTimeOffUntil(nowMs: Long): Long? = store.overrides().screenTimeOffUntil(nowMs)

    /** Sends what the box hasn't confirmed, oldest first; what can't be sent now is kept for the next report. */
    fun send(enrolment: Enrolment, nowMs: Long) {
        val parts = InParts<PhoneOverride>(
            Overrides.MAX_PER_REQUEST,
            { part -> sendPart(enrolment, part, nowMs) },
            { failure -> Log.w(TAG, "the box didn't take a parent's changes", failure) },
        )

        try {
            parts.send(store.overrides().unsent())
        } catch (e: IOException) {
            Log.w(TAG, "the parent's changes couldn't be sent", e)
        } catch (e: IllegalStateException) {
            // The phone's storage may be full: the check-in goes on without them.
            Log.w(TAG, "how the parent's changes stand couldn't be saved", e)
        }
    }

    private fun sendPart(enrolment: Enrolment, part: List<PhoneOverride>, nowMs: Long) {
        // Before it goes: the box may have it even when its answer is lost.
        val sending = part.map { it.id }.toSet()
        update { it.trying(sending) }

        val body = JSONObject()
            .put(OVERRIDES, JSONArray(part.map { it.body() }))
            .toString()
            .toByteArray(Charsets.UTF_8)

        val answer = link.to(enrolment).post(BoxLink.OVERRIDES, body) ?: throw IOException(EMPTY)
        val done = answer.getJSONArray(DONE)
        val ids = (0 until done.length()).map { done.getString(it) }.toSet()

        update { it.confirmed(ids, nowMs) }
    }

    /** The box's policy came, which knows the ended pause or lock it has. */
    fun policyHeard() {
        update { it.policyHeard() }
    }

    /** The box sent a fresh plan, which leaves out the bedtime and downtime off it has. */
    fun planRefreshed(nowMs: Long) {
        update { it.planRefreshed(nowMs) }
    }

    /** `share`, from the box, is kept now, with the added time it counts. */
    fun shareKept(share: LimitShare, nowMs: Long) {
        update { it.settled(share, nowMs) }
    }

    /** Management is being removed. */
    @Synchronized
    fun lift() {
        store.clear()
    }

    private fun record(override: PhoneOverride) {
        update { it.with(override) }
    }

    /** One read and save at a time: a parent's change on the enforcement thread can meet a check-in's (internal #463). */
    @Synchronized
    private fun update(change: (Overrides) -> Overrides) {
        store.save(change(store.overrides()))
    }

    private fun newId(): String = UUID.randomUUID().toString()

    private companion object {
        const val TAG = "OptiGate"
        const val EMPTY = "The box sent an empty answer."
        const val OVERRIDES = "overrides"
        const val DONE = "done"
    }
}
