package org.optigate.app.core

/** A part of a picture, right and bottom exclusive. */
data class Tile(val left: Int, val top: Int, val right: Int, val bottom: Int) {

    val width: Int = right - left

    val height: Int = bottom - top

    fun inset(by: Int) = Tile(left + by, top + by, right - by, bottom - by)

    fun moved(right: Int, down: Int) = Tile(left + right, top + down, this.right + right, bottom + down)
}

/** Covers a picture with overlapping squares: each `side` long, a new one every `step`, the last flush with the edge. */
class Tiling(val side: Int, private val step: Int) {

    init {
        require(step in 1..side) { "squares that leave nothing out" }
    }

    /** In a picture smaller than a square, what there is of it. */
    fun over(width: Int, height: Int): List<Tile> =
        spans(height).flatMap { (top, bottom) -> spans(width).map { (left, right) -> Tile(left, top, right, bottom) } }

    private fun along(length: Int): Int = if (length <= side) 1 else (length - side + step - 1) / step + 1

    private fun spans(length: Int): List<Pair<Int, Int>> =
        List(along(length)) { minOf(it * step, maxOf(0, length - side)).let { start -> start to minOf(start + side, length) } }
}
