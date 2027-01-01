package org.optigate.app.ui

import android.content.Context
import android.text.format.DateUtils
import org.optigate.app.R
import org.optigate.app.core.PhoneMessage

/**
 * A parent's recent messages (internal #532). Each message's text can be
 * selected in part, and its Copy button copies all of it (internal #569).
 */
class MessagesCard(private val context: Context, private val clipboard: MessageClipboard) {

    fun addTo(column: Column, messages: List<PhoneMessage>) {
        column.card {
            heading(context.getString(R.string.messages_card_title))

            for (message in messages) {
                caption(context.getString(R.string.messages_from, message.sender, DateUtils.getRelativeTimeSpanString(message.sentMs)))
                text(message.text, selectable = true)
                endAction(copyAction(message))
            }
        }
    }

    private fun copyAction(message: PhoneMessage): Column.Action =
        Column.Action(
            context.getString(R.string.messages_copy),
            context.getString(R.string.messages_copy_description, message.sender),
        ) { clipboard.copy(message.text) }
}
