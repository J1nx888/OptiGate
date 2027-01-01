package org.optigate.app.device

import android.content.Context
import android.content.SharedPreferences
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import com.wireguard.crypto.KeyPair
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.spec.GCMParameterSpec

/**
 * The phone's tunnel key. The Keystore has no Curve25519 the tunnel
 * library can use, so the key is made in the app and kept encrypted with
 * an AES key that stays in the Keystore. Only the public half leaves the
 * phone.
 */
class TunnelKeyVault(context: Context, private val keystore: AndroidKeystore) {

    private val preferences: SharedPreferences =
        context.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    /** Makes and keeps a new key pair; returns its public key in base64. */
    fun createNew(): String {
        keystore.delete(ALIAS)
        generateWrappingKey()

        val keys = KeyPair()
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.ENCRYPT_MODE, keystore.secretKey(ALIAS))
        val sealed = cipher.doFinal(keys.privateKey.toBase64().toByteArray(Charsets.US_ASCII))

        val written = preferences.edit()
            .putString(IV, encode(cipher.iv))
            .putString(SEALED, encode(sealed))
            .commit()
        check(written) { "the tunnel key wasn't saved" }

        return keys.publicKey.toBase64()
    }

    /** The private key in base64, for the tunnel's configuration only. */
    fun privateKey(): String {
        val iv = decode(preferences.getString(IV, null) ?: throw IllegalStateException("no tunnel key"))
        val sealed = decode(preferences.getString(SEALED, null) ?: throw IllegalStateException("no tunnel key"))

        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.DECRYPT_MODE, keystore.secretKey(ALIAS), GCMParameterSpec(TAG_BITS, iv))

        return String(cipher.doFinal(sealed), Charsets.US_ASCII)
    }

    fun delete() {
        preferences.edit().clear().commit()
        keystore.delete(ALIAS)
    }

    private fun generateWrappingKey() {
        val spec = KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(KEY_BITS)
            .build()

        KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, AndroidKeystore.PROVIDER).run {
            init(spec)
            generateKey()
        }
    }

    private fun encode(bytes: ByteArray): String = Base64.encodeToString(bytes, Base64.NO_WRAP)

    private fun decode(text: String): ByteArray = Base64.decode(text, Base64.NO_WRAP)

    private companion object {
        const val FILE = "tunnel_key"
        const val IV = "iv"
        const val SEALED = "sealed"
        const val ALIAS = "optigate-tunnel-wrap"
        const val TRANSFORMATION = "AES/GCM/NoPadding"
        const val KEY_BITS = 256
        const val TAG_BITS = 128
    }
}
