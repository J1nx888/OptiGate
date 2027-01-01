package org.optigate.app

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import org.optigate.app.core.BoxError

/**
 * "Ask for more time" on a limit notice, for the whole phone or one app.
 * The app's package travels in the intent's data, so each notice's action
 * is its own pending intent.
 */
class LimitReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        val pending = goAsync()
        val app = context.applicationContext as OptiGateApp

        app.phone.askForTime(packageOf(intent)) { failure ->
            Toast.makeText(app, answer(app, failure), Toast.LENGTH_LONG).show()
            pending.finish()
        }
    }

    private fun answer(context: Context, failure: Throwable?): String =
        when (failure) {
            null -> context.getString(R.string.limit_asked)
            is BoxError -> context.getString(R.string.limit_ask_refused, failure.message ?: failure.code)
            else -> context.getString(R.string.limit_ask_offline)
        }

    companion object {
        private const val SCHEME = "optigate-limit"
        private const val WHOLE_PHONE = "phone"

        /** The intent asking for more time in `packageName`, or on the whole phone when null. */
        fun intent(context: Context, packageName: String?): Intent =
            Intent(context, LimitReceiver::class.java)
                .setData(Uri.fromParts(SCHEME, packageName ?: WHOLE_PHONE, null))

        private fun packageOf(intent: Intent): String? =
            intent.data?.schemeSpecificPart?.takeIf { it != WHOLE_PHONE }
    }
}
