package org.optigate.app.core

/**
 * Safety scanning's word list (internal #534 step 3, design note 6; built by
 * safety-models/words.py): each line a category and an entry of one or
 * more words. An entry matches whole words only, however they are spelled
 * (WordSpelling), with spaces missing between its words or, if it is long
 * enough to be told from an accident, added inside them. What lies inside
 * an `except` entry doesn't count. A `mild` entry flags nothing: like
 * profanity, it is only left out of what the abuse model reads.
 */
class WordList(lines: Sequence<Pair<String, String>>) {

    private class Entry(val category: String, val words: List<String>) {

        val compact: String = words.joinToString("")
    }

    /** What a text has of the list, and its words without the swearing. */
    class Match(val categories: Set<String>, val clean: String)

    private val entries: List<Entry> = lines.map { (category, entry) -> Entry(category, entry.split(' ')) }.toList()

    private val plain: Map<String, List<Entry>> = entries.groupBy { it.compact }

    private val folded: Map<String, List<Entry>> =
        entries.filter { it.compact.length >= FOLDED_LENGTH }.groupBy { WordSpelling.fold(it.compact) }

    private val longest: Int = entries.maxOfOrNull { it.compact.length } ?: 0

    init {
        require(entries.any { it.category in SafetyCategory.ORDER }) { "a word list without entries" }
        require(entries.all { it.category in KNOWN && it.words.all(PLAIN::matches) }) { "an entry the app can't match" }
    }

    fun match(text: String): Match {
        val spelling = WordSpelling(text)
        val asItIs = spelling.plain()

        val hits = asItIs.map { found(it, plain) }
        val disguised = spelling.folded().flatMap { found(it, folded) }

        val categories = (hits.flatten() + disguised).map { it.entry.category }.filter { it in SafetyCategory.ORDER }.toSet()

        return Match(categories, clean(text, asItIs.first(), hits.first()))
    }

    private class Hit(val entry: Entry, val span: IntRange)

    private fun found(words: List<String>, index: Map<String, List<Entry>>): List<Hit> {
        val hits = words.indices.flatMap { start -> startingAt(start, words, index) }
        val excepted = hits.filter { it.entry.category == EXCEPT }.map { it.span }

        return hits.filter { hit -> excepted.none { hit.span.first in it && hit.span.last in it } }
    }

    private fun startingAt(start: Int, words: List<String>, index: Map<String, List<Entry>>): List<Hit> {
        val hits = mutableListOf<Hit>()
        val joined = StringBuilder()

        for (end in start until words.size) {
            joined.append(words[end])

            if (joined.length > longest) {
                break
            }

            val span = start..end

            index[joined.toString()]
                ?.filter { fits(it, words.subList(start, end + 1)) }
                ?.forEach { hits.add(Hit(it, span)) }
        }

        return hits
    }

    /** The entry's own words; else its spaces were lost or added, so it must be long, or spelled out a letter at a time. */
    private fun fits(entry: Entry, words: List<String>): Boolean =
        words.map { it.length } == entry.words.map { it.length } ||
            entry.compact.length >= JOINED_LENGTH ||
            words.size >= SPELLED_OUT && words.all { it.length == 1 }

    /** The text as written when it has no swearing, so the abuse model reads its capitals and marks. */
    private fun clean(text: String, words: List<String>, hits: List<Hit>): String {
        val swearing = hits.filter { it.entry.category in SWEARING }.flatMap { it.span }.toSet()

        return if (swearing.isEmpty()) text else words.filterIndexed { at, _ -> at !in swearing }.joinToString(" ")
    }

    companion object {
        /** Shorter ones would match other words once i and l are the same. */
        const val FOLDED_LENGTH = 4

        /** Shorter ones would match across the words of an ordinary sentence. */
        const val JOINED_LENGTH = 8
        const val SPELLED_OUT = 3

        private const val EXCEPT = "except"
        private const val MILD = "mild"
        private val SWEARING = setOf(MILD, SafetyCategory.PROFANITY, SafetyCategory.SEXUAL_TALK)
        private val KNOWN = SafetyCategory.ORDER + EXCEPT + MILD
        private val PLAIN = Regex("[a-z0-9]+")

        fun parse(text: String): WordList =
            WordList(
                text.lineSequence().filter { it.isNotEmpty() }.map { line ->
                    val parts = line.split('\t')

                    require(parts.size == 2) { "a line is a category and an entry" }

                    parts[0] to parts[1]
                },
            )
    }
}
