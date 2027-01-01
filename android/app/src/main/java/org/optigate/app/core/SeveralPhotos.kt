package org.optigate.app.core

/**
 * Whether what was found as one photo is several side by side (internal #534
 * slice 3d, design note 4.7): cut along the rows and columns that are one
 * shade from edge to edge, the gaps of a grid. Where one ends can't be
 * told well enough to judge each (measured: design note 13, 3d).
 */
class SeveralPhotos(private val brightness: Brightness) {

    fun within(box: Tile): Boolean = cells(box).count { maxOf(it.width, it.height) > LEAST_SIDE } > 1

    /** Each cut leaves less of it, so this ends. */
    private fun cells(box: Tile): List<Tile> {
        if (minOf(box.width, box.height) < LEAST_SIDE) {
            return listOf(box)
        }

        val parts = rows(box).ifEmpty { columns(box) }

        return if (parts.isEmpty()) listOf(box) else parts.flatMap(::cells)
    }

    /** What lies between the flat rows; none when there is nothing to cut. */
    private fun rows(box: Tile): List<Tile> =
        between(box.height) { flat(Tile(box.left, box.top + it, box.right, box.top + it + 1)) }
            .map { (from, to) -> Tile(box.left, box.top + from, box.right, box.top + to) }

    private fun columns(box: Tile): List<Tile> =
        between(box.width) { flat(Tile(box.left + it, box.top, box.left + it + 1, box.bottom)) }
            .map { (from, to) -> Tile(box.left + from, box.top, box.left + to, box.bottom) }

    private fun flat(line: Tile): Boolean = brightness.contrast(line) <= FLAT

    private fun between(lines: Int, flat: (Int) -> Boolean): List<Pair<Int, Int>> {
        val runs = mutableListOf<Pair<Int, Int>>()
        var start: Int? = null

        for (line in 0..lines) {
            val end = line == lines || flat(line)

            if (!end && start == null) {
                start = line
            } else if (end && start != null) {
                runs.add(start to line)
                start = null
            }
        }

        val wide = runs.filter { (from, to) -> to - from >= LEAST_RUN }

        return if (wide.any { (from, to) -> to - from < lines - EDGE }) wide else emptyList()
    }

    private companion object {
        /** A line whose brightness hardly changes: JPEG's noise around it aside. */
        const val FLAT = 24

        /** Anything narrower is an edge or a line of text, not a photo. */
        const val LEAST_RUN = 16
        const val LEAST_SIDE = 48

        /** A photo's own margin of a few lines isn't a cut. */
        const val EDGE = 8
    }
}
