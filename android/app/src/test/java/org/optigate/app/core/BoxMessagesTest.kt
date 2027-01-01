package org.optigate.app.core

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Test

/** The JSON the app sends and reads, against docs/dashboard/api.md "Managed phones". */
class BoxMessagesTest {

    private val enrolAnswer = JSONObject(
        """{"address": "10.77.0.5", "resolver": "10.77.0.1", "box_public_key": "Qk9YS0VZ",
            "endpoint": "home.example.net:51820", "mtu": 1420, "keepalive_seconds": 25,
            "policy": {"version": 1, "remove": false}}"""
    )

    @Test
    fun theTunnelConfigurationMatchesTheBoxsPhoneConfig() {
        val text = TunnelSettings.from(enrolAnswer).configText("UFJJVkFURQ==")

        val expected = listOf(
            "[Interface]",
            "PrivateKey = UFJJVkFURQ==",
            "Address = 10.77.0.5/32",
            "DNS = 10.77.0.1",
            "MTU = 1420",
            "",
            "[Peer]",
            "PublicKey = Qk9YS0VZ",
            "Endpoint = home.example.net:51820",
            "AllowedIPs = 0.0.0.0/0, ::/0",
            "PersistentKeepalive = 25",
            "",
        ).joinToString("\n")

        assertEquals(expected, text)
    }

    @Test
    fun storedTunnelSettingsReadBack() {
        val stored = TunnelSettings.from(enrolAnswer).toJson()

        assertEquals(
            TunnelSettings.from(enrolAnswer).configText("K"),
            TunnelSettings.from(stored).configText("K"),
        )
    }

    @Test
    fun refusesAnMtuOutOfRange() {
        assertThrows(IllegalArgumentException::class.java) {
            TunnelSettings.from(JSONObject(enrolAnswer.toString()).put("mtu", 9000))
        }
    }

    @Test
    fun readsThePolicy() {
        val policy = BoxPolicy.from(enrolAnswer.getJSONObject("policy"))

        assertEquals(1, policy.version)
        assertFalse(policy.remove)
    }

    @Test
    fun anOlderBoxsPolicyMeansNoLimits() {
        val policy = BoxPolicy.from(enrolAnswer.getJSONObject("policy"))
        val newer = BoxPolicy.from(enrolAnswer.getJSONObject("policy").put("limits", "0123456789abcdef"))

        assertEquals(LimitPlan.NONE, policy.limits)
        assertEquals("0123456789abcdef", newer.limits)
    }

    @Test
    fun thePolicyNamesTheAppVersionOnOffer() {
        val older = BoxPolicy.from(enrolAnswer.getJSONObject("policy"))
        val none = BoxPolicy.from(enrolAnswer.getJSONObject("policy").put("app", JSONObject.NULL))
        val offered = BoxPolicy.from(enrolAnswer.getJSONObject("policy").put("app", 18))

        assertNull(older.app)
        assertNull(none.app)
        assertEquals(18L, offered.app)
    }

    @Test
    fun theHeartbeatCarriesEveryFieldTheBoxRequires() {
        val heartbeat = Heartbeat(
            alwaysOn = true,
            lockdown = false,
            policyVersion = 1,
            appVersion = "0.1.7",
            batteryPercent = 80,
            batteryUnrestricted = true,
            dozeExempt = false,
            phoneTimeMs = 1_700_000_000_000,
            uptimeSeconds = 3_600,
            missed = MissedReports.NONE,
            location = null,
            debugging = false,
            safety = SafetyReport.OFF,
            update = UpdateReport(null, UpdateRoom(0)),
        )

        val json = JSONObject(String(heartbeat.body(), Charsets.UTF_8))

        assertEquals(
            setOf(
                "always_on", "lockdown", "policy_version", "app_version", "battery_percent",
                "battery_unrestricted", "doze_exempt", "phone_time_ms", "uptime_seconds", "debugging",
                "safety_state", "safety_reasons", "update_max_bytes",
            ),
            json.keys().asSequence().toSet(),
        )
        assertFalse(json.getBoolean("lockdown"))
        assertEquals(1_700_000_000_000, json.getLong("phone_time_ms"))
        assertFalse(heartbeat.protected())
    }

    /** Before the first unlock after a restart nothing about scanning can be told: the box changes nothing. */
    @Test
    fun aHeartbeatBeforeTheFirstUnlockSaysNothingAboutScanning() {
        val heartbeat = Heartbeat(
            alwaysOn = true,
            lockdown = true,
            policyVersion = 1,
            appVersion = "0.1.7",
            batteryPercent = 80,
            batteryUnrestricted = true,
            dozeExempt = false,
            phoneTimeMs = 1_700_000_000_000,
            uptimeSeconds = 60,
            missed = MissedReports.NONE,
            location = null,
            debugging = false,
            safety = null,
            update = UpdateReport(null, UpdateRoom(0)),
        )

        val keys = JSONObject(String(heartbeat.body(), Charsets.UTF_8)).keys().asSequence().toSet()

        assertTrue(keys.none { it.startsWith("safety_") })
    }

    @Test
    fun theHeartbeatAfterFailedReportsOnWifiSaysHowManyWhyAndWhere() {
        val heartbeat = Heartbeat(
            alwaysOn = true,
            lockdown = true,
            policyVersion = 1,
            appVersion = "0.1.42",
            batteryPercent = 80,
            batteryUnrestricted = true,
            dozeExempt = true,
            phoneTimeMs = 1_700_000_600_000,
            uptimeSeconds = 3_600,
            missed = MissedReports.NONE.plus("offline", 1_700_000_000_000).plus("timed out", 1_700_000_300_000),
            location = null,
            debugging = false,
            safety = SafetyReport.OFF,
            update = UpdateReport(null, UpdateRoom(0)),
            wifiAddress = "192.168.1.15",
        )

        val json = JSONObject(String(heartbeat.body(), Charsets.UTF_8))

        assertEquals("192.168.1.15", json.getString("wifi_address"))
        assertEquals(2, json.getInt("missed_count"))
        assertEquals(1_700_000_000_000, json.getLong("missed_since_ms"))
        assertEquals("timed out", json.getString("missed_reason"))
    }

    @Test
    fun readsTheBoxsErrorEnvelope() {
        val error = BoxError.from(403, """{"error": {"code": "managed.unknown_phone", "text": "No.", "params": {}}}""")

        assertEquals(403, error.status)
        assertEquals("managed.unknown_phone", error.code)
    }

    @Test
    fun anErrorWithoutTheEnvelopeKeepsItsStatus() {
        val error = BoxError.from(502, "<html>Bad gateway</html>")

        assertEquals(502, error.status)
        assertEquals("http.unexpected", error.code)
    }
}
