package org.optigate.app.core

import org.json.JSONException
import org.json.JSONObject

/**
 * The dashboard's one-time enrolment QR code (docs/dashboard/api.md,
 * "Managed phones"): the box's name and home address, its CA certificate's
 * SHA-256 and a single-use token.
 */
class EnrolmentCode(
    val host: String,
    val address: String,
    val caSha256: String,
    val token: String,
) {

    init {
        require(HOST.matches(host)) { "bad host" }
        require(IPV4.matches(address)) { "bad address" }
        require(SHA256_HEX.matches(caSha256)) { "bad CA fingerprint" }
        require(TOKEN.matches(token)) { "bad token" }
    }

    class Unreadable(message: String) : Exception(message)

    companion object {
        const val VERSION = 1

        // The box makes 43-character tokens and refuses ones over 128 (managed_api.MAX_TOKEN).
        private const val MIN_TOKEN = 16
        private const val MAX_TOKEN = 128

        val HOST = Regex("^(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$")

        /** A dotted IPv4 address; the box's home address must be one. */
        val IPV4 = Regex("^((25[0-5]|2[0-4]\\d|1\\d\\d|[1-9]?\\d)\\.){3}(25[0-5]|2[0-4]\\d|1\\d\\d|[1-9]?\\d)$")
        private val SHA256_HEX = Regex("^[0-9a-f]{64}$")
        private val TOKEN = Regex("^[A-Za-z0-9_-]{$MIN_TOKEN,$MAX_TOKEN}$")

        fun parse(text: String): EnrolmentCode {
            val json = try {
                JSONObject(text)
            } catch (e: JSONException) {
                throw Unreadable("This isn't an OptiGate enrolment code.")
            }

            if (json.optInt("v", -1) != VERSION) {
                throw Unreadable("This enrolment code is from a different version of OptiGate.")
            }

            return try {
                EnrolmentCode(
                    host = json.getString("host").lowercase(),
                    address = json.getString("address"),
                    caSha256 = json.getString("ca").lowercase(),
                    token = json.getString("token"),
                )
            } catch (e: JSONException) {
                throw Unreadable("This enrolment code is incomplete.")
            } catch (e: IllegalArgumentException) {
                throw Unreadable("This enrolment code is damaged.")
            }
        }
    }
}
