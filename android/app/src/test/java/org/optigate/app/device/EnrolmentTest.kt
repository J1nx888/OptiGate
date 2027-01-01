package org.optigate.app.device

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertSame
import org.junit.Test
import org.optigate.app.core.BoxPolicy
import org.optigate.app.core.CaCertificate
import org.optigate.app.core.TunnelSettings

/** The box's name and home address follow the policy (internal #819). */
class EnrolmentTest {

    private val enrolment = Enrolment(
        host = "optigate.home",
        address = "192.168.1.200",
        ca = CaCertificate(checkNotNull(javaClass.getResourceAsStream("/test-ca.pem")).use { it.readBytes() }),
        tunnel = TunnelSettings.from(
            JSONObject(
                """{"address": "10.77.0.5", "resolver": "10.77.0.1", "box_public_key": "Qk9YS0VZ",
                    "endpoint": "home.example.net:51820", "mtu": 1420, "keepalive_seconds": 25}"""
            )
        ),
        policyVersion = 1,
        setupFinished = true,
    )

    private fun policy(box: String, version: Int = 1): BoxPolicy =
        BoxPolicy.from(JSONObject("""{"version": $version, "remove": false, "box": $box}"""))

    @Test
    fun aPolicyThatChangesNothingKeepsTheSameEnrolment() {
        assertSame(enrolment, enrolment.following(policy("null")))
        assertSame(enrolment, enrolment.following(policy("""{"host": "optigate.home", "address": "192.168.1.200"}""")))
        assertSame(enrolment, enrolment.following(policy("""{"host": "", "address": "not an address"}""")))
    }

    @Test
    fun aNewNameAndHomeAddressAreKept() {
        val moved = enrolment.following(policy("""{"host": "family.home", "address": "192.168.1.201"}"""))

        assertEquals("family.home", moved.host)
        assertEquals(listOf("192.168.1.201", "10.77.0.1"), moved.addresses())
        assertEquals(true, moved.setupFinished)
        assertEquals(1, moved.policyVersion)
    }

    @Test
    fun aNewPolicyVersionKeepsTheBoxsPlace() {
        val raised = enrolment.following(policy("null", version = 2))

        assertEquals(2, raised.policyVersion)
        assertEquals("optigate.home", raised.host)
        assertEquals(listOf("192.168.1.200", "10.77.0.1"), raised.addresses())
    }
}
