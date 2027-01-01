package org.optigate.app.device

import java.security.KeyStore
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocketFactory
import javax.net.ssl.TrustManagerFactory
import javax.net.ssl.X509TrustManager
import org.optigate.app.core.CaCertificate

/** TLS that trusts the box's CA and nothing else, not even the phone's own CAs. */
class PinnedTrust(ca: CaCertificate) {

    val manager: X509TrustManager

    val socketFactory: SSLSocketFactory

    init {
        val anchors = KeyStore.getInstance(KeyStore.getDefaultType())
        anchors.load(null, null)
        anchors.setCertificateEntry(ALIAS, ca.certificate)

        val factory = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm())
        factory.init(anchors)
        manager = factory.trustManagers.filterIsInstance<X509TrustManager>().single()

        val context = SSLContext.getInstance(PROTOCOL)
        context.init(null, arrayOf(manager), null)
        socketFactory = context.socketFactory
    }

    private companion object {
        const val ALIAS = "optigate-ca"
        const val PROTOCOL = "TLS"
    }
}
