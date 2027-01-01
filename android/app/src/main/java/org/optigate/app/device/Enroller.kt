package org.optigate.app.device

import android.util.Base64
import org.json.JSONObject
import org.optigate.app.core.BoxError
import org.optigate.app.core.BoxPolicy
import org.optigate.app.core.EnrolmentCode
import org.optigate.app.core.RecoveryCode
import org.optigate.app.core.TunnelSettings

/**
 * Enrols the phone with the box named in the dashboard's QR code: makes
 * the phone's keys, sends their public halves with the token, keeps what
 * the box answers (with the parent code's secret) and turns protection on.
 */
class Enroller(
    private val store: EnrolmentStore,
    private val link: BoxLink,
    private val signingKey: SigningKey,
    private val tunnelKeys: TunnelKeyVault,
    private val recovery: RecoveryVault,
    private val parentCodes: ParentCodeKey,
    private val policy: PhonePolicy,
    private val protection: Protection,
    private val appVersion: String,
) {

    fun enrol(code: EnrolmentCode, recoveryCode: RecoveryCode): Enrolment {
        check(policy.isOwner()) { "OptiGate isn't this phone's device owner" }
        // A second enrolment would replace the keys the box knows (internal #463).
        check(store.load() == null) { "This phone is already enrolled." }

        val ca = CaBootstrap(code).fetch()

        signingKey.createNew()
        val tunnelPublicKey = tunnelKeys.createNew()
        recovery.remember(recoveryCode)

        val body = JSONObject()
            .put("token", code.token)
            .put("tunnel_public_key", tunnelPublicKey)
            .put("signing_public_key", signingKey.publicKey())
            .put("app_version", appVersion)
            .put("recovery_set", recovery.isSet())
            .toString()
            .toByteArray(Charsets.UTF_8)

        val answer = link.to(code.host, listOf(code.address), ca).post(BoxLink.ENROL, body)
            ?: throw BoxError(NO_ANSWER_STATUS, NO_ANSWER, "The box didn't answer the enrolment.")

        val enrolment = Enrolment(
            host = code.host,
            address = code.address,
            ca = ca,
            tunnel = TunnelSettings.from(answer),
            policyVersion = BoxPolicy.from(answer.getJSONObject("policy")).version,
            setupFinished = false,
        )

        // A box from before parent codes sends none: the recovery code still works.
        answer.optString(PARENT_SECRET).takeIf { it.isNotEmpty() }?.let {
            parentCodes.remember(Base64.decode(it, Base64.NO_WRAP))
        }

        store.save(enrolment)
        protection.apply(enrolment)

        return enrolment
    }

    private companion object {
        const val NO_ANSWER_STATUS = 0
        const val NO_ANSWER = "managed.no_answer"
        const val PARENT_SECRET = "parent_secret"
    }
}
