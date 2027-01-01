package org.optigate.app.core

import java.io.File
import org.json.JSONObject

/** The OptiGate app release the box offers (`GET /managed/api/v1/app`). */
class AppRelease(
    val versionCode: Long,
    val versionName: String,
    val sha256: String,
    val size: Long,
) {

    init {
        require(versionCode > 0) { "the offered version must be positive" }
        require(size > 0) { "the offered app is empty" }
        require(SHA256.matches(sha256)) { "the offered SHA-256 isn't one" }
    }

    fun isNewerThan(installedVersion: Long): Boolean = versionCode > installedVersion

    /** The downloaded file is the one the box offered. */
    fun matches(apk: File): Boolean =
        apk.length() == size && Sha256.of(apk).toString() == sha256

    companion object {
        private val SHA256 = Regex("[0-9a-f]{64}")

        /** The box's answer `{"release": null | {...}}`; null when nothing is on offer. */
        fun from(answer: JSONObject): AppRelease? {
            val release = answer.optJSONObject("release") ?: return null

            return AppRelease(
                versionCode = release.getLong("version_code"),
                versionName = release.getString("version_name"),
                sha256 = release.getString("sha256"),
                size = release.getLong("size"),
            )
        }
    }
}
