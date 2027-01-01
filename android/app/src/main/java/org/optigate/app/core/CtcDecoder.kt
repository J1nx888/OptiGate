package org.optigate.app.core

/**
 * PP-OCR's recognizer output, read greedily (CTCLabelDecode): at each step
 * the likeliest class; repeats collapse and the blank separates. Classes
 * are the blank, then the character list, then a space.
 */
class CtcDecoder(private val characters: List<String>) {

    init {
        require(characters.isNotEmpty()) { "no characters" }
    }

    val classes: Int = characters.size + EXTRA_CLASSES

    /** A line's text, and how sure the model was of its characters on average. */
    class Line(val text: String, val confidence: Float)

    fun decode(scores: FloatArray, steps: Int): String = read(scores, steps).text

    fun read(scores: FloatArray, steps: Int): Line {
        require(scores.size == steps * classes) { "${scores.size} scores for $steps steps of $classes classes" }

        val text = StringBuilder()

        var previous = BLANK

        var total = 0f

        var kept = 0

        for (step in 0 until steps) {
            val offset = step * classes

            var best = 0

            for (index in 1 until classes) {
                if (scores[offset + index] > scores[offset + best]) {
                    best = index
                }
            }

            if (best != BLANK && best != previous) {
                text.append(if (best == classes - 1) SPACE else characters[best - 1])
                total += scores[offset + best]
                kept++
            }

            previous = best
        }

        return Line(text.toString(), if (kept == 0) 0f else total / kept)
    }

    companion object {
        private const val BLANK = 0
        private const val EXTRA_CLASSES = 2
        private const val SPACE = " "

        /** One character per line; lines() also takes Windows line endings, which once gave every character a \r. */
        fun parse(text: String): CtcDecoder = CtcDecoder(text.lines().dropLastWhile { it.isEmpty() })
    }
}
