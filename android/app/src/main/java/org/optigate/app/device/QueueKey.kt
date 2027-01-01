package org.optigate.app.device

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.security.keystore.StrongBoxUnavailableException
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey

/** The Keystore key that wraps each sealed photo's own (internal #534, design note 4.7), in StrongBox when there is one. */
class QueueKey(private val keystore: AndroidKeystore) {

    fun get(): SecretKey = if (keystore.has(ALIAS)) keystore.secretKey(ALIAS) else make()

    fun forget() {
        keystore.delete(ALIAS)
    }

    private fun make(): SecretKey =
        try {
            generate(strongBox = true)
        } catch (e: StrongBoxUnavailableException) {
            generate(strongBox = false)
        }

    private fun generate(strongBox: Boolean): SecretKey {
        val spec = KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(KEY_BITS)
            .setIsStrongBoxBacked(strongBox)
            .build()

        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, AndroidKeystore.PROVIDER)
            .apply { init(spec) }
            .generateKey()
    }

    private companion object {
        const val ALIAS = "optigate-safety-queue"
        const val KEY_BITS = 256
    }
}
