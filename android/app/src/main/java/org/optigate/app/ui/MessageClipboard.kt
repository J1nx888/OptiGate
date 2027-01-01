package org.optigate.app.ui

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.os.Build
import android.widget.Toast
import org.optigate.app.R

/**
 * Puts a parent's message on the clipboard (internal #569): the text only, as
 * plain text. Android 13 and later confirm a copy themselves; earlier
 * versions get a short note from the app.
 */
class MessageClipboard(private val context: Context) {

    private val clipboard = context.getSystemService(ClipboardManager::class.java)

    fun copy(text: CharSequence) {
        clipboard.setPrimaryClip(ClipData.newPlainText(context.getString(R.string.messages_clip_label), text))

        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) {
            Toast.makeText(context, R.string.messages_copied, Toast.LENGTH_SHORT).show()
        }
    }
}
