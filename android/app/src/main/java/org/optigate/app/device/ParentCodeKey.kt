package org.optigate.app.device

import android.content.Context
import android.content.SharedPreferences
import javax.crypto.Mac
import org.optigate.app.core.ParentCode
import org.optigate.app.core.Totp

/**
 * The secret behind the parent code (internal #484), which the box sends at
 * enrolment. It goes straight into the Keystore as an HMAC key, so it
 * can't be read off the phone; only the last step a code was accepted
 * for is kept beside it, so a used code doesn't work twice.
 *
 * The phone's clock is the device owner's automatic time, which the
 * child can't change (PhonePolicy.lockClock).
 */
class ParentCodeKey(
    context: Context,
    private val keystore: AndroidKeystore,
) {

    private val preferences: SharedPreferences =
        context.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    private val totp = Totp { message ->
        Mac.getInstance(MAC).run {
            init(keystore.secretKey(ALIAS))
            doFinal(message)
        }
    }

    fun remember(secret: ByteArray) {
        keystore.delete(ALIAS)
        keystore.importHmacKey(ALIAS, secret, MAC)
        secret.fill(0)

        check(preferences.edit().clear().commit()) { "the parent code wasn't saved" }
    }

    fun isSet(): Boolean = keystore.has(ALIAS)

    /** Whether `code` was the parent code at `typedAtMs`, and not one already used. */
    fun matches(code: ParentCode, typedAtMs: Long): Boolean {
        if (!isSet()) {
            return false
        }

        val used = preferences.getLong(USED_STEP, Totp.NO_STEP)
        val step = totp.matchingStep(code, Totp.step(typedAtMs), used) ?: return false

        check(preferences.edit().putLong(USED_STEP, step).commit()) { "the used parent code wasn't saved" }
        return true
    }

    fun delete() {
        preferences.edit().clear().commit()
        keystore.delete(ALIAS)
    }

    private companion object {
        const val FILE = "parent_code"
        const val USED_STEP = "used_step"
        const val ALIAS = "optigate-parent-code"
        const val MAC = "HmacSHA1"
    }
}
