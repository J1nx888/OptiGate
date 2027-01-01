package org.optigate.app.core

import java.security.GeneralSecurityException
import javax.crypto.Cipher
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** AES-GCM under one key, a fresh nonce each time, each piece bound to its name: it opens nowhere else. */
class Sealer(private val key: SecretKey) {

    fun seal(bytes: ByteArray, name: String): ByteArray {
        val cipher = Cipher.getInstance(TRANSFORMATION)

        cipher.init(Cipher.ENCRYPT_MODE, key)
        cipher.updateAAD(name.toByteArray())

        return cipher.iv + cipher.doFinal(bytes)
    }

    fun open(sealed: ByteArray, name: String): ByteArray {
        if (sealed.size < NONCE_BYTES) {
            throw GeneralSecurityException("too short to be sealed")
        }

        val cipher = Cipher.getInstance(TRANSFORMATION)

        cipher.init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(TAG_BITS, sealed, 0, NONCE_BYTES))
        cipher.updateAAD(name.toByteArray())

        return cipher.doFinal(sealed, NONCE_BYTES, sealed.size - NONCE_BYTES)
    }

    private companion object {
        const val TRANSFORMATION = "AES/GCM/NoPadding"
        const val NONCE_BYTES = 12
        const val TAG_BITS = 128
    }
}
