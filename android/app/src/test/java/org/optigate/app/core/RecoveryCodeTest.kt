package org.optigate.app.core

import java.security.SecureRandom
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class RecoveryCodeTest {

    @Test
    fun aRandomCodeHasTwentyCharactersInGroupsOfFour() {
        val code = RecoveryCode.random(SecureRandom())

        assertEquals(RecoveryCode.LENGTH, code.normalized().length)
        assertTrue(Regex("^([0-9A-HJKMNP-TV-Z]{4}-){4}[0-9A-HJKMNP-TV-Z]{4}$").matches(code.shown()))
    }

    @Test
    fun twoCodesDiffer() {
        val random = SecureRandom()

        assertNotEquals(RecoveryCode.random(random).normalized(), RecoveryCode.random(random).normalized())
    }

    @Test
    fun typingForgivesCaseSpacesDashesAndLookAlikes() {
        val typed = RecoveryCode.typed("abcd-efgh jkmn-pqrs-tvwo")

        assertEquals("ABCDEFGHJKMNPQRSTVW0", typed.normalized())
        assertEquals(
            RecoveryCode.typed("1111 1111 1111 1111 1111").normalized(),
            RecoveryCode.typed("iiii llll 1111 IIII LLLL").normalized(),
        )
    }

    @Test
    fun whatWasShownTypesBackToTheSameCode() {
        val code = RecoveryCode.random(SecureRandom())

        assertEquals(code.normalized(), RecoveryCode.typed(code.shown()).normalized())
    }

    @Test
    fun aCodeMatchesWhatTheParentTypedBack() {
        val code = RecoveryCode.typed("ABCD-EFGH-JKMN-PQRS-TVW0")

        assertTrue(code.matches("abcd efgh jkmn pqrs tvwo"))
        assertFalse(code.matches("ABCD-EFGH-JKMN-PQRS-TVW1"))
        assertFalse(code.matches("ABCD"))
        assertFalse(code.matches(""))
    }

    @Test
    fun refusesTheWrongLengthOrCharacters() {
        assertThrows(RecoveryCode.Mistyped::class.java) { RecoveryCode.typed("ABCD") }
        assertThrows(RecoveryCode.Mistyped::class.java) { RecoveryCode.typed("ABCD-EFGH-JKMN-PQRS-TVW!") }
        assertThrows(RecoveryCode.Mistyped::class.java) { RecoveryCode.typed("ABCD-EFGH-JKMN-PQRS-TVWU") }
    }
}
