package org.optigate.app.core

import com.wireguard.config.Config
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** The apps outside the tunnel, as the tunnel library reads them. */
class OutsideAppsTest {

    // Thirty-two zero bytes: the library accepts them as a key.
    private val key = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="

    private val settings = TunnelSettings.from(
        JSONObject(
            """{"address": "10.77.0.5", "resolver": "10.77.0.1", "box_public_key": "$key",
                "endpoint": "192.168.1.200:51820", "mtu": 1420, "keepalive_seconds": 25}"""
        )
    )

    @Test
    fun androidAutoIsOutsideWhereItIsInstalled() {
        assertEquals(setOf(OutsideApps.ANDROID_AUTO), OutsideApps { true }.present())
        assertEquals(emptySet<String>(), OutsideApps { false }.present())
    }

    @Test
    fun theTunnelExcludesOnlyTheOutsideApps() {
        val tunnel = parsed(TunnelScope.Everything, setOf(OutsideApps.ANDROID_AUTO)).`interface`

        assertEquals(setOf(OutsideApps.ANDROID_AUTO), tunnel.excludedApplications)
        assertTrue(tunnel.includedApplications.isEmpty())
    }

    @Test
    fun theNarrowTunnelOfABypassExcludesThemToo() {
        val scope = TunnelScope.BoxOnly("192.168.1.200")

        assertEquals(setOf("a.b", "c.d"), parsed(scope, setOf("a.b", "c.d")).`interface`.excludedApplications)
    }

    @Test
    fun withoutOutsideAppsTheConfigurationNamesNone() {
        assertFalse(settings.configText(key).contains("ExcludedApplications"))
        assertTrue(parsed(TunnelScope.Everything, emptySet()).`interface`.excludedApplications.isEmpty())
    }

    private fun parsed(scope: TunnelScope, outside: Set<String>): Config =
        Config.parse(settings.configText(key, scope, outside).byteInputStream())
}
