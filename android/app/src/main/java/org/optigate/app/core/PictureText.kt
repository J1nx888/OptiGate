package org.optigate.app.core

/** One line read in a picture, where it was and how sure the recognizer is (internal #534 slice 3c). */
class ReadLine(val text: String, val left: Int, val top: Int, val right: Int, val bottom: Int, val confidence: Float) {

    init {
        require(right > left && bottom > top) { "a line without a place" }
    }

    val height: Int = bottom - top
}

/**
 * The lines of a picture put together as they are read: the pieces of one
 * row, then the rows of one paragraph or chat bubble, so words broken
 * across its lines are matched as one text.
 */
class TextBlocks(lines: List<ReadLine>) {

    private class Piece(val text: String, val left: Int, val top: Int, val right: Int, val bottom: Int, val lineHeight: Int)

    private val rows: List<Piece> = joined(
        lines.sortedBy { it.left }.map { Piece(it.text, it.left, it.top, it.right, it.bottom, it.height) },
        ::sameRow,
    )

    /** Top to bottom, as read. */
    val texts: List<String> = joined(rows.sortedBy { it.top }, ::sameBlock).sortedWith(compareBy({ it.top }, { it.left })).map { it.text }

    /** Each piece joins the last one it continues, if any. */
    private fun joined(pieces: List<Piece>, continues: (Piece, Piece) -> Boolean): List<Piece> {
        val whole = mutableListOf<Piece>()

        pieces.forEach { piece ->
            val at = whole.indexOfLast { continues(it, piece) }

            if (at < 0) whole.add(piece) else whole[at] = together(whole[at], piece)
        }

        return whole
    }

    private fun together(first: Piece, second: Piece): Piece =
        Piece(
            "${first.text} ${second.text}",
            minOf(first.left, second.left),
            minOf(first.top, second.top),
            maxOf(first.right, second.right),
            maxOf(first.bottom, second.bottom),
            second.lineHeight,
        )

    private fun sameRow(before: Piece, after: Piece): Boolean {
        val shared = minOf(before.bottom, after.bottom) - maxOf(before.top, after.top)

        return shared >= minOf(before.lineHeight, after.lineHeight) * ROW_SHARED &&
            after.left - before.right <= after.lineHeight * ROW_GAP
    }

    private fun sameBlock(above: Piece, below: Piece): Boolean {
        val overlap = minOf(above.right, below.right) - maxOf(above.left, below.left)
        val taller = maxOf(above.lineHeight, below.lineHeight)

        return overlap > 0 &&
            below.top - above.bottom <= taller * BLOCK_GAP &&
            taller <= minOf(above.lineHeight, below.lineHeight) * SAME_SIZE
    }

    private companion object {
        /** How much of the lower height two pieces of a row share, and how far apart they may be, in heights. */
        const val ROW_SHARED = 0.5f
        const val ROW_GAP = 1.5f

        /** Lines of one bubble are closer than two bubbles are. */
        const val BLOCK_GAP = 0.6f
        const val SAME_SIZE = 1.6f
    }
}

/** A picture's words as an alert carries them, and what they were flagged for. Text only. */
class PictureWords(val text: String, val flagged: List<String>, val categories: Set<String>) {

    init {
        require(text.length <= MAX_TEXT && flagged.size <= MAX_FLAGGED && flagged.all { it.length <= MAX_LINE }) { "more words than an alert holds" }
        require(flagged.isEmpty() == categories.isEmpty()) { "flagged words say what for" }
    }

    companion object {
        /** The box takes no more (dashboard/services/safety_findings.py). */
        const val MAX_TEXT = 2_000
        const val MAX_FLAGGED = 20
        const val MAX_LINE = 512
    }
}

/** Judges a picture's words (internal #534 slice 3c), each block as TextJudge judges a text. */
class WordJudge(list: WordList, abuse: ((String) -> Float)?, off: Set<String>) {

    private val judge = TextJudge(list, abuse, off)

    /** Null when nothing was read. */
    fun of(lines: List<ReadLine>): PictureWords? {
        val blocks = TextBlocks(lines).texts

        if (blocks.isEmpty()) {
            return null
        }

        val flagged = blocks.associateWith { judge.categories(it) }.filterValues { it.isNotEmpty() }
        val serious = flagged.entries.sortedBy { SafetyCategory.ORDER.indexOf(SafetyCategory.sorted(it.value).first()) }

        return PictureWords(
            blocks.joinToString("\n").take(PictureWords.MAX_TEXT),
            serious.take(PictureWords.MAX_FLAGGED).map { it.key.take(PictureWords.MAX_LINE) },
            flagged.values.flatten().toSet(),
        )
    }
}
