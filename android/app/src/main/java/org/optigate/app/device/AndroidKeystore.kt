package org.optigate.app.device

import android.security.keystore.KeyProperties
import android.security.keystore.KeyProtection
import java.security.KeyStore
import java.security.PrivateKey
import java.security.PublicKey
import javax.crypto.SecretKey
import javax.crypto.spec.SecretKeySpec

/** The phone's Keystore: keys made here never leave its secure hardware. */
class AndroidKeystore {

    private val keyStore: KeyStore = KeyStore.getInstance(PROVIDER).apply { load(null) }

    fun has(alias: String): Boolean = keyStore.containsAlias(alias)

    fun delete(alias: String) {
        if (keyStore.containsAlias(alias)) {
            keyStore.deleteEntry(alias)
        }
    }

    fun privateKey(alias: String): PrivateKey = keyStore.getKey(alias, null) as PrivateKey

    fun publicKey(alias: String): PublicKey = keyStore.getCertificate(alias).publicKey

    fun secretKey(alias: String): SecretKey = keyStore.getKey(alias, null) as SecretKey

    /** Moves a secret the box sent into the Keystore as an HMAC key; it can't be read back out. */
    fun importHmacKey(alias: String, secret: ByteArray, algorithm: String) {
        val protection = KeyProtection.Builder(KeyProperties.PURPOSE_SIGN).build()
        keyStore.setEntry(alias, KeyStore.SecretKeyEntry(SecretKeySpec(secret, algorithm)), protection)
    }

    companion object {
        const val PROVIDER = "AndroidKeyStore"
    }
}
