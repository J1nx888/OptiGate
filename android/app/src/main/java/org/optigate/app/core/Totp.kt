package org.optigate.app.core

import java.nio.ByteBuffer
import java.security.MessageDigest

/**
 * The parent code's algorithm (internal #484): RFC 6238 with the authenticator
 * apps' defaults, HMAC-SHA1, six digits and 30-second steps, the same as
 * the box's services/parent_code.py. `hmac` signs with the phone's
 * secret, which stays in the Keystore.
 */
class Totp(private val hmac: (ByteArray) -> ByteArray) {

    fun code(step: Long): String {
        val digest = hmac(ByteBuffer.allocate(Long.SIZE_BYTES).putLong(step).array())
        val offset = digest.last().toInt() and TRUNCATE_MASK
        val value = ByteBuffer.wrap(digest, offset, Int.SIZE_BYTES).int and SIGN_MASK

        return (value % MODULUS).toString().padStart(DIGITS, '0')
    }

    /**
     * The step `typed` belongs to: the current one or one either side, for
     * a clock a little off, and later than `usedStep`, so a code that
     * opened Parent options once can't open them again. Null otherwise.
     */
    fun matchingStep(typed: ParentCode, nowStep: Long, usedStep: Long): Long? =
        (nowStep - SKEW_STEPS..nowStep + SKEW_STEPS)
            .filter { it > usedStep }
            .firstOrNull { MessageDigest.isEqual(code(it).toByteArray(), typed.digits.toByteArray()) }

    companion object {
        const val DIGITS = 6
        const val STEP_MS = 30_000L
        const val NO_STEP = Long.MIN_VALUE

        private const val SKEW_STEPS = 1L
        private const val TRUNCATE_MASK = 0x0F
        private const val SIGN_MASK = 0x7FFFFFFF
        private const val MODULUS = 1_000_000

        fun step(wallMs: Long): Long = Math.floorDiv(wallMs, STEP_MS)
    }
}
