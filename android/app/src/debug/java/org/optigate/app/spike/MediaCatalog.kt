package org.optigate.app.spike

import android.content.ContentResolver
import android.content.Context
import android.database.Cursor
import android.net.Uri
import android.os.Bundle
import android.provider.MediaStore

/**
 * Reads Android's media index (images, videos, downloads), trashed and
 * pending rows included. Metadata only: no file is ever opened.
 */
class MediaCatalog(private val context: Context) {

    private val resolver: ContentResolver = context.contentResolver

    fun version(): String = MediaStore.getVersion(context, MediaStore.VOLUME_EXTERNAL_PRIMARY)

    fun generation(): Long = MediaStore.getGeneration(context, MediaStore.VOLUME_EXTERNAL_PRIMARY)

    fun all(): List<MediaItem> = COLLECTIONS.flatMap { (name, uri) -> read(name, uri) }

    private fun read(collection: String, uri: Uri): List<MediaItem> {
        val arguments = Bundle().apply {
            putInt(MediaStore.QUERY_ARG_MATCH_TRASHED, MediaStore.MATCH_INCLUDE)
            putInt(MediaStore.QUERY_ARG_MATCH_PENDING, MediaStore.MATCH_INCLUDE)
        }

        val cursor = resolver.query(uri, PROJECTION, arguments, null) ?: return emptyList()

        return cursor.use { rows ->
            val items = mutableListOf<MediaItem>()

            while (rows.moveToNext()) {
                items.add(item(collection, rows))
            }

            items
        }
    }

    private fun item(collection: String, row: Cursor): MediaItem =
        MediaItem(
            collection = collection,
            id = row.getLong(row.getColumnIndexOrThrow(MediaStore.MediaColumns._ID)),
            relativePath = text(row, MediaStore.MediaColumns.RELATIVE_PATH),
            ownerPackage = text(row, MediaStore.MediaColumns.OWNER_PACKAGE_NAME),
            mimeType = text(row, MediaStore.MediaColumns.MIME_TYPE),
            sizeBytes = row.getLong(row.getColumnIndexOrThrow(MediaStore.MediaColumns.SIZE)),
            addedMs = row.getLong(row.getColumnIndexOrThrow(MediaStore.MediaColumns.DATE_ADDED)) * MS_PER_SECOND,
            generation = row.getLong(row.getColumnIndexOrThrow(MediaStore.MediaColumns.GENERATION_ADDED)),
            trashed = row.getInt(row.getColumnIndexOrThrow(MediaStore.MediaColumns.IS_TRASHED)) == TRUE,
            pending = row.getInt(row.getColumnIndexOrThrow(MediaStore.MediaColumns.IS_PENDING)) == TRUE,
        )

    private fun text(row: Cursor, column: String): String =
        row.getString(row.getColumnIndexOrThrow(column)).orEmpty()

    companion object {
        const val IMAGES = "images"
        const val VIDEO = "video"
        const val DOWNLOADS = "downloads"

        /** The collections a content trigger watches (Downloads has no trigger of its own here). */
        val WATCHED: List<Uri> = listOf(
            MediaStore.Images.Media.getContentUri(MediaStore.VOLUME_EXTERNAL),
            MediaStore.Video.Media.getContentUri(MediaStore.VOLUME_EXTERNAL),
        )

        private val COLLECTIONS: List<Pair<String, Uri>> = listOf(
            IMAGES to MediaStore.Images.Media.getContentUri(MediaStore.VOLUME_EXTERNAL),
            VIDEO to MediaStore.Video.Media.getContentUri(MediaStore.VOLUME_EXTERNAL),
            DOWNLOADS to MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL),
        )

        private val PROJECTION = arrayOf(
            MediaStore.MediaColumns._ID,
            MediaStore.MediaColumns.RELATIVE_PATH,
            MediaStore.MediaColumns.OWNER_PACKAGE_NAME,
            MediaStore.MediaColumns.MIME_TYPE,
            MediaStore.MediaColumns.SIZE,
            MediaStore.MediaColumns.DATE_ADDED,
            MediaStore.MediaColumns.GENERATION_ADDED,
            MediaStore.MediaColumns.IS_TRASHED,
            MediaStore.MediaColumns.IS_PENDING,
        )

        private const val MS_PER_SECOND = 1000L
        private const val TRUE = 1
    }
}
