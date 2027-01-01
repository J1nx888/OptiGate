package org.optigate.app.device

import java.io.IOException
import java.util.concurrent.TimeUnit
import okhttp3.HttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import org.json.JSONObject
import org.optigate.app.core.BoxError
import org.optigate.app.core.BoxReach
import org.optigate.app.core.CaCertificate
import org.optigate.app.core.RequestClock
import org.optigate.app.core.SignedRequest

/**
 * Signed requests to the box's app API over TLS pinned to its CA. One at
 * a time: the box takes a request only when its time is later than the
 * last one's, so they must arrive in order. One that can't connect at an
 * address goes to the next, under the same name and pinned certificate.
 */
class BoxConnection(
    private val host: String,
    private val addresses: List<String>,
    ca: CaCertificate,
    private val key: SigningKey,
    private val clock: RequestClock,
    private val saveTime: (Long) -> Unit,
    private val reach: BoxReach,
) {

    private val client: OkHttpClient

    init {
        val trust = PinnedTrust(ca)

        client = OkHttpClient.Builder()
            .sslSocketFactory(trust.socketFactory, trust.manager)
            .followRedirects(false)
            .followSslRedirects(false)
            .build()
    }

    @Synchronized
    fun get(path: String): JSONObject? = send(client, GET, path, EMPTY, CALL_TIMEOUT_SECONDS)

    @Synchronized
    fun post(path: String, body: ByteArray = EMPTY): JSONObject? = send(client, POST, path, body, CALL_TIMEOUT_SECONDS)

    /** One part of a photo (internal #534 slice 2f), given as long as a range to arrive. */
    @Synchronized
    fun put(path: String, body: ByteArray): JSONObject? = send(client, PUT, path, body, RANGE_TIMEOUT_SECONDS)

    /** A request the box may hold open for a while before it answers (internal #532). */
    @Synchronized
    fun postHeld(path: String, body: ByteArray): JSONObject? {
        val patient = client.newBuilder()
            .readTimeout(HELD_TIMEOUT_SECONDS, TimeUnit.SECONDS)
            .build()

        return send(patient, POST, path, body, HELD_TIMEOUT_SECONDS)
    }

    /** One range of a file, both ends included (internal #534): the box must answer with exactly that part. */
    @Synchronized
    fun downloadRange(path: String, range: LongRange): ByteArray =
        call(client, GET, path, EMPTY, RANGE_TIMEOUT_SECONDS, RANGE to "bytes=${range.first}-${range.last}").use { response ->
            if (response.code != PARTIAL_CONTENT) {
                throw IOException(NOT_A_RANGE)
            }

            val bytes = checkNotNull(response.body).bytes()

            if (bytes.size.toLong() != range.last - range.first + 1) {
                throw IOException(NOT_A_RANGE)
            }

            bytes
        }

    private fun send(
        sender: OkHttpClient,
        method: String,
        path: String,
        body: ByteArray,
        timeoutSeconds: Long,
    ): JSONObject? =
        call(sender, method, path, body, timeoutSeconds).use { response ->
            val text = response.body?.string().orEmpty()

            if (text.isEmpty()) null else JSONObject(text)
        }

    /** Sends a signed request; the caller closes the answer, which is a success. */
    private fun call(
        sender: OkHttpClient,
        method: String,
        path: String,
        body: ByteArray,
        timeoutSeconds: Long,
        vararg headers: Pair<String, String>,
    ): Response {
        val time = clock.next()
        saveTime(time)

        val signed = SignedRequest(method, path, time, body)
        val url = HttpUrl.Builder()
            .scheme(SCHEME)
            .host(host)
            .encodedPath(path)
            .build()

        val builder = Request.Builder()
            .url(url)
            .header(SignedRequest.TIME_HEADER, time.toString())
            .header(SignedRequest.SIGNATURE_HEADER, key.sign(signed.message()))

        headers.forEach { (name, value) -> builder.header(name, value) }

        when (method) {
            POST -> builder.post(body.toRequestBody(JSON))
            PUT -> builder.put(body.toRequestBody(BYTES))
        }

        val request = builder.build()
        val response = reach.first(addresses) { address -> execute(sender, address, request, timeoutSeconds) }

        if (!response.isSuccessful) {
            val text = response.use { it.body?.string().orEmpty() }
            throw BoxError.from(response.code, text)
        }

        return response
    }

    private fun execute(sender: OkHttpClient, address: String, request: Request, timeoutSeconds: Long): Response {
        val watch = SentWatch()
        val call = sender.newBuilder()
            .dns(BoxAddress(host, address))
            .eventListener(watch)
            .build()
            .newCall(request)

        call.timeout().timeout(timeoutSeconds, TimeUnit.SECONDS)

        try {
            return call.execute()
        } catch (e: IOException) {
            throw if (watch.sent) e else BoxReach.Unreached(e)
        }
    }

    private companion object {
        const val GET = "GET"
        const val POST = "POST"
        const val PUT = "PUT"
        const val SCHEME = "https"
        const val CALL_TIMEOUT_SECONDS = 30L

        /** A safety model's or the update's range (4 MB) over a slow mobile link, but not a check-in's whole wait. */
        const val RANGE_TIMEOUT_SECONDS = 2L * 60L

        /** Longer than the box holds a request (managed_api.HOLD_SECONDS). */
        const val HELD_TIMEOUT_SECONDS = 60L
        const val NOT_A_RANGE = "the box didn't send the part asked for"
        const val RANGE = "Range"
        const val PARTIAL_CONTENT = 206

        val EMPTY = ByteArray(0)
        val JSON = "application/json".toMediaType()
        val BYTES = "application/octet-stream".toMediaType()
    }
}
