package org.optigate.app.device

import android.content.Context
import android.database.Cursor
import android.net.Uri
import android.provider.ContactsContract
import android.provider.Telephony
import org.optigate.app.core.Direction
import org.optigate.app.core.MessageSource
import org.optigate.app.core.TextMessage

/**
 * The phone's SMS and MMS databases (internal #535, design note 11.1), which
 * Google Messages keeps for plain texts, received and sent; RCS texts
 * aren't in them and are read off the screen and notifications instead.
 * Who a text was with is the contact's name, or the number. Read only
 * while the SMS permissions are granted.
 */
class SmsStore(private val context: Context) {

    enum class Kind { SMS, MMS }

    /** A text as its database row holds it. */
    class Stored(val kind: Kind, val id: Long, val thread: Long, val message: TextMessage)

    private val resolver = context.contentResolver

    /** The newest row's id, 0 for none. */
    fun newest(kind: Kind): Long =
        resolver.query(uri(kind), ID_ONLY, null, null, "${Telephony.BaseMmsColumns._ID} DESC")?.use {
            if (it.moveToFirst()) it.getLong(0) else NONE
        } ?: NONE

    /** Texts with an id past `afterId`, up to `throughId` and from `fromMs` when given, oldest first, at most `most`. */
    fun after(kind: Kind, afterId: Long, most: Int, throughId: Long? = null, fromMs: Long? = null): List<Stored> {
        val where = mutableListOf("${Telephony.BaseMmsColumns._ID} > ?")
        val arguments = mutableListOf(afterId.toString())

        if (throughId != null) {
            where.add("${Telephony.BaseMmsColumns._ID} <= ?")
            arguments.add(throughId.toString())
        }

        if (fromMs != null) {
            where.add("${dateColumn(kind)} >= ?")
            arguments.add(dateValue(kind, fromMs).toString())
        }

        return read(kind, where.joinToString(" AND "), arguments, "${Telephony.BaseMmsColumns._ID} ASC", most)
    }

    /** The texts before this one in its conversation, oldest first. */
    fun before(stored: Stored, most: Int): List<TextMessage> =
        around(stored, most, "<", "DESC").reversed()

    /** The texts after this one in its conversation, oldest first. */
    fun following(stored: Stored, most: Int): List<TextMessage> =
        around(stored, most, ">", "ASC")

    /** Both databases, newest or oldest first as `order` says, merged and cut to `most`. */
    private fun around(stored: Stored, most: Int, comparison: String, order: String): List<TextMessage> {
        val texts = Kind.entries.flatMap { kind ->
            val where = "${Telephony.BaseMmsColumns.THREAD_ID} = ? AND ${dateColumn(kind)} $comparison ?"
            val arguments = listOf(stored.thread.toString(), dateValue(kind, stored.message.sentMs).toString())

            read(kind, where, arguments, "${dateColumn(kind)} $order", most).map { it.message }
        }

        val sorted = if (order == "ASC") texts.sortedBy { it.sentMs } else texts.sortedByDescending { it.sentMs }

        return sorted.take(most)
    }

    private fun read(kind: Kind, where: String, arguments: List<String>, order: String, most: Int): List<Stored> {
        val selection = "$where AND ${boxColumn(kind)} IN ($RECEIVED, $SENT)"
        val names = mutableMapOf<String, String>()
        val stored = mutableListOf<Stored>()

        resolver.query(uri(kind), columns(kind), selection, arguments.toTypedArray(), order)?.use { rows ->
            while (stored.size < most && rows.moveToNext()) {
                row(kind, rows, names)?.let { stored.add(it) }
            }
        }

        return stored
    }

    private fun row(kind: Kind, rows: Cursor, names: MutableMap<String, String>): Stored? {
        val id = rows.getLong(0)
        val thread = rows.getLong(1)
        val direction = if (rows.getInt(BOX) == SENT) Direction.OUT else Direction.IN

        val (address, text, sentMs) = when (kind) {
            Kind.SMS -> Triple(rows.getString(ADDRESS), rows.getString(BODY), rows.getLong(DATE))
            Kind.MMS -> Triple(mmsAddress(id, direction), mmsText(id), rows.getLong(DATE) * MS_PER_SECOND)
        }

        if (address.isNullOrBlank() || text.isNullOrBlank()) {
            return null
        }

        val party = names.getOrPut(address) { contactName(address) ?: address }
        val source = if (kind == Kind.SMS) MessageSource.SMS else MessageSource.MMS

        return Stored(kind, id, thread, TextMessage(source, direction, party, text, sentMs))
    }

