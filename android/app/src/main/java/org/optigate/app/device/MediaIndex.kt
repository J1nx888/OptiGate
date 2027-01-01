package org.optigate.app.device

import android.content.ContentResolver
import android.content.ContentUris
import android.content.Context
import android.database.Cursor
import android.net.Uri
import android.os.Bundle
import android.provider.MediaStore
import java.util.concurrent.TimeUnit
import org.optigate.app.core.FoundItem
import org.optigate.app.core.MediaRow
import org.optigate.app.core.SetupWindow

/**
 * Reads Android's index of photos and videos on the phone's own storage
 * (internal #534, the internal design notes 4.2 #3). Metadata only: no file
 * is ever opened. Rows still being written and trashed rows are read too.
 */
class MediaIndex(private val context: Context) {

    fun version(): String = MediaStore.getVersion(context, VOLUME)

    fun generation(): Long = MediaStore.getGeneration(context, VOLUME)

    /** Rows added or changed after `generation`. */
    fun changedSince(generation: Long): List<MediaRow> =
        COLLECTIONS.flatMap { (name, uri) ->
            read(name, uri, "${MediaStore.MediaColumns.GENERATION_MODIFIED} > ?", listOf(generation))
        }

    /**
     * The finished photos and videos already in the index that `window`
     * reaches (slice 3e; videos since step 4b), each dated, found at
     * `foundMs`. `collections`: only those, for a phone that listed its
     * photos before videos were checked.
     */
    fun existing(window: SetupWindow, foundMs: Long, collections: Set<String> = ALL): List<FoundItem> {
        val arguments = Bundle().apply {
            putString(
                ContentResolver.QUERY_ARG_SQL_SELECTION,
                "${MediaStore.MediaColumns.IS_PENDING} = 0 AND ${MediaStore.MediaColumns.SIZE} > 0 AND " +
                    "(${MediaStore.MediaColumns.DATE_TAKEN} >= ? OR ${MediaStore.MediaColumns.DATE_ADDED} >= ?)",
            )
            putStringArray(
                ContentResolver.QUERY_ARG_SQL_SELECTION_ARGS,
                arrayOf(window.fromMs.toString(), TimeUnit.MILLISECONDS.toSeconds(window.fromMs).toString()),
            )
            putInt(MediaStore.QUERY_ARG_MATCH_TRASHED, MediaStore.MATCH_INCLUDE)
        }

        return COLLECTIONS.filter { it.first in collections }.flatMap { (collection, uri) -> dated(collection, uri, arguments, window, foundMs) }
    }

    private fun dated(collection: String, uri: Uri, arguments: Bundle, window: SetupWindow, foundMs: Long): List<FoundItem> {
        val cursor = context.contentResolver.query(uri, PROJECTION + DATES, arguments, null) ?: return emptyList()

        return cursor.use { rows ->
            val found = mutableListOf<FoundItem>()

            while (rows.moveToNext()) {
                val taken = rows.getColumnIndexOrThrow(MediaStore.MediaColumns.DATE_TAKEN)
                    .let { if (rows.isNull(it)) null else rows.getLong(it) }
                val added = TimeUnit.SECONDS.toMillis(rows.getLong(rows.getColumnIndexOrThrow(MediaStore.MediaColumns.DATE_ADDED)))

                window.dated(taken, added)?.let { found.add(row(collection, rows).found(foundMs).dated(it)) }
            }

            found
        }
    }

    /** Which of `keys` are still in the index. */
    fun present(keys: Set<String>): Set<String> =
        COLLECTIONS.flatMap { (name, uri) ->
            val ids = keys
                .filter { it.startsWith(name + MediaRow.SEPARATOR) }
                .map { it.substringAfter(MediaRow.SEPARATOR).toLong() }

            ids.chunked(IDS_PER_QUERY).flatMap { chunk ->
                val marks = chunk.joinToString(",") { "?" }

                read(name, uri, "${MediaStore.MediaColumns._ID} IN ($marks)", chunk).map { it.key }
            }
        }.toSet()

