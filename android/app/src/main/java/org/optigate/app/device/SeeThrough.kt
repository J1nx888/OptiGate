package org.optigate.app.device

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import org.optigate.app.core.Opacity

/** A decoded picture with regard to its see-through pixels (internal #534, design note 4.3): what they show is up to what is behind. */
class SeeThrough(private val bitmap: Bitmap) {

    fun any(): Boolean {
        if (!bitmap.hasAlpha()) {
            return false
        }

        return !Opacity(ArgbPixels(bitmap).read()).full()
    }

    /** How it can be seen: as it is, or on black and on white, as apps show it. */
    fun views(): List<Bitmap> = if (any()) listOf(on(Color.BLACK), on(Color.WHITE)) else listOf(bitmap)

    private fun on(background: Int): Bitmap =
        Bitmap.createBitmap(bitmap.width, bitmap.height, Bitmap.Config.ARGB_8888).also { view ->
            Canvas(view).apply {
                drawColor(background)
                drawBitmap(bitmap, 0f, 0f, null)
            }
        }
}
