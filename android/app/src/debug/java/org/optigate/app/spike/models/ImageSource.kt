package org.optigate.app.spike.models

import android.content.ContentUris
import android.content.Context
import android.graphics.Bitmap
import android.graphics.ImageDecoder
import android.net.Uri
import android.provider.MediaStore
import org.optigate.app.device.PhotoDecoder

/**
 * The phone's newest photos, decoded small enough for the models (the
 * longest side at most MAX_SIDE). Only their pixels are used; no name,
 * path or result per photo is ever logged.
 */
class ImageSource(private val context: Context) {

    fun newest(limit: Int): List<Uri> {
        require(limit > 0) { "limit must be positive" }

        val collection = MediaStore.Images.Media.EXTERNAL_CONTENT_URI

        val cursor = context.contentResolver.query(
            collection, arrayOf(MediaStore.Images.Media._ID), null, null, "${MediaStore.Images.Media.DATE_ADDED} DESC",
        ) ?: return emptyList()

        return cursor.use { rows ->
            val uris = mutableListOf<Uri>()

            while (rows.moveToNext() && uris.size < limit) {
                uris.add(ContentUris.withAppendedId(collection, rows.getLong(0)))
            }

            uris
        }
    }

    /** Every photo in one folder (MediaStore's RELATIVE_PATH, e.g. "Pictures/OptiGateFloor/"), oldest first. */
    fun inFolder(relativePath: String): List<Uri> {
        val collection = MediaStore.Images.Media.EXTERNAL_CONTENT_URI

        val cursor = context.contentResolver.query(
            collection,
            arrayOf(MediaStore.Images.Media._ID),
            "${MediaStore.Images.Media.RELATIVE_PATH} = ?",
            arrayOf(relativePath),
            "${MediaStore.Images.Media._ID} ASC",
        ) ?: return emptyList()

        return cursor.use { rows ->
            buildList {
                while (rows.moveToNext()) {
                    add(ContentUris.withAppendedId(collection, rows.getLong(0)))
                }
            }
        }
    }

    fun decode(uri: Uri): Bitmap = PhotoDecoder().decode(ImageDecoder.createSource(context.contentResolver, uri))

    companion object {
        const val MAX_SIDE = PhotoDecoder.MAX_SIDE
    }
}
