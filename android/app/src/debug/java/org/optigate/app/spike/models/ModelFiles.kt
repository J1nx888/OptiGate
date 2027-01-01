package org.optigate.app.spike.models

import android.content.Context
import java.io.File
import org.optigate.app.core.Sha256

/**
 * The model files pushed to the spike over adb (the internal experiment notes,
 * section 6), in the app's own storage, and the manifest convert.py wrote
 * for them. A file is used only if its SHA-256 matches the manifest.
 */
class ModelFiles(private val folder: File) {

    private val expected: Map<String, String> by lazy { manifest() }

    fun present(): Boolean = File(folder, MANIFEST).exists()

    fun has(name: String): Boolean = name in expected && File(folder, name).exists()

    fun names(): Set<String> = expected.keys

    /** The file, after checking it against the manifest. */
    fun verified(name: String): File {
        val file = File(folder, name)

        val want = expected[name] ?: throw IllegalStateException("$name isn't in the manifest")

        check(file.exists()) { "$name wasn't pushed" }

        val actual = Sha256.of(file).toString()

        check(actual == want) { "$name doesn't match the manifest" }

        return file
    }

    fun text(name: String): String = verified(name).readText()

    private fun manifest(): Map<String, String> =
        File(folder, MANIFEST).readLines()
            .filter { it.isNotBlank() && !it.startsWith(COMMENT) }
            .map { it.trim().split(WHITESPACE) }
            .associate { columns -> columns[FILE_COLUMN] to columns[SHA_COLUMN] }

    companion object {
        private const val DIRECTORY = "models"
        private const val MANIFEST = "manifest.txt"
        private const val COMMENT = "#"
        private const val FILE_COLUMN = 0
        private const val SHA_COLUMN = 4
        private val WHITESPACE = Regex("\\s+")

        fun of(context: Context): ModelFiles = ModelFiles(File(context.filesDir, DIRECTORY))
    }
}
