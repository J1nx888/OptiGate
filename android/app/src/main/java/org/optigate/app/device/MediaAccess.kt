package org.optigate.app.device

import android.Manifest
import android.content.ContentResolver
import android.content.Context
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.provider.MediaStore
import org.optigate.app.core.MediaAccessState

/**
 * The app's access to the phone's photos and videos for safety scanning
 * (internal #534, the internal design notes 4.1). The device owner grants
 * the media permissions only while a parent has scanning on, and a grant it
 * sets is locked: the child can't revoke it or narrow it to selected photos.
 * All-files access can't be granted or locked by a device owner; it's set
 * over USB at setup (android/README.md) and only checked here.
 */
class MediaAccess(private val context: Context) {

    private val grants = OwnerGrants(context, PERMISSIONS)

    /** True when Android granted every media permission scanning needs. */
    fun allow(): Boolean = grants.allow()

    fun deny() {
        grants.deny()
    }

    fun permissions(): List<String> = grants.permissions()

    /** What scanning can reach right now; reads only whether one row id can be read, never a file. */
    fun state(): MediaAccessState =
        MediaAccessState(granted = grants.granted(), readable = readable(), allFiles = Environment.isExternalStorageManager())

    private fun readable(): Boolean = COLLECTIONS.all { canQuery(it) }

    private fun canQuery(collection: Uri): Boolean {
        val oneRow = Bundle().apply { putInt(ContentResolver.QUERY_ARG_LIMIT, ONE_ROW) }

        return try {
            context.contentResolver.query(collection, ID_ONLY, oneRow, null)?.use { true } ?: false
        } catch (e: SecurityException) {
            false
        }
    }

    private companion object {
        const val ONE_ROW = 1

        val ID_ONLY = arrayOf(MediaStore.MediaColumns._ID)

        val COLLECTIONS: List<Uri> = listOf(
            MediaStore.Images.Media.getContentUri(MediaStore.VOLUME_EXTERNAL),
            MediaStore.Video.Media.getContentUri(MediaStore.VOLUME_EXTERNAL),
        )

        /** The photo location permission only once reading is granted; Android 13 split reading by type. */
        val PERMISSIONS: List<String> =
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                listOf(
                    Manifest.permission.READ_MEDIA_IMAGES,
                    Manifest.permission.READ_MEDIA_VIDEO,
                    Manifest.permission.ACCESS_MEDIA_LOCATION,
                )
            } else {
                listOf(Manifest.permission.READ_EXTERNAL_STORAGE, Manifest.permission.ACCESS_MEDIA_LOCATION)
            }
    }
}
