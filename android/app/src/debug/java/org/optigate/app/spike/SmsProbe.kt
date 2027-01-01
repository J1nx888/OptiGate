package org.optigate.app.spike

import android.content.ContentResolver
import android.net.Uri
import android.provider.Telephony
import org.json.JSONObject

/**
 * Counts the rows in Android's SMS and MMS tables and the newest date in
 * each, never the content (design note 12.2 #7): send a test RCS message
 * and see whether the counts move.
 */
class SmsProbe(private val resolver: ContentResolver) {

    fun counts(): JSONObject =
        try {
            JSONObject()
                .put("sms", count(Telephony.Sms.CONTENT_URI))
                .put("smsNewestMs", newest(Telephony.Sms.CONTENT_URI, Telephony.Sms.DATE))
                .put("mms", count(Telephony.Mms.CONTENT_URI))
                .put("mmsNewestSeconds", newest(Telephony.Mms.CONTENT_URI, Telephony.Mms.DATE))
        } catch (refused: SecurityException) {
            JSONObject().put("error", "no READ_SMS")
        }

    private fun count(uri: Uri): Int =
        resolver.query(uri, arrayOf(Telephony.BaseMmsColumns._ID), null, null, null)?.use { it.count } ?: 0

    private fun newest(uri: Uri, column: String): Long =
        resolver.query(uri, arrayOf(column), null, null, "$column DESC")?.use { rows ->
            if (rows.moveToFirst()) rows.getLong(0) else 0L
        } ?: 0L
}
