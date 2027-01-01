package org.optigate.app.core

import java.io.ByteArrayInputStream
import java.security.cert.CertificateException
import java.security.cert.CertificateFactory
import java.security.cert.X509Certificate

/** The box's CA certificate, read from PEM and checked against a fingerprint. */
class CaCertificate(pemBytes: ByteArray) {

    val certificate: X509Certificate = try {
        CertificateFactory.getInstance(TYPE)
            .generateCertificate(ByteArrayInputStream(pemBytes)) as X509Certificate
    } catch (e: CertificateException) {
        throw Untrusted("The box sent something that isn't a certificate.")
    }

    val pem: String = String(pemBytes, Charsets.US_ASCII)

    init {
        if (certificate.basicConstraints < 0) {
            throw Untrusted("The box's certificate isn't a CA.")
        }
    }

    fun der(): ByteArray = certificate.encoded

    fun sha256(): String = Sha256(der()).toString()

    /** Refuses a certificate whose SHA-256 isn't `expected`. */
    fun pinnedTo(expected: String): CaCertificate {
        if (sha256() != expected) {
            throw Untrusted("The box's certificate doesn't match the enrolment code.")
        }

        return this
    }

    class Untrusted(message: String) : Exception(message)

    private companion object {
        const val TYPE = "X.509"
    }
}
