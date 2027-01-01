package org.optigate.app.device

import android.os.Environment
import java.io.File
import org.optigate.app.core.HiddenFile

/**
 * The photos and videos Android's media index leaves out (internal #534,
 * the internal design notes 4.2 #5): folders marked `.nomedia`, or
 * named with a leading dot, and everything under them. Messaging apps keep
 * their media there, and teens hide pictures there. Needs all-files access,
 * which only adb can grant. Files are listed by name, size and last change;
 * none is opened, and only photo and video names are kept.
 */
class HiddenMedia(private val root: File = Environment.getExternalStorageDirectory()) {

    /** Other apps' own folders: Android keeps them private even with all-files access. */
    private val unreadable: Set<File> = PRIVATE_FOLDERS.map { File(root, it) }.toSet()

    fun allowed(): Boolean = Environment.isExternalStorageManager()

    /** A found hidden item's file, from the path its key names. */
    fun file(path: String): File = File(root, path)

    /** The hidden folders, walked from the storage's root. */
    fun folders(): List<File> {
        val found = mutableListOf<File>()

        walk(root, hidden = false, depth = 0, found)

        return found
    }

    fun files(folders: List<File>): List<HiddenFile> =
        folders.flatMap { folder -> folder.listFiles().orEmpty().filter { it.isFile }.mapNotNull { describe(it) } }

    private fun walk(folder: File, hidden: Boolean, depth: Int, found: MutableList<File>) {
        if (depth > MAX_DEPTH || found.size >= MAX_FOLDERS || folder in unreadable) {
            return
        }

        val children = folder.listFiles() ?: return

        val inside = hidden || folder.name.startsWith(DOT) || children.any { it.name == NO_MEDIA }

        if (inside) {
            found.add(folder)
        }

        children.filter { it.isDirectory }.forEach { walk(it, inside, depth + 1, found) }
    }

    private fun describe(file: File): HiddenFile? {
        val type = TYPES[file.extension.lowercase()] ?: return null

        return HiddenFile(file.relativeTo(root).invariantSeparatorsPath, file.length(), file.lastModified(), type)
    }

    private companion object {
        const val NO_MEDIA = ".nomedia"
        const val DOT = "."
        const val MAX_DEPTH = 12
        const val MAX_FOLDERS = 2_000

        val PRIVATE_FOLDERS = listOf("Android/data", "Android/obb")

        val TYPES: Map<String, String> = mapOf(
            "jpg" to "image/jpeg",
            "jpeg" to "image/jpeg",
            "png" to "image/png",
            "webp" to "image/webp",
            "heic" to "image/heic",
            "heif" to "image/heif",
            "gif" to "image/gif",
            "mp4" to "video/mp4",
            "mov" to "video/quicktime",
            "3gp" to "video/3gpp",
            "webm" to "video/webm",
            "mkv" to "video/x-matroska",
        )
    }
}
