package org.optigate.app.device

/**
 * The fixed test pattern convert.py's SyntheticImage computes, rebuilt
 * here value for value, so the self-check can compare model outputs with
 * golden.json without any image: ((c * 31 + y * 7 + x * 3) mod 256) / 255,
 * centred to -1..1 when the model expects that.
 */
object SyntheticImage {

    private const val LEVELS = 256
    private const val MAX_LEVEL = 255f
    private const val CHANNEL_STEP = 31
    private const val ROW_STEP = 7
    private const val COLUMN_STEP = 3

    fun tensor(size: Int, centred: Boolean): FloatArray = tensor(size, size, centred)

    fun tensor(width: Int, height: Int, centred: Boolean): FloatArray {
        val values = FloatArray(PixelTensor.CHANNELS * width * height)

        var index = 0

        for (channel in 0 until PixelTensor.CHANNELS) {
            for (row in 0 until height) {
                for (column in 0 until width) {
                    val unit = ((channel * CHANNEL_STEP + row * ROW_STEP + column * COLUMN_STEP) % LEVELS) / MAX_LEVEL

                    values[index++] = if (centred) unit * 2f - 1f else unit
                }
            }
        }

        return values
    }
}
