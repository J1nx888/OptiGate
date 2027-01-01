package org.optigate.app.device

import android.content.Context
import android.content.SharedPreferences
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.MessageDigest
import javax.crypto.KeyGenerator
import javax.crypto.Mac
import org.optigate.app.core.CodeTries
import org.optigate.app.core.ParentCode
import org.optigate.app.core.RecoveryCode
import org.optigate.app.core.RecoveryTries

/**
 * Checks what a parent types to open Parent options: the parent code
 * (ParentCodeKey, internal #484) or the long recovery code, the last resort
 * when the box is gone. Only an HMAC of the recovery code is kept, under
 * a key that stays in the Keystore, so the stored value can't be guessed
 * off the phone. CodeTries limits guessing on both, together.
 */
class RecoveryVault(
    context: Context,
    private val keystore: AndroidKeystore,
    clock: BootClock,
    private val parentCodes: ParentCodeKey,
) {

    sealed class Outcome {
        object Accepted : Outcome()
        object Refused : Outcome()

        /** Nothing was decided: the parent left first, or the phone couldn't check it. */
        object Unchecked : Outcome()
    }

    private val preferences: SharedPreferences =
        context.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    private val tries = CodeTries(::triesKept, ::keepTries, clock::sinceBootMs, clock::boot)

    fun remember(code: RecoveryCode) {
        keystore.delete(ALIAS)

        val spec = KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_SIGN).build()
        KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_HMAC_SHA256, AndroidKeystore.PROVIDER).run {
            init(spec)
            generateKey()
        }

        val written = preferences.edit()
            .clear()
            .putString(DIGEST, Base64.encodeToString(digest(code), Base64.NO_WRAP))
            .commit()
        check(written) { "the recovery code wasn't saved" }
    }

    fun isSet(): Boolean = preferences.contains(DIGEST) && keystore.has(ALIAS)

    fun lockedForMs(): Long = tries.lockedForMs()

    fun check(code: RecoveryCode): Outcome = check { matches(code) }

    /** `typedAtMs`: the phone's time when the parent tapped, however long the check waited. */
    fun check(code: ParentCode, typedAtMs: Long): Outcome = check { parentCodes.matches(code, typedAtMs) }

    private fun check(matches: () -> Boolean): Outcome {
        if (!tries.begin() || !matches()) {
            return Outcome.Refused
        }

        tries.right()
        return Outcome.Accepted
    }

    fun delete() {
        preferences.edit().clear().commit()
        keystore.delete(ALIAS)
        parentCodes.delete()
    }

    private fun matches(code: RecoveryCode): Boolean {
        val stored = preferences.getString(DIGEST, null) ?: return false
        return MessageDigest.isEqual(Base64.decode(stored, Base64.NO_WRAP), digest(code))
    }

    private fun digest(code: RecoveryCode): ByteArray {
        val mac = Mac.getInstance(MAC)
        mac.init(keystore.secretKey(ALIAS))

        return mac.doFinal(code.normalized().toByteArray(Charsets.US_ASCII))
    }

    private fun triesKept(): RecoveryTries.State =
        RecoveryTries.State(
            failures = preferences.getInt(FAILURES, 0),
            lockouts = preferences.getInt(LOCKOUTS, 0),
            lockedAtMs = preferences.getLong(LOCKED_AT, 0),
            lockedBoot = preferences.getInt(LOCKED_BOOT, RecoveryTries.NO_BOOT),
        )

    /** Written before this returns: ending the app doesn't lose it. */
    private fun keepTries(state: RecoveryTries.State) {
        preferences.edit()
            .putInt(FAILURES, state.failures)
            .putInt(LOCKOUTS, state.lockouts)
            .putLong(LOCKED_AT, state.lockedAtMs)
            .putInt(LOCKED_BOOT, state.lockedBoot)
            .commit()
    }

    private companion object {
        const val FILE = "recovery"
        const val DIGEST = "digest"
        const val FAILURES = "failures"
        const val LOCKOUTS = "lockouts"
        const val LOCKED_AT = "locked_at_ms"
        const val LOCKED_BOOT = "locked_boot"
        const val ALIAS = "optigate-recovery"
        const val MAC = "HmacSHA256"
    }
}
