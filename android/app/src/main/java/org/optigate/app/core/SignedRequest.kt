package org.optigate.app.core

/**
 * One request as the box checks its signature (dashboard/services/
 * managed_devices.py, SignedRequest): the method, the path, the phone's
 * clock in milliseconds and the body's SHA-256, one per line.
 */
class SignedRequest(
    val method: String,
    val path: String,
    val timeMs: Long,
    val body: ByteArray,
) {

    init {
        require(method in METHODS) { "unknown method" }
        require(path.startsWith(API_PREFIX)) { "not an app API path" }
        require(timeMs > 0) { "no time" }
    }

    fun message(): ByteArray =
        listOf(method, path, timeMs.toString(), Sha256(body).toString())
            .joinToString(separator = "\n")
            .toByteArray(Charsets.UTF_8)

    companion object {
        const val TIME_HEADER = "X-OptiGate-Time"
        const val SIGNATURE_HEADER = "X-OptiGate-Signature"
        const val API_PREFIX = "/managed/api/v1/"

        private val METHODS = setOf("GET", "POST", "PUT")
    }
}
