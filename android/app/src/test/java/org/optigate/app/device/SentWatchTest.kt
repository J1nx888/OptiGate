package org.optigate.app.device

import java.io.IOException
import java.net.InetAddress
import java.net.ServerSocket
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread
import okhttp3.OkHttpClient
import okhttp3.Request
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** Only a request that never left may go to the box's other address. */
class SentWatchTest {

    private val watch = SentWatch()

    private val client = OkHttpClient.Builder()
        .eventListener(watch)
        .callTimeout(5, TimeUnit.SECONDS)
        .build()

    private val loopback: InetAddress = InetAddress.getLoopbackAddress()

    private fun fail(scheme: String, port: Int) {
        val request = Request.Builder()
            .url("$scheme://127.0.0.1:$port/")
            .build()

        assertThrows(IOException::class.java) { client.newCall(request).execute() }
    }

    /** Takes connections and closes each once it said something. */
    private fun hangingUp(test: (Int) -> Unit) {
        ServerSocket(0, 0, loopback).use { server ->
            thread(isDaemon = true) {
                try {
                    while (true) {
                        server.accept().use { it.getInputStream().read() }
                    }
                } catch (e: IOException) {
                    // The test closed the server.
                }
            }

            test(server.localPort)
        }
    }

    @Test
    fun nobodyAtTheAddress() {
        val port = ServerSocket(0, 0, loopback).use { it.localPort }

        fail("http", port)

        assertFalse(watch.sent)
    }

    @Test
    fun somethingElseAtTheAddressThatIsntTheBox() {
        hangingUp { port -> fail("https", port) }

        assertFalse(watch.sent)
    }

    @Test
    fun aLostAnswer() {
        hangingUp { port -> fail("http", port) }

        assertTrue(watch.sent)
    }
}
