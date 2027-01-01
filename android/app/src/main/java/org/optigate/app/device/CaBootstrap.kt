package org.optigate.app.device

import android.annotation.SuppressLint
import java.security.GeneralSecurityException
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLContext
import javax.net.ssl.X509TrustManager
import okhttp3.OkHttpClient
import okhttp3.Request
import org.optigate.app.core.CaCertificate
import org.optigate.app.core.EnrolmentCode

/**
 * Fetches the box's CA certificate at enrolment, before the app trusts
 * anything. kids-tls sends only its own certificate, so the CA comes from
 * the public /ca-cert over a connection not yet checked. Nothing from it
 * is used until the certificate matches the enrolment code's fingerprint
 * and the server's own certificate is signed by it.
 */
class CaBootstrap(private val code: EnrolmentCode) {

    private val seen = SeenChain()

    @SuppressLint("BadHostnameVerifier")
    fun fetch(): CaCertificate {
        val context = SSLContext.getInstance(PROTOCOL)
        context.init(null, arrayOf(seen), null)

        val client = OkHttpClient.Builder()
            .sslSocketFactory(context.socketFactory, seen)
            .hostnameVerifier { _, _ -> true }
            .dns(BoxAddress(code.host, code.address))
            .followRedirects(false)
            .followSslRedirects(false)
            .callTimeout(CALL_TIMEOUT_SECONDS, TimeUnit.SECONDS)
            .build()

        val request = Request.Builder()
            .url(SCHEME + code.host + PATH)
            .build()

        val pem = client.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw CaCertificate.Untrusted("The box didn't send its certificate.")
            }

            val source = response.body?.source() ?: throw CaCertificate.Untrusted("The box sent nothing.")
            source.request(MAX_BYTES + 1)

            if (source.buffer.size > MAX_BYTES) {
                throw CaCertificate.Untrusted("The box's certificate is too large.")
            }

            source.readByteArray()
        }

        val ca = CaCertificate(pem).pinnedTo(code.caSha256)
        seen.checkSignedBy(ca)

        return ca
    }

    /** Accepts any chain, keeping the server's certificate to check once the CA is known. */
    @SuppressLint("CustomX509TrustManager", "TrustAllX509TrustManager")
    private class SeenChain : X509TrustManager {

        @Volatile
        private var server: X509Certificate? = null

        override fun checkServerTrusted(chain: Array<out X509Certificate>, authType: String) {
            server = chain.firstOrNull()
        }

        override fun checkClientTrusted(chain: Array<out X509Certificate>, authType: String) {
            throw CertificateException("not a server")
        }

        override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()

        fun checkSignedBy(ca: CaCertificate) {
            val certificate = server ?: throw CaCertificate.Untrusted("The box sent no certificate.")

            try {
                certificate.verify(ca.certificate.publicKey)
            } catch (e: GeneralSecurityException) {
                throw CaCertificate.Untrusted("The box's certificate isn't signed by its CA.")
            }
        }
    }

    private companion object {
        const val PROTOCOL = "TLS"
        const val SCHEME = "https://"
        const val PATH = "/ca-cert"
        const val CALL_TIMEOUT_SECONDS = 30L
        const val MAX_BYTES = 16L * 1024L
    }
}
