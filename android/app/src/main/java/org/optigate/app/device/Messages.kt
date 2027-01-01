package org.optigate.app.device

import android.util.Log
import java.io.IOException
import org.json.JSONException
import org.optigate.app.core.BoxError
import org.optigate.app.core.InParts
import org.optigate.app.core.MessageArrivals
import org.optigate.app.core.MessageReceipt
import org.optigate.app.core.PhoneMessage

/**
 * A parent's messages on the phone (internal #532): fetched when the box says
 * some are waiting, each new one shown as a notification, and the box told
 * which were shown, which couldn't be (notifications off) and which the
 * child read. A failure here is retried at
 * the next check-in and doesn't stop the rest of it.
 */
class Messages(
    private val store: MessageStore,
    private val notices: MessageNotices,
    private val link: BoxLink,
) {

    /** After each heartbeat; `waiting` from its policy, `full` fetches regardless. */
    fun check(enrolment: Enrolment, waiting: Boolean, full: Boolean) {
        if (waiting || full) {
            loggingFailures { fetch(enrolment) }
        }

        // On its own: messages that can't be fetched don't keep back what the child read.
        loggingFailures { tellBox(enrolment) }
    }

    private fun loggingFailures(step: () -> Unit) {
        try {
            step()
        } catch (e: IOException) {
            Log.i(TAG, "messages couldn't be fetched, or the box told of them", e)
        } catch (e: BoxError) {
            Log.w(TAG, "the box refused the messages request", e)
        } catch (e: JSONException) {
            Log.w(TAG, "the box's messages couldn't be read", e)
        } catch (e: IllegalArgumentException) {
            Log.w(TAG, "the box sent a message the app can't show", e)
        }
    }

    /** The recent messages for the Messages card, newest first. */
    fun recent(): List<PhoneMessage> = store.recent()

    /** The child opened or dismissed these; the box hears at the next check-in. */
    fun read(ids: Collection<Long>) {
        val unread = ids - store.read()

        if (unread.isNotEmpty()) {
            store.markRead(unread)
            notices.cancel(unread)
        }
    }

    /** Management is being removed. */
    fun lift() {
        notices.clear()
        store.clear()
    }

    private fun fetch(enrolment: Enrolment) {
        val answer = link.to(enrolment).get(BoxLink.MESSAGES) ?: throw IOException(EMPTY)
        val messages = PhoneMessage.listFrom(answer)
        val arrivals = MessageArrivals.of(messages, store.shown(), notices.canShow())

        store.saveRecent(messages)
        arrivals.show.forEach { notices.show(it) }
        store.arrived(arrivals)
    }

    private fun tellBox(enrolment: Enrolment) {
        val parts = InParts<MessageReceipt.Mark>(
            MessageReceipt.MAX_PER_REQUEST,
            { marks ->
                val receipt = MessageReceipt.of(marks)

                link.to(enrolment).post(BoxLink.MESSAGES, receipt.body())
                store.sent(receipt)
            },
            { failure -> Log.w(TAG, "the box didn't take what became of its messages", failure) },
        )

        parts.send(store.receipt().marks())
    }

    private companion object {
        const val TAG = "OptiGate"
        const val EMPTY = "The box sent an empty answer."
    }
}
