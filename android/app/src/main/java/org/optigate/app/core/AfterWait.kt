package org.optigate.app.core

import org.json.JSONArray
import org.json.JSONObject

/**
 * A flagged text's or search's alert waiting for the 2 after it in its
 * thread (owner, 2026-12-03 and 2026-12-04; design notes 11.1 and 11.2).
 * The alert went at once; this one goes again with them, once both came or
 * the hour is up, whichever is first, and the box adds them without a
 * second push.
 */
class AfterWait(
    val alert: PhoneAlert,
    private val identity: String,
    val thread: String,
    val sentMs: Long,
    val deadlineMs: Long,
    val after: List<Said> = emptyList(),
) {

    init {
        require(after.size <= MOST) { "at most $MOST after" }
    }

    /** With these words added, if they are later ones of the same thread, neither the flagged ones read again nor ones it has. */
    fun heard(message: Said): AfterWait {
        val later = message.thread == thread && message.sentMs >= sentMs
        val known = message.identity() == identity || after.any { it.identity() == message.identity() }

        if (!later || known || after.size >= MOST) {
            return this
        }

        return AfterWait(alert, identity, thread, sentMs, deadlineMs, (after + message).sortedBy { it.sentMs })
    }

    fun done(nowMs: Long): Boolean = after.size >= MOST || nowMs >= deadlineMs

    /** The alert as it goes again: with those after, even none. */
    fun complete(): PhoneAlert = alert.withAfter(after)

    /** As the phone keeps it until it is done. */
    fun toJson(): JSONObject =
        JSONObject()
            .put("alert", alert.toJson())
            .put("identity", identity)
            .put(THREAD, thread)
            .put("sent_ms", sentMs)
            .put("deadline_ms", deadlineMs)
            .put("after", JSONArray(after.map { it.toJson() }))

    companion object {
        const val MOST = 2

        /** How long those after are waited for. */
        const val WAIT_MS = 60L * 60L * 1000L

        /** Kept under the name a text's waits were first kept by. */
        private const val THREAD = "conversation"

        /** From when it was flagged: the hour is the phone's, whatever the words' own time says. */
        fun of(alert: PhoneAlert, message: Said, nowMs: Long): AfterWait =
            AfterWait(alert, message.identity(), message.thread, message.sentMs, nowMs + WAIT_MS)

        fun fromJson(json: JSONObject): AfterWait {
            val after = json.getJSONArray("after")

            return AfterWait(
                PhoneAlert.fromJson(json.getJSONObject("alert")),
                json.getString("identity"),
                json.getString(THREAD),
                json.getLong("sent_ms"),
                json.getLong("deadline_ms"),
                List(after.length()) { Said.fromJson(after.getJSONObject(it)) },
            )
        }
    }
}
