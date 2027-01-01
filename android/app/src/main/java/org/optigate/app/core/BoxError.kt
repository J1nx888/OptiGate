package org.optigate.app.core

import org.json.JSONException
import org.json.JSONObject

/** The box refused a request: its HTTP status and error code. */
class BoxError(val status: Int, val code: String, text: String) : Exception(text) {

    companion object {
        /** The phone's clock and the box's are more than 5 minutes apart. */
        const val WRONG_CLOCK = "managed.wrong_clock"

        private const val NO_CODE = "http.unexpected"

        /** The error envelope `{"error": {"code", "text"}}`, or the bare status. */
        fun from(status: Int, body: String): BoxError =
            try {
                val error = JSONObject(body).getJSONObject("error")
                BoxError(status, error.getString("code"), error.optString("text"))
            } catch (e: JSONException) {
                BoxError(status, NO_CODE, "The box answered $status.")
            }
    }
}
