package org.optigate.app.device

import android.graphics.Bitmap
import android.graphics.ImageDecoder
import android.graphics.Matrix
import java.nio.ByteBuffer
import org.optigate.app.core.PhotoOrientation
import org.optigate.app.core.PlainPhoto

/** A stripped photo as a parent will see it (internal #534, design note 4.7): decoded in memory, then turned upright. */
class UprightPhoto(private val decoder: PhotoDecoder) {

    /** Null when it is see-through: a parent would see it on another background than the models did. */
    fun decode(photo: PlainPhoto): Bitmap? {
        val stored = decoder.decode(ImageDecoder.createSource(ByteBuffer.wrap(photo.bytes)))

        if (SeeThrough(stored).any()) {
            stored.recycle()
            return null
        }

        if (photo.orientation == PhotoOrientation.UPRIGHT) {
            return stored
        }

        val turn = Matrix().apply {
            setRotate(photo.orientation.degrees.toFloat())

            if (photo.orientation.mirrored) {
                postScale(MIRROR, KEEP)
            }
        }

        return Bitmap.createBitmap(stored, 0, 0, stored.width, stored.height, turn, true).also { stored.recycle() }
    }

    private companion object {
        const val MIRROR = -1f
        const val KEEP = 1f
    }
}
