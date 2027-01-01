package org.optigate.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class PromptTableTest {

    private val table = PromptTable(
        categories = listOf("weapons", "weapons", "neutral"),
        embeddings = listOf(floatArrayOf(1f, 0f), floatArrayOf(0.8f, 0.6f), floatArrayOf(0f, 1f)),
        scale = 10f,
        bias = -5f,
    )

    @Test
    fun sharesSumToOne() {
        assertEquals(1f, table.shares(floatArrayOf(0.6f, 0.8f)).values.sum(), 1e-5f)
    }

    @Test
    fun aCategoryAddsItsPromptsShares() {
        val shares = table.shares(floatArrayOf(1f, 0f))

        assertEquals(setOf("weapons", "neutral"), shares.keys)
        assertTrue(shares.getValue("weapons") > 0.99f)
    }

    @Test
    fun theCloserPromptWins() {
        assertTrue(table.shares(floatArrayOf(0f, 1f)).getValue("neutral") > table.shares(floatArrayOf(1f, 0f)).getValue("neutral"))
    }

    @Test
    fun theSameBiasOnEveryPromptDoesntChangeShares() {
        val unbiased = PromptTable(table.categories, listOf(floatArrayOf(1f, 0f), floatArrayOf(0.8f, 0.6f), floatArrayOf(0f, 1f)), 10f, 0f)

        assertEquals(unbiased.shares(floatArrayOf(0.6f, 0.8f)).getValue("weapons"), table.shares(floatArrayOf(0.6f, 0.8f)).getValue("weapons"), 1e-5f)
    }
}
