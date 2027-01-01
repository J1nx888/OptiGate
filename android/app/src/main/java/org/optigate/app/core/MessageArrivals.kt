package org.optigate.app.core

/**
 * What to do with the messages a fetch brought (internal #532): show the ones
 * not shown yet as notifications, oldest first, and tell the box which
 * were delivered. With notifications off nothing new is shown, and the box
 * hears those were blocked rather than delivered. A message shown before
 * whose receipt didn't reach the box counts as delivered again.
 */
class MessageArrivals private constructor(
    val show: List<PhoneMessage>,
    val delivered: Set<Long>,
    val blocked: Set<Long>,
) {

    companion object {
        fun of(messages: List<PhoneMessage>, shown: Set<Long>, canShow: Boolean): MessageArrivals {
            val waiting = messages.filter { !it.delivered }
            val fresh = waiting.filter { it.id !in shown }.sortedBy { it.id }
            val shownBefore = waiting.map { it.id }.filter { it in shown }.toSet()

            return if (canShow) {
                MessageArrivals(fresh, shownBefore + fresh.map { it.id }, emptySet())
            } else {
                MessageArrivals(emptyList(), shownBefore, fresh.map { it.id }.toSet())
            }
        }
    }
}
