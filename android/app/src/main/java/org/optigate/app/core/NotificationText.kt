package org.optigate.app.core

/** One message of a conversation notification: its sender, none when the child wrote it, its words and time. */
class NotifiedMessage(val sender: String?, val text: String, val timeMs: Long)

/**
 * The newest received text of a Google Messages notification (internal #535,
 * design note 11.1), with the messages before it as its texts before. A
 * group is named by its title, a one-to-one conversation by the sender.
 * Null when it holds no received text.
 */
class NotificationText(private val title: String?, private val group: Boolean, private val messages: List<NotifiedMessage>) {

    fun newest(): HeardText? {
        val last = messages.indexOfLast { it.sender != null && it.text.isNotBlank() }

        if (last < 0) {
            return null
        }

        val party = (if (group) title else messages[last].sender) ?: return null

        if (party.isBlank()) {
            return null
        }

        val texts = messages.subList(0, last + 1).map { message ->
            TextMessage(
                MessageSource.NOTIFICATION,
                if (message.sender == null) Direction.OUT else Direction.IN,
                party,
                message.text,
                maxOf(0L, message.timeMs),
            )
        }

        return HeardText(texts.last(), texts.dropLast(1).takeLast(PhoneAlert.MOST_BEFORE))
    }
}
