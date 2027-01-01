package org.optigate.app.core

/** How bright each pixel of a picture is (ITU-R 601, 0 to 255). `pixels`: ARGB, row by row. */
class Brightness(pixels: IntArray, val width: Int, val height: Int) {

    init {
        require(width > 0 && height > 0 && pixels.size == width * height) { "a picture's pixels, row by row" }
    }

    private val values = ByteArray(pixels.size) { of(pixels[it]).toByte() }

    /** How many pixels of a part have each brightness. */
    fun levels(part: Tile): IntArray {
        val levels = IntArray(BRIGHTEST + 1)

        for (y in part.top until part.bottom) {
            for (x in part.left until part.right) {
                levels[values[y * width + x].toInt() and BRIGHTEST]++
            }
        }

        return levels
    }

    /** How far the darkest and the brightest twentieth of a part are apart. */
    fun contrast(part: Tile): Int {
        val levels = levels(part)
        val twentieth = levels.sum() / TWENTY

        return BRIGHTEST - reached(levels.reversedArray(), twentieth) - reached(levels, twentieth)
    }

    /** The first level by which more than `count` pixels are passed. */
    private fun reached(levels: IntArray, count: Int): Int {
        var passed = 0

        return levels.indexOfFirst { more ->
            passed += more
            passed > count
        }
    }

    private fun of(pixel: Int): Int =
        ((pixel shr RED and BRIGHTEST) * RED_PART + (pixel shr GREEN and BRIGHTEST) * GREEN_PART + (pixel and BRIGHTEST) * BLUE_PART + HALF) shr WHOLE

    private companion object {
        const val BRIGHTEST = 255
        const val TWENTY = 20
        const val RED = 16
        const val GREEN = 8

        /** In parts of 65,536. */
        const val RED_PART = 19_595
        const val GREEN_PART = 38_470
        const val BLUE_PART = 7_471
        const val HALF = 32_768
        const val WHOLE = 16
    }
}
