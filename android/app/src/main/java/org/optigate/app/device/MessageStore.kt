package org.optigate.app.device

import android.content.Context
import android.content.SharedPreferences
import org.json.JSONArray
import org.json.JSONException
import org.optigate.app.core.MessageArrivals
import org.optigate.app.core.MessageReceipt
import org.optigate.app.core.PhoneMessage

/**
 * A parent's recent messages for the Messages card (internal #532), which of
 * them were already shown as a notification and read, and what the box
 * hasn't been told yet. Used only from Phone's work thread, so each
 * read-then-write is whole.
 */
class MessageStore(context: Context) {

    private val preferences: SharedPreferences =
        context.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    /** Newest first; a copy that can't be read is treated as none, and the next fetch brings them back. */
    fun recent(): List<PhoneMessage> {
        val text = preferences.getString(RECENT, null) ?: return emptyList()

        return try {
            PhoneMessage.listFrom(JSONArray(text))
        } catch (e: JSONException) {
            emptyList()
        } catch (e: IllegalArgumentException) {
            emptyList()
        }
    }

    /** The box's list replaces the last; the shown and read marks keep only its messages, so they stay small. */
    fun saveRecent(messages: List<PhoneMessage>) {
        val kept = messages.map { it.id }.toSet()

        preferences.edit()
            .putString(RECENT, PhoneMessage.toJson(messages).toString())
            .putStringSet(SHOWN, ids(SHOWN).intersect(kept).toStrings())
            .putStringSet(READ, ids(READ).intersect(kept).toStrings())
            .commit()
    }

    fun shown(): Set<Long> = ids(SHOWN)

    fun read(): Set<Long> = ids(READ)

    /** A fetch's outcome: what was shown now, and what the box hears was delivered or blocked. */
    fun arrived(arrivals: MessageArrivals) {
        preferences.edit()
            .putStringSet(SHOWN, (ids(SHOWN) + arrivals.show.map { it.id }).toStrings())
            .putStringSet(DELIVERED, (ids(DELIVERED) + arrivals.delivered).toStrings())
            .putStringSet(BLOCKED, (ids(BLOCKED) + arrivals.blocked).toStrings())
            .commit()
    }

    /** Opened or dismissed by the child: the box hears they were read. */
    fun markRead(read: Collection<Long>) {
        preferences.edit()
            .putStringSet(READ, (ids(READ) + read).toStrings())
            .putStringSet(OPENED, (ids(OPENED) + read).toStrings())
            .commit()
    }

    /** What the box hasn't been told yet. */
    fun receipt(): MessageReceipt = MessageReceipt(ids(DELIVERED), ids(OPENED), ids(BLOCKED))

    /** The box heard `receipt`; anything marked since stays for the next one. */
    fun sent(receipt: MessageReceipt) {
        preferences.edit()
            .putStringSet(DELIVERED, (ids(DELIVERED) - receipt.delivered).toStrings())
            .putStringSet(OPENED, (ids(OPENED) - receipt.opened).toStrings())
            .putStringSet(BLOCKED, (ids(BLOCKED) - receipt.blocked).toStrings())
            .commit()
    }

    fun clear() {
        preferences.edit().clear().commit()
    }

    private fun ids(key: String): Set<Long> =
        preferences.getStringSet(key, emptySet()).orEmpty().mapNotNull { it.toLongOrNull() }.toSet()

    private fun Set<Long>.toStrings(): Set<String> = mapTo(HashSet()) { it.toString() }

    private companion object {
        const val FILE = "messages"
        const val RECENT = "recent"
        const val SHOWN = "shown"
        const val READ = "read"
        const val DELIVERED = "delivered"
        const val OPENED = "opened"
        const val BLOCKED = "blocked"
    }
}
