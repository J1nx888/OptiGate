package org.optigate.app.core

import java.security.SecureRandom

/**
 * The code a parent types into the app to remove management without the
 * box (the internal design notes, "Parent unlock and removal").
 * Twenty characters from an alphabet without look-alikes: 100 random bits.
 */
class RecoveryCode private constructor(private val characters: String) {

    init {
        require(characters.length == LENGTH) { "wrong length" }
        require(characters.all { it in ALPHABET }) { "not a recovery code character" }
    }

    /** What the app keys its stored hash on. */
    fun normalized(): String = characters

    /** Whether a parent typed this code, forgiving what `typed` forgives. */
    fun matches(text: String): Boolean =
        try {
            typed(text).characters == characters
        } catch (e: Mistyped) {
            false
        }

    /** Groups of four, as the parent writes it down. */
    fun shown(): String = characters.chunked(GROUP).joinToString(separator = GROUP_SEPARATOR)

    class Mistyped : Exception("That isn't a recovery code.")

    companion object {
        const val LENGTH = 20

        private const val GROUP = 4
        private const val GROUP_SEPARATOR = "-"

        // Crockford's base 32: no I, L, O or U.
        private const val ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"

        private val LOOK_ALIKES = mapOf('O' to '0', 'I' to '1', 'L' to '1')
        private val IGNORED = Regex("""[\s-]""")

        fun random(random: SecureRandom): RecoveryCode =
            RecoveryCode(
                (1..LENGTH)
                    .map { ALPHABET[random.nextInt(ALPHABET.length)] }
                    .joinToString(separator = "")
            )

        /** What a parent typed, forgiving case, spaces, dashes and look-alikes. */
        fun typed(text: String): RecoveryCode {
            val cleaned = text.uppercase()
                .replace(IGNORED, "")
                .map { LOOK_ALIKES[it] ?: it }
                .joinToString(separator = "")

            if (cleaned.length != LENGTH || !cleaned.all { it in ALPHABET }) {
                throw Mistyped()
            }

            return RecoveryCode(cleaned)
        }
    }
}
