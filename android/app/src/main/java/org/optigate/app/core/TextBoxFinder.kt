package org.optigate.app.core

/**
 * PP-OCR's detector post-processing (DBPostProcess, simplified to upright
 * boxes): the text-probability map thresholded, each connected region kept
 * if its mean probability is high enough, then grown outwards ("unclip"),
 * since the model marks a shrunken core of each line. Settings from
 * PP-OCRv6_tiny_det's inference.yml.
 */
class TextBoxFinder(
    private val threshold: Float = THRESHOLD,
    private val boxThreshold: Float = BOX_THRESHOLD,
    private val unclipRatio: Float = UNCLIP_RATIO,
    private val maxBoxes: Int = MAX_BOXES,
) {

    init {
        require(threshold in 0f..1f && boxThreshold in 0f..1f && unclipRatio > 0f && maxBoxes > 0) { "bad settings" }
    }

    /** Boxes in the map's own coordinates, best first, at most maxBoxes. */
    fun find(probabilities: FloatArray, width: Int, height: Int): List<Box> {
        require(probabilities.size == width * height) { "map is ${probabilities.size}, not $width x $height" }

        val seen = BooleanArray(probabilities.size)

        val boxes = mutableListOf<Box>()

        for (start in probabilities.indices) {
            if (seen[start] || probabilities[start] <= threshold) {
                continue
            }

            region(start, probabilities, width, height, seen)?.let { boxes.add(it) }
        }

        return boxes.sortedByDescending { it.score }.take(maxBoxes)
    }

    private fun region(start: Int, probabilities: FloatArray, width: Int, height: Int, seen: BooleanArray): Box? {
        val stack = ArrayDeque<Int>().apply { add(start) }

        seen[start] = true

        var left = width
        var top = height
        var right = -1
        var bottom = -1
        var total = 0.0
        var count = 0

        while (stack.isNotEmpty()) {
            val index = stack.removeLast()

            val x = index % width
            val y = index / width

            left = minOf(left, x)
            right = maxOf(right, x)
            top = minOf(top, y)
            bottom = maxOf(bottom, y)
            total += probabilities[index]
            count++

            for ((dx, dy) in NEIGHBOURS) {
                val nx = x + dx
                val ny = y + dy

                if (nx in 0 until width && ny in 0 until height) {
                    val next = ny * width + nx

                    if (!seen[next] && probabilities[next] > threshold) {
                        seen[next] = true
                        stack.add(next)
                    }
                }
            }
        }

        val boxWidth = right - left + 1
        val boxHeight = bottom - top + 1
        val score = (total / count).toFloat()

        if (minOf(boxWidth, boxHeight) < MIN_SIDE || score < boxThreshold) {
            return null
        }

        val grow = (boxWidth * boxHeight * unclipRatio / (2f * (boxWidth + boxHeight))).toInt()

        return Box(
            left = maxOf(0, left - grow),
            top = maxOf(0, top - grow),
            right = minOf(width, right + 1 + grow),
            bottom = minOf(height, bottom + 1 + grow),
            score = score,
        )
    }

    /** An upright box, right and bottom exclusive. */
    data class Box(val left: Int, val top: Int, val right: Int, val bottom: Int, val score: Float) {

        init {
            require(right > left && bottom > top) { "empty box" }
        }
    }

    companion object {
        const val THRESHOLD = 0.2f
        const val BOX_THRESHOLD = 0.4f
        const val UNCLIP_RATIO = 1.4f
        const val MAX_BOXES = 20

        /** DBPostProcess drops regions narrower than this. */
        private const val MIN_SIDE = 3

        private val NEIGHBOURS = listOf(1 to 0, -1 to 0, 0 to 1, 0 to -1)
    }
}
