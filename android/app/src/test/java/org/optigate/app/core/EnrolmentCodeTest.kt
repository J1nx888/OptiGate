package org.optigate.app.core

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class EnrolmentCodeTest {

    private val fingerprint = "7b9df679bd9a0b7e9e17ffc05a528162c67ee2feef58bcd090615c9b1434d8f0"

    private val token = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-abcd"

    private fun qr(change: JSONObject.() -> Unit = {}): String =
        JSONObject()
            .put("v", 1)
            .put("host", "optigate.home")
            .put("address", "192.168.1.200")
            .put("ca", fingerprint)
            .put("token", token)
            .apply(change)
            .toString()

    @Test
    fun readsTheDashboardsCode() {
        val code = EnrolmentCode.parse(qr())

        assertEquals("optigate.home", code.host)
        assertEquals("192.168.1.200", code.address)
        assertEquals(fingerprint, code.caSha256)
        assertEquals(token, code.token)
    }

    @Test
    fun acceptsUppercaseNamesAndFingerprints() {
        val code = EnrolmentCode.parse(qr {
            put("host", "OptiGate.Home")
            put("ca", fingerprint.uppercase())
        })

        assertEquals("optigate.home", code.host)
        assertEquals(fingerprint, code.caSha256)
    }

    @Test
    fun refusesSomethingThatIsntACode() {
        assertThrows(EnrolmentCode.Unreadable::class.java) { EnrolmentCode.parse("https://example.com") }
    }

    @Test
    fun refusesAnotherVersion() {
        assertThrows(EnrolmentCode.Unreadable::class.java) { EnrolmentCode.parse(qr { put("v", 2) }) }
    }

    @Test
    fun refusesAMissingField() {
        assertThrows(EnrolmentCode.Unreadable::class.java) { EnrolmentCode.parse(qr { remove("token") }) }
    }

    @Test
    fun refusesAnAddressThatIsntIpv4() {
        assertThrows(EnrolmentCode.Unreadable::class.java) {
            EnrolmentCode.parse(qr { put("address", "box.example") })
        }
        assertThrows(EnrolmentCode.Unreadable::class.java) {
            EnrolmentCode.parse(qr { put("address", "192.168.1.256") })
        }
    }

    @Test
    fun refusesAShortFingerprintOrToken() {
        assertThrows(EnrolmentCode.Unreadable::class.java) {
            EnrolmentCode.parse(qr { put("ca", fingerprint.drop(1)) })
        }
        assertThrows(EnrolmentCode.Unreadable::class.java) {
            EnrolmentCode.parse(qr { put("token", "short") })
        }
    }

    @Test
    fun refusesAHostWithPathCharacters() {
        assertThrows(EnrolmentCode.Unreadable::class.java) {
            EnrolmentCode.parse(qr { put("host", "optigate.home/evil") })
        }
    }
}
