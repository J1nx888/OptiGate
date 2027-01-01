package org.optigate.app.core

import java.text.Normalizer

/**
 * The ways a text may be spelled, each as words of plain letters and
 * digits (internal #534 slice 3c): as it is; with the digits and marks that
 * stand for letters as those letters, and i, l and 1 as one letter, which
 * OCR confuses; and each of these with a letter repeated three times or
 * more written once, or twice.
 */
class WordSpelling(text: String) {

    private val lowered: String =
        Normalizer.normalize(text.lowercase(), Normalizer.Form.NFKD).filterNot { it in APOSTROPHES || it.category == CharCategory.NON_SPACING_MARK }

    /** As it is, and with its repeats shortened. */
    fun plain(): List<List<String>> = shortened(lowered)

    /** As one who stands digits and marks for letters means it. */
    fun folded(): List<List<String>> =
        shortened(lowered.split(SPACES).joinToString(" ") { word -> if (word.any { it in LETTERS }) fold(word.trim { it in EDGES }) else word })

    private fun shortened(text: String): List<List<String>> =
        listOf(text, REPEATED.replace(text, ONCE), REPEATED.replace(text, TWICE)).map(::words).distinct()

    private fun words(text: String): List<String> = NOT_PLAIN.split(text).filter { it.isNotEmpty() }

    companion object {
        private val APOSTROPHES = setOf('\'', '\u2019', '`')
        private val LETTERS = 'a'..'z'
        private val EDGES = "!|+".toSet()
        private val SPACES = Regex("\\s+")
        private val NOT_PLAIN = Regex("[^a-z0-9]+")
        private val REPEATED = Regex("([a-z])\\1{2,}")
        private const val ONCE = "$1"
        private const val TWICE = "$1$1"

        private val STANDS_FOR = mapOf(
            '0' to 'o', '1' to 'l', 'i' to 'l', '!' to 'l', '|' to 'l', '3' to 'e', '4' to 'a', '@' to 'a',
            '5' to 's', '$' to 's', '7' to 't', '+' to 't', '8' to 'b',
        )

        fun fold(word: String): String = word.map { STANDS_FOR[it] ?: it }.joinToString("")
    }
}
