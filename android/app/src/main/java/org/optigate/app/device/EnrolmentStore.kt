package org.optigate.app.device

import android.content.Context
import android.content.SharedPreferences
import org.json.JSONObject
import org.optigate.app.core.CaCertificate
import org.optigate.app.core.TunnelSettings

/** Reads and writes the Enrolment in the app's private storage. */
class EnrolmentStore(context: Context) {

    private val preferences: SharedPreferences =
        context.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    fun load(): Enrolment? {
        val host = preferences.getString(HOST, null) ?: return null

        return Enrolment(
            host = host,
            address = preferences.getString(ADDRESS, null) ?: return null,
            ca = CaCertificate((preferences.getString(CA, null) ?: return null).toByteArray(Charsets.US_ASCII)),
            tunnel = TunnelSettings.from(JSONObject(preferences.getString(TUNNEL, null) ?: return null)),
            policyVersion = preferences.getInt(POLICY_VERSION, 0),
            setupFinished = preferences.getBoolean(SETUP_FINISHED, false),
        )
    }

    fun save(enrolment: Enrolment) {
        val written = preferences.edit()
            .putString(HOST, enrolment.host)
            .putString(ADDRESS, enrolment.address)
            .putString(CA, enrolment.ca.pem)
            .putString(TUNNEL, enrolment.tunnel.toJson().toString())
            .putInt(POLICY_VERSION, enrolment.policyVersion)
            .putBoolean(SETUP_FINISHED, enrolment.setupFinished)
            .commit()

        check(written) { "the enrolment wasn't saved" }
    }

    fun lastRequestMs(): Long = preferences.getLong(LAST_REQUEST_MS, 0)

    fun saveLastRequestMs(timeMs: Long) {
        preferences.edit().putLong(LAST_REQUEST_MS, timeMs).apply()
    }

    /** The held connection keeps its own request order (internal #532). */
    fun lastWaitMs(): Long = preferences.getLong(LAST_WAIT_MS, 0)

    fun saveLastWaitMs(timeMs: Long) {
        preferences.edit().putLong(LAST_WAIT_MS, timeMs).apply()
    }

    fun clear() {
        preferences.edit().clear().commit()
    }

    private companion object {
        const val FILE = "enrolment"
        const val HOST = "host"
        const val ADDRESS = "address"
        const val CA = "ca_pem"
        const val TUNNEL = "tunnel"
        const val POLICY_VERSION = "policy_version"
        const val SETUP_FINISHED = "setup_finished"
        const val LAST_REQUEST_MS = "last_request_ms"
        const val LAST_WAIT_MS = "last_wait_ms"
    }
}
