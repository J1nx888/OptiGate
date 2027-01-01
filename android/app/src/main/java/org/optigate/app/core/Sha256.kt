package org.optigate.app.core

import java.io.File
import java.security.MessageDigest

/** The SHA-256 of some bytes or a file, written as lowercase hex as the box writes it. */
class Sha256 private constructor(private val hex: String) {

    constructor(bytes: ByteArray) : this(hexOf(digest().apply { update(bytes) }))

    override fun toString(): String = hex

    companion object {
        private const val ALGORITHM = "SHA-256"
        private const val HEX_BYTE = "%02x"
        private const val CHUNK_BYTES = 1024 * 1024

        /** Read in chunks: a model or the app is too large to hold whole. */
        fun of(file: File): Sha256 {
            val digest = digest()

            file.inputStream().use { input ->
                val buffer = ByteArray(CHUNK_BYTES)

                while (true) {
                    val read = input.read(buffer)

                    if (read < 0) {
                        break
                    }

                    digest.update(buffer, 0, read)
                }
            }

            return Sha256(hexOf(digest))
        }

        private fun digest(): MessageDigest = MessageDigest.getInstance(ALGORITHM)

        private fun hexOf(digest: MessageDigest): String =
            digest.digest().joinToString(separator = "") { byte -> HEX_BYTE.format(byte) }
    }
}
