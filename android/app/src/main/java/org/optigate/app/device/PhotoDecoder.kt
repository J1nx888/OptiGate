package org.optigate.app.device

import android.graphics.Bitmap
import android.graphics.ImageDecoder

/**
 * A photo decoded in memory, small enough for the models (the longest side
 * at most `maxSide`), with software pixels the models read (internal #534, design
 * note 4.3). No image library: they write thumbnails to disk.
 */
class PhotoDecoder(private val maxSide: Int = MAX_SIDE) {

    /** `seen`: told about the photo itself, before it is scaled. */
    fun decode(source: ImageDecoder.Source, seen: (ImageDecoder.ImageInfo) -> Unit = {}): Bitmap =
        ImageDecoder.decodeBitmap(source) { decoder, info, _ ->
            seen(info)

            decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE

            val longest = maxOf(info.size.width, info.size.height)

            if (longest > maxSide) {
                val ratio = maxSide.toFloat() / longest

                decoder.setTargetSize((info.size.width * ratio).toInt(), (info.size.height * ratio).toInt())
            }
        }

    companion object {
        const val MAX_SIDE = 1024

        /** Every pixel, for the closer look (slice 3d). */
        const val OWN_DETAIL = Int.MAX_VALUE
    }
}