    /** The sender of a received MMS, or the first one it went to when sent. */
    private fun mmsAddress(id: Long, direction: Direction): String? {
        val type = if (direction == Direction.IN) MMS_FROM else MMS_TO
        val addresses = Uri.parse("content://mms/$id/addr")

        return resolver.query(
            addresses, arrayOf(Telephony.Mms.Addr.ADDRESS), "${Telephony.Mms.Addr.TYPE} = ?", arrayOf(type.toString()), null,
        )?.use { rows ->
            var found: String? = null

            while (found == null && rows.moveToNext()) {
                found = rows.getString(0)?.takeIf { it.isNotBlank() && it != MMS_NO_ADDRESS }
            }

            found
        }
    }

    /** An MMS's words: its text parts, a picture's caption included. */
    private fun mmsText(id: Long): String? =
        resolver.query(
            MMS_PARTS, arrayOf(Telephony.Mms.Part.TEXT), "${Telephony.Mms.Part.MSG_ID} = ? AND ${Telephony.Mms.Part.CONTENT_TYPE} = ?",
            arrayOf(id.toString(), PLAIN_TEXT), null,
        )?.use { rows ->
            val parts = mutableListOf<String>()

            while (rows.moveToNext()) {
                rows.getString(0)?.let { parts.add(it) }
            }

            parts.joinToString("\n").ifBlank { null }
        }

    /** Null without the contacts permission or a contact for this number. */
    private fun contactName(address: String): String? =
        try {
            val lookup = Uri.withAppendedPath(ContactsContract.PhoneLookup.CONTENT_FILTER_URI, Uri.encode(address))

            resolver.query(lookup, arrayOf(ContactsContract.PhoneLookup.DISPLAY_NAME), null, null, null)?.use {
                if (it.moveToFirst()) it.getString(0)?.takeIf { name -> name.isNotBlank() } else null
            }
        } catch (e: SecurityException) {
            null
        } catch (e: IllegalArgumentException) {
            null
        }

    private fun uri(kind: Kind): Uri = if (kind == Kind.SMS) Telephony.Sms.CONTENT_URI else Telephony.Mms.CONTENT_URI

    private fun columns(kind: Kind): Array<String> =
        when (kind) {
            Kind.SMS -> arrayOf(
                Telephony.Sms._ID, Telephony.Sms.THREAD_ID, Telephony.Sms.TYPE, Telephony.Sms.DATE,
                Telephony.Sms.ADDRESS, Telephony.Sms.BODY,
            )
            Kind.MMS -> arrayOf(Telephony.Mms._ID, Telephony.Mms.THREAD_ID, Telephony.Mms.MESSAGE_BOX, Telephony.Mms.DATE)
        }

    private fun boxColumn(kind: Kind): String = if (kind == Kind.SMS) Telephony.Sms.TYPE else Telephony.Mms.MESSAGE_BOX

    private fun dateColumn(kind: Kind): String = if (kind == Kind.SMS) Telephony.Sms.DATE else Telephony.Mms.DATE

    /** An SMS's time is in milliseconds, an MMS's in seconds. */
    private fun dateValue(kind: Kind, ms: Long): Long = if (kind == Kind.SMS) ms else ms / MS_PER_SECOND

    private companion object {
        const val NONE = 0L
        const val MS_PER_SECOND = 1000L

        /** Columns as `columns` lists them. */
        const val BOX = 2
        const val DATE = 3
        const val ADDRESS = 4
        const val BODY = 5

        /** Received and sent alike: Telephony.Sms.MESSAGE_TYPE_INBOX/SENT and Telephony.Mms.MESSAGE_BOX_INBOX/SENT. */
        const val RECEIVED = 1
        const val SENT = 2

        /** PduHeaders.FROM and PduHeaders.TO. */
        const val MMS_FROM = 137
        const val MMS_TO = 151
        const val MMS_NO_ADDRESS = "insert-address-token"
        const val PLAIN_TEXT = "text/plain"

        val ID_ONLY = arrayOf(Telephony.BaseMmsColumns._ID)

        val MMS_PARTS: Uri = Uri.parse("content://mms/part")
    }
}
