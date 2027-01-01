package org.optigate.app.core

import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Test

class TotpTest {

    // RFC 6238 appendix B, SHA-1: the secret is "12345678901234567890".
    private val totp = Totp { message ->
        Mac.getInstance("HmacSHA1").run {
            init(SecretKeySpec("12345678901234567890".toByteArray(), "HmacSHA1"))
            doFinal(message)
        }
    }

    private fun stepAt(seconds: Long) = Totp.step(seconds * 1000)

    @Test
    fun codesFollowRfc6238() {
        assertEquals("287082", totp.code(stepAt(59)))
        assertEquals("081804", totp.code(stepAt(1111111109)))
        assertEquals("050471", totp.code(stepAt(1111111111)))
        assertEquals("005924", totp.code(stepAt(1234567890)))
        assertEquals("279037", totp.code(stepAt(2000000000)))
    }

    @Test
    fun theCurrentCodeAndOneEitherSideMatch() {
        val now = stepAt(1234567890)

        for (step in now - 1..now + 1) {
            assertEquals(step, totp.matchingStep(ParentCode.typed(totp.code(step)), now, Totp.NO_STEP))
        }
    }

    @Test
    fun anOlderCodeDoesNot() {
        val now = stepAt(1234567890)

        assertNull(totp.matchingStep(ParentCode.typed(totp.code(now - 2)), now, Totp.NO_STEP))
    }

    @Test
    fun aCodeAlreadyUsedDoesNotMatchAgain() {
        val now = stepAt(1234567890)
        val code = ParentCode.typed(totp.code(now))

        assertNull(totp.matchingStep(code, now, usedStep = now))
    }

    @Test
    fun typingForgivesSpacesAndDashes() {
        assertEquals("123456", ParentCode.typed(" 123-456 ").digits)
    }

    @Test
    fun anythingButSixDigitsIsMistyped() {
        listOf("12345", "1234567", "12345a", "", "ABCD-EFGH").forEach { text ->
            assertThrows(ParentCode.Mistyped::class.java) { ParentCode.typed(text) }
        }
    }
}
