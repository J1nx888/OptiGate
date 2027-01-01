package org.optigate.app.spike

import android.os.Environment
import java.io.File
import org.json.JSONObject

/**
 * Finds folders marked `.nomedia` (hidden from Android's media index) and
 * counts the photos and videos in each, by file name only (design note
 * 4.1, 12.2 #3). Needs all-files access, which only adb can grant.
 */
class HiddenFolders(private val root: File = Environment.getExternalStorageDirectory()) {

    fun allowed(): Boolean = Environment.isExternalStorageManager()

    fun find(): List<JSONObject> {
        val found = mutableListOf<JSONObject>()

        walk(root, depth = 0, found)

        return found
    }

    private fun walk(folder: File, depth: Int, found: MutableList<JSONObject>) {
        if (depth > MAX_DEPTH || found.size >= MAX_FOLDERS || folder.name in SKIPPED) {
            return
        }

        val children = folder.listFiles() ?: return

        if (children.any { it.name == NO_MEDIA }) {
            found.add(describe(folder, children))
        }

        children.filter { it.isDirectory }.forEach { walk(it, depth + 1, found) }
    }

    private fun describe(folder: File, children: Array<File>): JSONObject {
        val extensions = children.filter { it.isFile }.map { it.extension.lowercase() }

        return JSONObject()
            .put("path", folder.relativeTo(root).path)
            .put("images", extensions.count { it in IMAGE_EXTENSIONS })
            .put("videos", extensions.count { it in VIDEO_EXTENSIONS })
            .put("files", extensions.size)
    }

    private companion object {
        const val NO_MEDIA = ".nomedia"
        const val MAX_DEPTH = 8
        const val MAX_FOLDERS = 500

        // Other apps' private folders: unreadable, and out of scope.
        val SKIPPED = setOf("data", "obb")

        val IMAGE_EXTENSIONS = setOf("jpg", "jpeg", "png", "webp", "heic", "heif", "gif")
        val VIDEO_EXTENSIONS = setOf("mp4", "mov", "3gp", "webm", "mkv")
    }
}
