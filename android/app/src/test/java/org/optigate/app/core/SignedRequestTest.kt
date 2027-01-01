package org.optigate.app.core

import java.security.KeyPairGenerator
import java.security.Signature
import java.security.spec.ECGenParameterSpec
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class SignedRequestTest {

    // The same lines dashboard/services/managed_devices.py SignedRequest.message() builds.
    @Test
    fun messageMatchesTheBoxs() {
        val request = SignedRequest("POST", "/managed/api/v1/heartbeat", 1_700_000_000_123, "{\"a\":1}".toByteArray())

        val expected = "POST\n/managed/api/v1/heartbeat\n1700000000123\n" +
            "015abd7f5cc57a2dd94b7590f04ad8084273905ee33ec5cebeae62276a97f862"

        assertEquals(expected, String(request.message(), Charsets.UTF_8))
    }

    @Test
    fun theMethodsTheBoxTakesAreSigned() {
        listOf("GET", "POST", "PUT").forEach { method ->
            val message = String(SignedRequest(method, "/managed/api/v1/safety/media/a-1/0", 1, ByteArray(0)).message(), Charsets.UTF_8)

            assertTrue(message.startsWith("$method\n/managed/api/v1/safety/media/a-1/0\n"))
        }

        assertThrows(IllegalArgumentException::class.java) { SignedRequest("DELETE", "/managed/api/v1/apps", 1, ByteArray(0)) }
    }

    @Test
    fun anEmptyBodyHashesAsEmpty() {
        val request = SignedRequest("GET", "/managed/api/v1/policy", 1, ByteArray(0))

        assertTrue(
            String(request.message(), Charsets.UTF_8)
                .endsWith("e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855")
        )
    }

    @Test
    fun aP256SignatureOverTheMessageVerifies() {
        val generator = KeyPairGenerator.getInstance("EC")
        generator.initialize(ECGenParameterSpec("secp256r1"))
        val keys = generator.generateKeyPair()
        val message = SignedRequest("POST", "/managed/api/v1/enrol", 2, "{}".toByteArray()).message()

        val signer = Signature.getInstance("SHA256withECDSA")
        signer.initSign(keys.private)
        signer.update(message)
        val signature = signer.sign()

        val verifier = Signature.getInstance("SHA256withECDSA")
        verifier.initVerify(keys.public)
        verifier.update(message)
        assertTrue(verifier.verify(signature))
    }

    @Test
    fun refusesPathsOutsideTheAppApi() {
        assertThrows(IllegalArgumentException::class.java) {
            SignedRequest("POST", "/api/v1/devices", 1, ByteArray(0))
        }
    }

    @Test
    fun refusesOtherMethods() {
        assertThrows(IllegalArgumentException::class.java) {
            SignedRequest("DELETE", "/managed/api/v1/removed", 1, ByteArray(0))
        }
    }
}
