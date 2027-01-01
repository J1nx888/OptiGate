package org.optigate.app.device

import android.app.Notification
import androidx.core.app.NotificationCompat
import androidx.core.app.Person
import org.optigate.app.core.NotificationText
import org.optigate.app.core.NotifiedMessage

/**
 * A Google Messages notification's conversation (internal #535), as its
 * messaging style holds it: the child's own messages have no sender. Null
 * for a notification without one.
 */
object MessagesNotification {

    fun of(notification: Notification): NotificationText? {
        val style = NotificationCompat.MessagingStyle.extractMessagingStyleFromNotification(notification) ?: return null

        val messages = style.messages.mapNotNull { message ->
            message.text?.toString()?.let { text ->
                NotifiedMessage(sender(message.person, style.user), text, message.timestamp)
            }
        }

        return NotificationText(style.conversationTitle?.toString(), style.isGroupConversation, messages)
    }

    /** Null for the child: no person, or the style's own user. */
    private fun sender(person: Person?, user: Person): String? {
        if (person == null) {
            return null
        }

        val name = person.name?.toString()
        val child = (person.key != null && person.key == user.key) || (name != null && name == user.name?.toString())

        return if (child) null else name?.takeIf { it.isNotBlank() }
    }
}
