package org.optigate.app.core

/**
 * A decoded video frame turned upright (internal #534 step 4b): the video says
 * how far to turn it clockwise, and each upright pixel is read from where
 * it sits in the frame as decoded, `width` by `height`.
 */
class FrameTurn(degrees: Int, private val width: Int, private val height: Int) {

    private val quarters = degrees / QUARTER

    init {
        require(degrees % QUARTER == 0 && degrees in 0 until FULL_TURN) { "a video turns by quarters" }
        require(width > 0 && height > 0) { "a frame has a size" }
    }

    private val sideways = quarters % 2 == 1

    val uprightWidth: Int = if (sideways) height else width

    val uprightHeight: Int = if (sideways) width else height

    fun sourceX(x: Int, y: Int): Int =
        when (quarters) {
            0 -> x
            1 -> y
            2 -> width - 1 - x
            else -> width - 1 - y
        }

    fun sourceY(x: Int, y: Int): Int =
        when (quarters) {
            0 -> y
            1 -> height - 1 - x
            2 -> height - 1 - y
            else -> x
        }

    private companion object {
        const val QUARTER = 90
        const val FULL_TURN = 360
    }
}

/**
 * Video colour to a pixel (internal #534 step 4b): the limited-range matrices
 * phones record with, in fixed point. HD video is BT.709; older and
 * smaller video says BT.601.
 */
enum class YuvMatrix(private val red: Int, private val greenFromU: Int, private val greenFromV: Int, private val blue: Int) {
    BT601(1_634, 401, 832, 2_066),
    BT709(1_836, 218, 546, 2_163),
    ;

    fun argb(y: Int, u: Int, v: Int): Int {
        val luma = (y - LUMA_BLACK) * LUMA_SCALE
        val cb = u - CHROMA_ZERO
        val cr = v - CHROMA_ZERO

        val r = channel(luma + red * cr)
        val g = channel(luma - greenFromU * cb - greenFromV * cr)
        val b = channel(luma + blue * cb)

        return (MAX_CHANNEL shl ALPHA_SHIFT) or (r shl RED_SHIFT) or (g shl GREEN_SHIFT) or b
    }

    private fun channel(fixed: Int): Int = ((fixed + ROUNDING) shr FIXED_BITS).coerceIn(0, MAX_CHANNEL)

    private companion object {
        const val FIXED_BITS = 10
        const val ROUNDING = 1 shl (FIXED_BITS - 1)
        const val LUMA_BLACK = 16
        const val LUMA_SCALE = 1_192
        const val CHROMA_ZERO = 128
        const val MAX_CHANNEL = 255
        const val ALPHA_SHIFT = 24
        const val RED_SHIFT = 16
        const val GREEN_SHIFT = 8
    }
}
