package org.optigate.app.core

import java.io.File
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class AppReleaseTest {

    @get:Rule
    val folder = TemporaryFolder()

    private val apk = "a tiny stand-in for an APK".toByteArray()

    private fun downloaded(bytes: ByteArray): File = folder.newFile().apply { writeBytes(bytes) }

    private fun offer(
        versionCode: Long = 7,
        sha256: String = Sha256(apk).toString(),
        size: Long = apk.size.toLong(),
    ): JSONObject =
        JSONObject()
            .put("version_code", versionCode)
            .put("version_name", "0.1.$versionCode")
            .put("sha256", sha256)
            .put("size", size)

    private fun release(offer: JSONObject): AppRelease =
        checkNotNull(AppRelease.from(JSONObject().put("release", offer)))

    @Test
    fun nothingOnOfferIsNull() {
        assertNull(AppRelease.from(JSONObject().put("release", JSONObject.NULL)))
    }

    @Test
    fun readsTheOffer() {
        val release = release(offer())

        assertEquals(7L, release.versionCode)
        assertEquals("0.1.7", release.versionName)
    }

    @Test
    fun onlyAHigherVersionIsNewer() {
        val release = release(offer(versionCode = 7))

        assertTrue(release.isNewerThan(6))
        assertFalse(release.isNewerThan(7))
        assertFalse(release.isNewerThan(8))
    }

    @Test
    fun matchesTheOfferedBytes() {
        assertTrue(release(offer()).matches(downloaded(apk)))
    }

    @Test
    fun refusesOtherBytes() {
        assertFalse(release(offer()).matches(downloaded("something else".toByteArray())))
        assertFalse(release(offer()).matches(downloaded(apk + apk)))
    }

    @Test
    fun readsAnOfferOfAnySize() {
        assertEquals(Long.MAX_VALUE, release(offer(size = Long.MAX_VALUE)).size)
        assertEquals(1L, release(offer(size = 1L)).size)
    }

    @Test
    fun refusesAnOfferThatIsntOne() {
        assertThrows(IllegalArgumentException::class.java) { release(offer(sha256 = "not a hash")) }
        assertThrows(IllegalArgumentException::class.java) { release(offer(size = 0)) }
        assertThrows(IllegalArgumentException::class.java) { release(offer(versionCode = 0)) }
    }
}
