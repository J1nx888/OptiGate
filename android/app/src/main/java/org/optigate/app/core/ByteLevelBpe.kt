package org.optigate.app.core

import org.json.JSONObject

/**
 * RoBERTa's byte-level BPE tokenizer (GPT-2's scheme), for
 * granite-guardian-hap-38m: split the text into words, map each word's
 * UTF-8 bytes to printable characters, merge pairs by rank, look the
 * pieces up. `<s>` first and `</s>` last, as the model was trained.
 * Every self-check compares it with the original's token ids (golden.json).
 */
class ByteLevelBpe(private val vocabulary: Map<String, Int>, merges: List<String>) {

    private val ranks: Map<Pair<String, String>, Int> =
        merges.filter { it.isNotBlank() && !it.startsWith(VERSION_LINE) }
            .mapIndexed { rank, line ->
                val (left, right) = line.split(SPACE)

                (left to right) to rank
            }
            .toMap()

    private val start = id(START)

    private val end = id(END)

    private val unknown = id(UNKNOWN)

    private val cache = HashMap<String, List<String>>()

    init {
        require(ranks.isNotEmpty()) { "no merges" }
    }

    fun encode(text: String): List<Int> {
        val pieces = WORDS.findAll(text).flatMap { word -> merge(printable(word.value)) }

        return listOf(start) + pieces.map { vocabulary[it] ?: unknown }.toList() + listOf(end)
    }

    /** As many as the model reads, `</s>` still last. */
    fun encodeFitting(text: String): List<Int> {
        val ids = encode(text)

        return if (ids.size <= MAX_TOKENS) ids else ids.take(MAX_TOKENS - 1) + ids.last()
    }

    private fun printable(word: String): String =
        word.toByteArray(Charsets.UTF_8).joinToString("") { BYTE_CHARACTERS[it.toInt() and BYTE_MASK].toString() }

    private fun merge(word: String): List<String> =
        cache.getOrPut(word) {
            var symbols = word.map { it.toString() }

            while (symbols.size > 1) {
                val best = symbols.zipWithNext().minByOrNull { ranks[it] ?: Int.MAX_VALUE } ?: break

                if (best !in ranks) {
                    break
                }

                symbols = joined(symbols, best)
            }

            symbols
        }

    private fun joined(symbols: List<String>, pair: Pair<String, String>): List<String> {
        val result = ArrayList<String>(symbols.size)

        var index = 0

        while (index < symbols.size) {
            if (index < symbols.size - 1 && symbols[index] == pair.first && symbols[index + 1] == pair.second) {
                result.add(pair.first + pair.second)
                index += 2
            } else {
                result.add(symbols[index])
                index += 1
            }
        }

        return result
    }

    private fun id(token: String): Int = vocabulary[token] ?: throw IllegalArgumentException("$token isn't in the vocabulary")

    companion object {
        /** RoBERTa's 514 positions, less the two offsets it reserves. */
        const val MAX_TOKENS = 512

        private const val START = "<s>"
        private const val END = "</s>"
        private const val UNKNOWN = "<unk>"
        private const val VERSION_LINE = "#version"
        private const val SPACE = " "
        private const val BYTE_MASK = 0xFF
        private const val BYTE_VALUES = 256

        /** Unicode's white space, spelled out: Android, the desktop JVM and the original differ on what \s is. */
        private const val WHITE = """\t\n\u000B\f\r \u0085\u00A0\u1680\u2000-\u200A\u2028\u2029\u202F\u205F\u3000"""

        /** GPT-2's pre-tokenizer. */
        private val WORDS = Regex(
            "'s|'t|'re|'ve|'m|'ll|'d| ?\\p{L}+| ?\\p{N}+| ?[^$WHITE\\p{L}\\p{N}]+|[$WHITE]+(?![^$WHITE])|[$WHITE]+",
        )

        /** GPT-2's bytes_to_unicode: printable bytes stand for themselves, the rest move above 255. */
        private val BYTE_CHARACTERS: CharArray = run {
            val printable = ('!'.code..'~'.code) + ('¡'.code..'¬'.code) + ('®'.code..'ÿ'.code)

            val table = CharArray(BYTE_VALUES)

            var shifted = 0

            for (byte in 0 until BYTE_VALUES) {
                table[byte] = if (byte in printable) byte.toChar() else (BYTE_VALUES + shifted++).toChar()
            }

            table
        }

        /** Each text model ships its own tokenizer files, named after it (safety-models/convert.py). */
        fun vocabularyFile(model: String): String = "$model-vocab.json"

        fun mergesFile(model: String): String = "$model-merges.txt"

        fun parse(vocabularyJson: String, merges: String): ByteLevelBpe {
            val json = JSONObject(vocabularyJson)

            val vocabulary = HashMap<String, Int>(json.length())

            json.keys().forEach { vocabulary[it] = json.getInt(it) }

            return ByteLevelBpe(vocabulary, merges.lines())
        }
    }
}
