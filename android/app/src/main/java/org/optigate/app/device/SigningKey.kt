package org.optigate.app.device

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.security.keystore.StrongBoxUnavailableException
import android.util.Base64
import java.security.KeyPairGenerator
import java.security.Signature
import java.security.spec.ECGenParameterSpec

/**
 * The P-256 key every request to the box is signed with. Made in the
 * Keystore (StrongBox when the phone has one); only its public half is
 * ever sent.
 */
class SigningKey(private val keystore: AndroidKeystore) {

    fun createNew() {
        keystore.delete(ALIAS)

        try {
            generate(strongBox = true)
        } catch (e: StrongBoxUnavailableException) {
            generate(strongBox = false)
        }
    }

    /** SubjectPublicKeyInfo DER in base64, as the box reads it. */
    fun publicKey(): String = Base64.encodeToString(keystore.publicKey(ALIAS).encoded, Base64.NO_WRAP)

    /** DER ECDSA signature in base64. */
    fun sign(message: ByteArray): String {
        val signature = Signature.getInstance(ALGORITHM)
        signature.initSign(keystore.privateKey(ALIAS))
        signature.update(message)

        return Base64.encodeToString(signature.sign(), Base64.NO_WRAP)
    }

    fun delete() {
        keystore.delete(ALIAS)
    }

    private fun generate(strongBox: Boolean) {
        val spec = KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_SIGN)
            .setAlgorithmParameterSpec(ECGenParameterSpec(CURVE))
            .setDigests(KeyProperties.DIGEST_SHA256)
            .setIsStrongBoxBacked(strongBox)
            .build()

        KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, AndroidKeystore.PROVIDER).run {
            initialize(spec)
            generateKeyPair()
        }
    }

    private companion object {
        const val ALIAS = "optigate-signing"
        const val CURVE = "secp256r1"
        const val ALGORITHM = "SHA256withECDSA"
    }
}
