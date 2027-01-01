package org.optigate.app.core

import kotlin.math.sqrt

/**
 * How a picture is read for words (internal #534 slice 3c): at its own detail,
 * its short side at most SHORT_SIDE, in overlapping tiles, since scaled to
 * what the other models get a chat's words are too small. Measured on
 * drawn chats (design note 13, 3c): 97 to 99% of the words.
 */
class TextTiles(private val width: Int, private val height: Int) {

    init {
        require(width > 0 && height > 0) { "a picture without a size" }
    }

    fun tiles(): List<Tile> = Tiling(SIDE, SIDE - OVERLAP).over(width, height)

    /** A box cut by a tile's inner edge: the next tile has it whole, unless it is taller than the overlap. */
    fun cut(box: TextBoxFinder.Box, tile: Tile): Boolean =
        box.top <= EDGE && tile.top > 0 ||
            box.bottom >= tile.height - EDGE && tile.bottom < height ||
            box.left <= EDGE && tile.left > 0 ||
            box.right >= tile.width - EDGE && tile.right < width

    companion object {
        const val SHORT_SIDE = 1_080

        /** A wide row is found whole: a tile holds the full width of a phone's screenshot. */
        const val SIDE = 1_088
        const val OVERLAP = 128

        /** A picture this large is read whole, at what detail that leaves: about 15 screens of chat. */
        const val MAX_PIXELS = 16_000_000L

        private const val EDGE = 1

        /** What a picture is scaled by before it is read; never up. */
        fun scale(width: Int, height: Int): Float {
            val bySide = SHORT_SIDE.toFloat() / minOf(width, height)
            val byPixels = sqrt(MAX_PIXELS.toFloat() / (width.toLong() * height))

            return minOf(1f, bySide, byPixels)
        }
    }
}

/** Boxes found more than once, kept once: the whole ones before those cut at an edge, the larger before the smaller. */
object TextBoxes {

    class Found(val box: TextBoxFinder.Box, val cut: Boolean)

    fun merged(found: List<Found>): List<TextBoxFinder.Box> {
        val kept = mutableListOf<TextBoxFinder.Box>()

        found.sortedWith(compareBy<Found> { it.cut }.thenByDescending { area(it.box) }).forEach { next ->
            if (kept.none { covers(it, next.box) }) {
                kept.add(next.box)
            }
        }

        return kept
    }

    private fun covers(one: TextBoxFinder.Box, other: TextBoxFinder.Box): Boolean {
        val width = minOf(one.right, other.right) - maxOf(one.left, other.left)
        val height = minOf(one.bottom, other.bottom) - maxOf(one.top, other.top)

        return width > 0 && height > 0 && width.toLong() * height > minOf(area(one), area(other)) * SAME
    }

    private fun area(box: TextBoxFinder.Box): Long = (box.right - box.left).toLong() * (box.bottom - box.top)

    private const val SAME = 0.5
}
