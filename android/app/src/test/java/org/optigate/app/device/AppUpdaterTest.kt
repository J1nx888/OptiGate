package org.optigate.app.device

import java.io.File
import java.io.IOException
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import org.optigate.app.core.AppRelease
import org.optigate.app.core.CaCertificate
import org.optigate.app.core.Sha256
import org.optigate.app.core.TunnelSettings
import org.optigate.app.core.UpdateRefused
import org.optigate.app.core.UpdateRefused.Reason

/** The app's updates across the restarts Android makes, one of them during the install itself. */
class AppUpdaterTest {

    @get:Rule
    val storage = TemporaryFolder()

    private val enrolment = Enrolment(
        "box.test", "10.9.0.1", CaCertificate(checkNotNull(javaClass.getResource("/test-ca.pem")).readBytes()),
        TunnelSettings.from(
            JSONObject(
                """{"address": "10.9.0.2", "resolver": "10.9.0.1", "box_public_key": "key", "endpoint": "box.test:51999",
                    "mtu": 1280, "keepalive_seconds": 25}""",
            ),
        ),
        1, true,
    )

    private var preferences = KeptPreferences()

    private var log = ReportLog(preferences)

    private lateinit var updater: AppUpdater

    private var nowMs = 1_000L * DAY_MS

    private var file = "release 18".toByteArray()

    private var version = 18L

    private var online = true

    private var reaches = true

    private var downloads = 0

    private var installs = 0

    private var checks: () -> Unit = {}

    /** By default Android ends the app during the install, refuses the update and starts the app again to say so. */
    private var android: () -> Unit = ::killAndRefuse

    @Before
    fun start() {
        updater = started()
    }

    private fun started() = AppUpdater(
        log,
        { if (reaches) offer() else throw IOException("no route") },
        { _, range ->
            if (range.first == 0L) downloads += 1
            if (online) file.copyOfRange(range.first.toInt(), range.last.toInt() + 1) else throw IOException("cut off")
        },
        { _: File, _: AppRelease -> checks() },
        {
            installs += 1
            android()
        },
        File(storage.root, "update.apk"),
        INSTALLED,
        { it() },
    )

    private fun offer() = JSONObject().put(
        "release",
        JSONObject().put("version_code", version).put("version_name", "0.1.$version")
            .put("sha256", Sha256(file).toString()).put("size", file.size),
    )

    private fun restart() {
        log = ReportLog(preferences)
        start()
    }

    private fun killAndRefuse() {
        preferences = preferences.afterAKill()
        restart()
        log.updateRefused(Reason.NOT_INSTALLED, REFUSED)
    }

    private fun report(full: Boolean = false) = updater.updateIfDue(enrolment, nowMs, version, full)

    private fun refusedWord(): String? =
        JSONObject().also { updater.report().addTo(it) }.optString("update_refused_reason").ifEmpty { null }

    private fun offerNext(next: Long) {
        version = next
        file = "release $next".toByteArray()
    }

    @Test
    fun anInstallThatEndsTheAppIsTriedOnceADay() {
        val firstMs = nowMs

        repeat(20) {
            report()
            nowMs += HOUR_MS
        }

        assertEquals(1, installs)
        assertEquals(1, downloads)

        nowMs = firstMs + DAY_MS - 1L
        report()
        assertEquals(1, installs)

        nowMs = firstMs + DAY_MS
        repeat(3) { report() }
        assertEquals(2, installs)
    }

    @Test
    fun aRestartLateInTheDayDoesntPutTheNextTryOff() {
        report()
        nowMs += 23L * HOUR_MS
        restart()
        report()
        assertEquals(1, downloads)

        nowMs += HOUR_MS
        report()
        assertEquals(2, downloads)
    }

    @Test
    fun oneTheAppItselfRefusesIsntDownloadedAgainAfterARestart() {
        checks = { throw UpdateRefused(Reason.OTHER_KEY) }
        report()
        restart()
        report()

        assertEquals(1, downloads)
        assertEquals(0, installs)
        assertEquals("other_key", refusedWord())
    }

    @Test
    fun anotherReleaseIsTriedAtOnce() {
        report()
        offerNext(19L)
        report()
        assertEquals(2, installs)

        file = "release 19, signed again".toByteArray()
        restart()
        report()
        assertEquals(3, installs)
    }

    @Test
    fun checkInNowTriesAtOnce() {
        report()
        report(full = true)
        assertEquals(2, installs)

        report()
        assertEquals(2, installs)
    }

    @Test
    fun aClockSetBackDoesntBlockTheUpdate() {
        report()
        nowMs -= 400L * DAY_MS
        repeat(3) { report() }

        assertEquals(2, installs)
    }

    @Test
    fun aFailedDownloadIsTriedAgainAfterARestartAsBefore() {
        online = false
        report()
        report()
        assertEquals(1, downloads)
        assertEquals("not_downloaded", refusedWord())

        online = true
        restart()
        report()
        assertEquals(2, downloads)
        assertEquals(1, installs)
    }

    @Test
    fun theRefusalStaysUntilTheNextTryHasAnOutcome() {
        report()
        report()
        assertEquals("not_installed", refusedWord())
        assertEquals(REFUSED, log.updateError(INSTALLED))

        nowMs += DAY_MS
        checks = { assertEquals("not_installed", refusedWord()) }
        report()
        assertEquals(2, installs)

        checks = { assertNull(refusedWord()) }
        offerNext(19L)
        report()
        assertEquals(3, installs)
    }

    @Test
    fun anOfferThatCantBeReadDoesntHideTheRefusal() {
        report()
        nowMs += DAY_MS
        reaches = false
        report()

        assertEquals("not_installed", refusedWord())
        assertEquals(REFUSED, log.updateError(INSTALLED))
    }

    @Test
    fun withNothingRefusedAnOfferThatCantBeReadIsShown() {
        reaches = false
        report()

        assertEquals("no route", log.updateError(INSTALLED))
        assertNull(refusedWord())
    }

    @Test
    fun onceTheRefusedVersionRunsNothingIsSaidOfIt() {
        report()

        assertNull(log.updateError(18L))
        assertNull(log.refusedUpdate(18L))
    }

    /** The log of 0.1.251 has the refusal but not which file was tried, nor when. */
    @Test
    fun aLogFromAnOlderAppHoldsNothingBack() {
        preferences.edit().putLong("update_code", 18L).putString("update_name", "0.1.18")
            .putString("update_reason", "not_installed").putString("update_error", REFUSED).commit()
        assertNull(log.triedUpdate())

        repeat(3) { report() }
        assertEquals(1, installs)
    }

    private companion object {
        const val INSTALLED = 16L
        const val HOUR_MS = 60L * 60L * 1000L
        const val DAY_MS = 24L * HOUR_MS
        const val REFUSED = "INSTALL_FAILED_MISSING_SHARED_LIBRARY"
    }
}
