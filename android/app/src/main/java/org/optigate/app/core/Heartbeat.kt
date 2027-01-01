package org.optigate.app.core

import org.json.JSONArray
import org.json.JSONObject

/** What the app reports every few minutes (POST /managed/api/v1/heartbeat). */
class Heartbeat(
    private val alwaysOn: Boolean,
    private val lockdown: Boolean,
    private val policyVersion: Int,
    private val appVersion: String,
    private val batteryPercent: Int,
    private val batteryUnrestricted: Boolean,
    private val dozeExempt: Boolean,
    private val phoneTimeMs: Long,
    private val uptimeSeconds: Long,
    /** The reports that failed since the last that reached the box (internal #513). */
    private val missed: MissedReports,
    /** The phone's location while sharing is on (internal #532), otherwise null. */
    private val location: LocationReport?,
    /** Whether USB debugging is open right now (internal #549). */
    private val debugging: Boolean,
    /** How safety scanning stands (internal #534); null before the first unlock after a restart, when it can't be told. */
    private val safety: SafetyReport?,
    /** How the app's updates go on this phone (internal #599). */
    private val update: UpdateReport,
    /** The newest emergency bypasses, the active one first. */
    private val bypasses: List<Bypass> = emptyList(),
    /** The phone's address on its Wi-Fi, or null off Wi-Fi: how the box knows it at home on a randomized MAC. */
    private val wifiAddress: String? = null,
    /** Single-app mode while it is on, or the last time it ended (internal #716); null: never used. */
    private val singleApp: SingleApp? = null,
) {

    init {
        require(policyVersion >= 0) { "negative policy version" }
        require(appVersion.isNotEmpty() && appVersion.length <= MAX_VERSION) { "bad app version" }
        require(batteryPercent in 0..FULL_BATTERY) { "battery out of range" }
        require(phoneTimeMs >= 0 && uptimeSeconds >= 0) { "negative time" }
    }

    fun protected(): Boolean = alwaysOn && lockdown

    fun body(): ByteArray {
        val json = JSONObject()
            .put("always_on", alwaysOn)
            .put("lockdown", lockdown)
            .put("policy_version", policyVersion)
            .put("app_version", appVersion)
            .put("battery_percent", batteryPercent)
            .put("battery_unrestricted", batteryUnrestricted)
            .put("doze_exempt", dozeExempt)
            .put("phone_time_ms", phoneTimeMs)
            .put("uptime_seconds", uptimeSeconds)
            .put("debugging", debugging)

        if (missed.any()) {
            json.put("missed_count", missed.count)
                .put("missed_since_ms", missed.sinceMs)
                .put("missed_reason", missed.reason)
        }

        location?.addTo(json)
        safety?.addTo(json)
        update.addTo(json)

        if (bypasses.isNotEmpty()) {
            json.put("bypasses", JSONArray(bypasses.map { it.toJson() }))
        }

        wifiAddress?.let { json.put("wifi_address", it) }
        singleApp?.let { json.put("single_app", it.toJson()) }

        return json.toString().toByteArray(Charsets.UTF_8)
    }

    private companion object {
        const val MAX_VERSION = 32
        const val FULL_BATTERY = 100
    }
}
