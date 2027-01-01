package org.optigate.app.device

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import java.io.InputStream
import javax.crypto.KeyGenerator
import javax.crypto.Mac

/**
 * A photo's keyed content hash (internal #534, design note 12.4 #3): an
 * HMAC-SHA256 under a key made in the Keystore, which never leaves it. A
 * file restored from a Recycle bin comes back as a new row, and its hash
 * says it was already checked. A flagged photo's alert carries it. A
 * video's is taken as it's read, a part at a time (step 4b).
 */
class ContentHash(private val keystore: AndroidKeystore) {

    fun of(bytes: ByteArray): String = hex(mac().doFinal(bytes))

    fun of(stream: InputStream): String {
        val mac = mac()
        val part = ByteArray(PART_BYTES)

        while (true) {
            val read = stream.read(part)

            if (read < 0) {
                return hex(mac.doFinal())
            }

            mac.update(part, 0, read)
        }
    }

    private fun mac(): Mac = Mac.getInstance(ALGORITHM).apply { init(key()) }

    private fun hex(digest: ByteArray): String = digest.joinToString(separator = "") { HEX_BYTE.format(it) }

    private fun key() =
        if (keystore.has(ALIAS)) {
            keystore.secretKey(ALIAS)
        } else {
            KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_HMAC_SHA256, AndroidKeystore.PROVIDER)
                .apply { init(KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_SIGN).build()) }
                .generateKey()
        }

    private companion object {
        const val ALIAS = "optigate-safety-content-hash"
        const val ALGORITHM = "HmacSHA256"
        const val HEX_BYTE = "%02x"
        const val PART_BYTES = 1024 * 1024
    }
}
