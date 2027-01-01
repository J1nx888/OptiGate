package org.optigate.app.core

import org.json.JSONArray
import org.json.JSONObject

/**
 * What the phone tells the box about its messages (internal #532): the ones it
 * showed, the ones the child opened or dismissed, and the ones it couldn't
 * show because its notifications are off.
 */
class MessageReceipt(val delivered: Set<Long>, val opened: Set<Long>, val blocked: Set<Long>) {

    /** One message and what became of it. */
    class Mark(val id: Long, val kind: Kind)

    enum class Kind { DELIVERED, OPENED, BLOCKED }

    /** Each on its own, the oldest message first, to be sent in parts. */
    fun marks(): List<Mark> =
        (delivered.map { Mark(it, Kind.DELIVERED) } + opened.map { Mark(it, Kind.OPENED) } + blocked.map { Mark(it, Kind.BLOCKED) })
            .sortedBy { it.id }

    fun body(): ByteArray =
        JSONObject()
            .put(DELIVERED, JSONArray(delivered.sorted()))
            .put(OPENED, JSONArray(opened.sorted()))
            .put(BLOCKED, JSONArray(blocked.sorted()))
            .toString()
            .toByteArray(Charsets.UTF_8)

    companion object {
        /** The most one request may name: a box from before internal #819 takes no more. */
        const val MAX_PER_REQUEST = 50

        private const val DELIVERED = "delivered"
        private const val OPENED = "opened"
        private const val BLOCKED = "blocked"

        fun of(marks: List<Mark>): MessageReceipt {
            fun ids(kind: Kind): Set<Long> = marks.filter { it.kind == kind }.map { it.id }.toSet()

            return MessageReceipt(ids(Kind.DELIVERED), ids(Kind.OPENED), ids(Kind.BLOCKED))
        }
    }
}