    private fun read(collection: String, uri: Uri, selection: String, values: List<Long>): List<MediaRow> {
        val arguments = Bundle().apply {
            putString(ContentResolver.QUERY_ARG_SQL_SELECTION, selection)
            putStringArray(ContentResolver.QUERY_ARG_SQL_SELECTION_ARGS, values.map { it.toString() }.toTypedArray())
            putInt(MediaStore.QUERY_ARG_MATCH_PENDING, MediaStore.MATCH_INCLUDE)
            putInt(MediaStore.QUERY_ARG_MATCH_TRASHED, MediaStore.MATCH_INCLUDE)
        }

        val cursor = context.contentResolver.query(uri, PROJECTION, arguments, null) ?: return emptyList()

        return cursor.use { rows ->
            val found = mutableListOf<MediaRow>()

            while (rows.moveToNext()) {
                found.add(row(collection, rows))
            }

            found
        }
    }

    private fun row(collection: String, row: Cursor): MediaRow =
        MediaRow(
            collection = collection,
            id = row.getLong(row.getColumnIndexOrThrow(MediaStore.MediaColumns._ID)),
            name = text(row, MediaStore.MediaColumns.DISPLAY_NAME),
            sizeBytes = row.getLong(row.getColumnIndexOrThrow(MediaStore.MediaColumns.SIZE)),
            pending = row.getInt(row.getColumnIndexOrThrow(MediaStore.MediaColumns.IS_PENDING)) == TRUE,
            trashed = row.getInt(row.getColumnIndexOrThrow(MediaStore.MediaColumns.IS_TRASHED)) == TRUE,
            mimeType = text(row, MediaStore.MediaColumns.MIME_TYPE),
            folder = text(row, MediaStore.MediaColumns.RELATIVE_PATH),
            ownerPackage = text(row, MediaStore.MediaColumns.OWNER_PACKAGE_NAME),
            generation = row.getLong(row.getColumnIndexOrThrow(MediaStore.MediaColumns.GENERATION_MODIFIED)),
        )

    private fun text(row: Cursor, column: String): String = row.getString(row.getColumnIndexOrThrow(column)).orEmpty()

    /** The content address of an index item's key, in the collection it names; null for a hidden file's key. */
    fun uri(key: String): Uri? = COLLECTIONS.firstNotNullOfOrNull { uri(key, it.first) }

    /** The content address of an index item's key in `collection` ("images:42"); null for any other key. */
    fun uri(key: String, collection: String): Uri? {
        val parts = key.split(MediaRow.SEPARATOR, limit = 2)

        if (parts.size != 2 || parts[0] != collection) {
            return null
        }

        val base = COLLECTIONS.firstOrNull { it.first == collection }?.second ?: return null

        return parts[1].toLongOrNull()?.let { ContentUris.withAppendedId(base, it) }
    }

    companion object {
        /** The phone's own storage; generations are counted per volume. */
        private const val VOLUME = MediaStore.VOLUME_EXTERNAL_PRIMARY

        /** Well under SQLite's limit on query arguments. */
        private const val IDS_PER_QUERY = 500

        private const val TRUE = 1
        private const val IMAGES = "images"

        /** The index's videos, for a phone that listed only its photos before. */
        const val VIDEO = "video"

        /** Read for the setup scan only: when a photo was taken (ms, may be missing) and added (seconds). */
        private val DATES = arrayOf(MediaStore.MediaColumns.DATE_TAKEN, MediaStore.MediaColumns.DATE_ADDED)

        private val COLLECTIONS: List<Pair<String, Uri>> = listOf(
            IMAGES to MediaStore.Images.Media.getContentUri(VOLUME),
            VIDEO to MediaStore.Video.Media.getContentUri(VOLUME),
        )

        private val ALL = setOf(IMAGES, VIDEO)

        private val PROJECTION = arrayOf(
            MediaStore.MediaColumns._ID,
            MediaStore.MediaColumns.DISPLAY_NAME,
            MediaStore.MediaColumns.SIZE,
            MediaStore.MediaColumns.IS_PENDING,
            MediaStore.MediaColumns.IS_TRASHED,
            MediaStore.MediaColumns.MIME_TYPE,
            MediaStore.MediaColumns.RELATIVE_PATH,
            MediaStore.MediaColumns.OWNER_PACKAGE_NAME,
            MediaStore.MediaColumns.GENERATION_MODIFIED,
        )
    }
}
