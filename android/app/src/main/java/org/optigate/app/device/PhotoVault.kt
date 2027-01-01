package org.optigate.app.device

import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.security.GeneralSecurityException
import java.security.MessageDigest
import java.security.ProviderException
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.SecretKeySpec
import org.optigate.app.core.QueuedPhoto
import org.optigate.app.core.Sealer

/**
 * The sealed photos in noBackupFilesDir/safety-queue/ (internal #534, design
 * note 4.7), each in parts under a key of its own, kept beside them only
 * wrapped by the phone's (`wrapper`). Destroying one removes its key first.
 * A flagged video (step 4c) is sealed as it's written, a part at a time,
 * never held whole.
 */
class PhotoVault(private val folder: File, private val wrapper: () -> SecretKey, private val forgetWrapper: () -> Unit) {

    /** False, with nothing kept, when it couldn't be sealed. */
    fun seal(photo: QueuedPhoto, bytes: ByteArray): Boolean =
        try {
            write(photo, bytes)
            true
        } catch (e: IOException) {
            destroy(photo.id)
            false
        } catch (e: GeneralSecurityException) {
            destroy(photo.id)
            false
        } catch (e: ProviderException) {
            destroy(photo.id)
            false
        }

    /**
     * A video: `write` hands its pieces on in order. Its size and SHA-256,
     * or null, with nothing kept, when it couldn't be read or sealed.
     */
    fun sealStream(id: String, write: ((ByteArray) -> Unit) -> Unit): SealedFile? =
        try {
            stream(id, write)
        } catch (e: IOException) {
            destroy(id)
            null
        } catch (e: GeneralSecurityException) {
            destroy(id)
            null
        } catch (e: ProviderException) {
            destroy(id)
            null
        }

    /** Null when it can't be opened any more; a Keystore that fails for now throws. */
    fun part(photo: QueuedPhoto, index: Int): ByteArray? =
        try {
            val wrapped = Sealer(wrapper()).open(keyFile(photo.id).readBytes(), photo.id)

            Sealer(SecretKeySpec(wrapped, ALGORITHM)).open(partFile(photo.id, index).readBytes(), name(photo.id, index))
        } catch (e: IOException) {
            null
        } catch (e: GeneralSecurityException) {
            null
        }

    fun ids(): Set<String> = folder.list()?.toSet().orEmpty()

    fun destroy(id: String) {
        keyFile(id).delete()
        photoFolder(id).deleteRecursively()
    }

    /** Nothing sealed can be opened again, even a copy. */
    fun clear() {
        forgetWrapper()
        folder.deleteRecursively()
    }

    private fun write(photo: QueuedPhoto, bytes: ByteArray) {
        val sealer = Sealer(newKey(photo.id))

        repeat(photo.parts) { index ->
            keep(partFile(photo.id, index), sealer.seal(bytes.sliceArray(photo.part(index)), name(photo.id, index)))
        }
    }

    private fun stream(id: String, write: ((ByteArray) -> Unit) -> Unit): SealedFile {
        val sealer = Sealer(newKey(id))
        val digest = MessageDigest.getInstance(SHA_256)
        val part = ByteArray(QueuedPhoto.PART_BYTES)
        var filled = 0
        var index = 0
        var size = 0L

        fun sealPart() {
            keep(partFile(id, index), sealer.seal(part.copyOf(filled), name(id, index)))
            index += 1
            filled = 0
        }

        write { piece ->
            var at = 0

            digest.update(piece)
            size += piece.size

            while (at < piece.size) {
                val take = minOf(piece.size - at, part.size - filled)

                System.arraycopy(piece, at, part, filled, take)
                filled += take
                at += take

                if (filled == part.size) sealPart()
            }
        }

        if (filled > 0) sealPart()

        return SealedFile(size, digest.digest().joinToString(separator = "") { HEX_BYTE.format(it) })
    }

    /** A key of its own, kept only wrapped by the phone's. */
    private fun newKey(id: String): SecretKey {
        val key = KeyGenerator.getInstance(ALGORITHM).apply { init(KEY_BITS) }.generateKey()

        if (!photoFolder(id).mkdirs()) {
            throw IOException("the file's folder couldn't be made")
        }

        keep(keyFile(id), Sealer(wrapper()).seal(key.encoded, id))

        return key
    }

    private fun keep(file: File, bytes: ByteArray) {
        FileOutputStream(file).use { out ->
            out.write(bytes)
            out.fd.sync()
        }
    }

    private fun photoFolder(id: String) = File(folder, id)

    private fun keyFile(id: String) = File(photoFolder(id), KEY)

    private fun partFile(id: String, index: Int) = File(photoFolder(id), index.toString())

    private fun name(id: String, index: Int) = "$id:$index"

    private companion object {
        const val ALGORITHM = "AES"
        const val KEY_BITS = 256
        const val KEY = "key"
        const val SHA_256 = "SHA-256"
        const val HEX_BYTE = "%02x"
    }
}

/** A file sealed as it was written: how long it is, and its SHA-256 as the box writes it. */
class SealedFile(val sizeBytes: Long, val sha256: String)
