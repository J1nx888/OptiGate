package org.optigate.app.core

import kotlin.math.ln

/**
 * A photo found inside a picture: its box, how far its darkest and
 * brightest parts are apart (0 to 255), and whether it is several.
 */
class FoundPhoto(val box: Tile, val contrast: Int, val several: Boolean)

/**
 * Finds the photos inside a picture (internal #534 slice 3d, design note 4.7):
 * windows whose brightness is spread out as a photo's is and drawn text's
 * isn't, joined into regions. Each window is taken against its own darkest
 * and brightest point: a dark or flat photo is one too. Measured on the PC
 * (design note 13, 3d).
 */
class PhotoFinder(pixels: IntArray, private val width: Int, private val height: Int) {

    private val brightness = Brightness(pixels, width, height)

    private val several = SeveralPhotos(brightness)

    private val columns = along(width)

    private val rows = along(height)

    /** Where each photo is, with up to a window around it; emoji and icons are among them. */
    fun find(): List<FoundPhoto> {
        val photoLike = BooleanArray(rows * columns) { spread(starting(it % columns, width), starting(it / columns, height)) >= SPREAD }

        return regions(photoLike).filter { it.size >= LEAST_WINDOWS }.map { box(it) }.map { FoundPhoto(it, contrast(it), several.within(it)) }
    }

    /** The entropy of a window's brightness over its own range, in bits: 5 for all shades alike, 0 for a blank window. */
    private fun spread(left: Int, top: Int): Double {
        val levels = brightness.levels(Tile(left, top, minOf(left + WINDOW, width), minOf(top + WINDOW, height)))
        val darkest = levels.indexOfFirst { it > 0 }
        val range = levels.indexOfLast { it > 0 } - darkest

        if (range <= Detail.MOST_SPREAD) {
            return 0.0
        }

        val shades = IntArray(SHADES)
        levels.forEachIndexed { level, count -> if (count > 0) shades[(level - darkest) * SHADES / (range + 1)] += count }

        val all = levels.sum().toDouble()

        return -shades.filter { it > 0 }.sumOf { it / all * ln(it / all) / BIT }
    }

    /** Without the page around its edges. */
    private fun contrast(box: Tile): Int =
        brightness.contrast(if (minOf(box.width, box.height) > 2 * WINDOW) box.inset(EDGE) else box)

    /** Photo-like windows next to each other, or with up to two others between them. */
    private fun regions(photoLike: BooleanArray): List<List<Int>> {
        val joined = BooleanArray(photoLike.size) { photoLike[it] || beside(it).any { next -> photoLike[next] } }
        val seen = BooleanArray(photoLike.size)

        return photoLike.indices.filter { photoLike[it] }.mapNotNull { start ->
            if (seen[start]) null else connected(start, joined, seen).filter { photoLike[it] }
        }
    }

    private fun connected(start: Int, joined: BooleanArray, seen: BooleanArray): List<Int> {
        val found = mutableListOf(start)
        seen[start] = true
        var next = 0

        while (next < found.size) {
            beside(found[next++]).filter { joined[it] && !seen[it] }.forEach {
                seen[it] = true
                found.add(it)
            }
        }

        return found
    }

    private fun beside(window: Int): List<Int> {
        val column = window % columns

        return buildList {
            if (window >= columns) add(window - columns)
            if (window + columns < rows * columns) add(window + columns)
            if (column > 0) add(window - 1)
            if (column < columns - 1) add(window + 1)
        }
    }

    private fun box(region: List<Int>): Tile =
        Tile(
            starting(region.minOf { it % columns }, width),
            starting(region.minOf { it / columns }, height),
            minOf(starting(region.maxOf { it % columns }, width) + WINDOW, width),
            minOf(starting(region.maxOf { it / columns }, height) + WINDOW, height),
        )

    private fun along(length: Int): Int = maxOf(1, (maxOf(0, length - WINDOW) + STEP - 1) / STEP + 1)

    /** The last window is flush with the edge. */
    private fun starting(window: Int, length: Int): Int = minOf(window * STEP, maxOf(0, length - WINDOW))

    private companion object {
        const val WINDOW = 32
        const val STEP = 16

        /** What drawn text stays under, as PNG and as a JPEG of quality 95, and every pasted photo reached somewhere. */
        const val SPREAD = 3.0

        const val LEAST_WINDOWS = 2
        const val SHADES = 32
        val BIT = ln(2.0)

        /** How far a box reaches past its photo's edges, at most half a window and a step. */
        const val EDGE = 24
    }
}
