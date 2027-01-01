package org.optigate.app.device

import org.junit.Assert.assertEquals
import org.junit.Test

/** Values computed by convert.py's SyntheticImage (numpy float32), which golden.json was made from. */
class SyntheticImageTest {

    private val size = 64

    private fun at(values: FloatArray, channel: Int, row: Int, column: Int): Float = values[(channel * size + row) * size + column]

    @Test
    fun unitValuesMatchThePc() {
        val values = SyntheticImage.tensor(size, centred = false)

        assertEquals(0.0f, at(values, 0, 0, 0), 0f)
        assertEquals(0.21176470816135406f, at(values, 1, 2, 3), 0f)
        assertEquals(0.9254902005195618f, at(values, 2, 40, 50), 0f)
        assertEquals(0.7058823704719543f, at(values, 2, 63, 63), 0f)
    }

    @Test
    fun centredValuesMatchThePc() {
        val values = SyntheticImage.tensor(size, centred = true)

        assertEquals(-1.0f, at(values, 0, 0, 0), 0f)
        assertEquals(-0.5764706134796143f, at(values, 1, 2, 3), 0f)
        assertEquals(0.8509804010391235f, at(values, 2, 40, 50), 0f)
        assertEquals(0.4117647409439087f, at(values, 2, 63, 63), 0f)
    }

    @Test
    fun aWidePictureMatchesThePc() {
        val width = 32
        val height = 16
        val values = SyntheticImage.tensor(width, height, centred = true)

        assertEquals(PixelTensor.CHANNELS * width * height, values.size)
        assertEquals(-0.5764706134796143f, values[(height + 2) * width + 3], 0f)
        assertEquals(-0.9686274528503418f, values[(2 * height + 15) * width + 31], 0f)
        assertEquals(-0.270588219165802f, values[31], 0f)
    }
}
