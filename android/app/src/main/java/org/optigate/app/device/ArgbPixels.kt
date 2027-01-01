package org.optigate.app.device

import android.graphics.Bitmap

/** A bitmap's pixels, as ARGB, row by row. */
class ArgbPixels(private val bitmap: Bitmap) {

    fun read(): IntArray =
        IntArray(bitmap.width * bitmap.height).also { bitmap.getPixels(it, 0, bitmap.width, 0, 0, bitmap.width, bitmap.height) }
}
