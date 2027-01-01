package org.optigate.app.device

import java.io.File
import java.io.FileOutputStream
import org.optigate.app.core.ModelFile
import org.optigate.app.core.Sha256

/**
 * The model files downloaded from the box (internal #534, design note 4.9), in
 * noBackupFilesDir/models/: each under its SHA-256, so a new version lands
 * beside the old one, and a download in progress beside it as a part. The
 * child can't clear them: the device owner blocks clearing the app's data.
 */
class ModelStore(private val folder: File) {

    fun file(entry: ModelFile): File = File(folder, entry.sha256)

    fun has(entry: ModelFile): Boolean = file(entry).length() == entry.size

    /** How much a download in progress has; a part longer than the file starts again. */
    fun received(entry: ModelFile): Long {
        val part = part(entry)

        if (part.length() > entry.size) {
            part.delete()
        }

        return part.length()
    }

    fun append(entry: ModelFile, bytes: ByteArray) {
        folder.mkdirs()

        FileOutputStream(part(entry), APPEND).use { out ->
            out.write(bytes)
            out.fd.sync()
        }
    }

    /** The whole download, kept only when it is the file the app pins; false when it was deleted. */
    fun finish(entry: ModelFile): Boolean {
        val part = part(entry)

        if (part.length() != entry.size || Sha256.of(part).toString() != entry.sha256) {
            part.delete()
            return false
        }

        return part.renameTo(file(entry))
    }

    fun delete(entry: ModelFile) {
        file(entry).delete()
        part(entry).delete()
    }

    /** Every file but `kept`'s, downloads in progress included: an older version, once the new one passed. */
    fun keepOnly(kept: List<ModelFile>) {
        val names = kept.flatMap { listOf(it.sha256, part(it).name) }.toSet()

        folder.listFiles()?.filterNot { it.name in names }?.forEach { it.delete() }
    }

    fun clear() {
        folder.deleteRecursively()
    }

    private fun part(entry: ModelFile): File = File(folder, entry.sha256 + PART)

    private companion object {
        const val PART = ".part"
        const val APPEND = true
    }
}
