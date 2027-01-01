package org.optigate.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class CaCertificateTest {

    // `openssl x509 -in test-ca.pem -outform der | sha256sum`
    private val fingerprint = "7b9df679bd9a0b7e9e17ffc05a528162c67ee2feef58bcd090615c9b1434d8f0"

    private fun resource(name: String): ByteArray =
        checkNotNull(javaClass.getResourceAsStream("/$name")).use { it.readBytes() }

    @Test
    fun itsFingerprintIsTheDersSha256() {
        assertEquals(fingerprint, CaCertificate(resource("test-ca.pem")).sha256())
    }

    @Test
    fun matchesItsPin() {
        CaCertificate(resource("test-ca.pem")).pinnedTo(fingerprint)
    }

    @Test
    fun refusesAnotherPin() {
        assertThrows(CaCertificate.Untrusted::class.java) {
            CaCertificate(resource("test-ca.pem")).pinnedTo(fingerprint.reversed())
        }
    }

    @Test
    fun refusesACertificateThatIsntACa() {
        assertThrows(CaCertificate.Untrusted::class.java) { CaCertificate(resource("test-leaf.pem")) }
    }

    @Test
    fun refusesSomethingThatIsntACertificate() {
        assertThrows(CaCertificate.Untrusted::class.java) { CaCertificate("not a certificate".toByteArray()) }
    }
}
