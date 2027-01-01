package org.optigate.app.core

import java.util.concurrent.TimeUnit
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** The 60-day setup scan (internal #534 slice 3e, design note 13): its reach, its gate, its slices and its report. */
class SetupScanTest {

    private val nowMs = 1_796_000_000_000

    private val day = TimeUnit.DAYS.toMillis(1)

    private fun photo(key: String, sizeBytes: Long = 2_048, datedMs: Long = nowMs) =
        FoundItem(key, FoundItem.Source.INDEX, nowMs, "$key.jpg", sizeBytes, "image/jpeg", "DCIM/Camera/", "", datedMs = datedMs)

    @Test
    fun itReachesSixtyDaysBackByEitherDate() {
        val window = SetupWindow.endingAt(nowMs)

        assertEquals(nowMs - 60 * day, window.fromMs)
        assertEquals(nowMs - day, window.dated(nowMs - day, nowMs - 90 * day))
        assertEquals(nowMs - day, window.dated(nowMs - 90 * day, nowMs - day))
        assertEquals(nowMs - 2 * day, window.dated(null, nowMs - 2 * day))
        assertEquals(window.fromMs, window.dated(null, window.fromMs))
        assertNull(window.dated(nowMs - 61 * day, nowMs - 61 * day))
        assertNull(window.dated(null, window.fromMs - 1))
    }

    @Test
    fun aWindowNeverStartsBeforeTheEpoch() {
        assertEquals(0L, SetupWindow.endingAt(day).fromMs)
        assertThrows(IllegalArgumentException::class.java) { SetupWindow(-1) }
    }

    @Test
    fun itWaitsToBePluggedInThenForRoom() {
        var plugged = false
        var room = false
        val gate = SetupGate({ plugged }, { room })

        assertEquals(SetupProgress.Waiting.CHARGING, gate.waiting(photo("images:1")))
        plugged = true
        assertEquals(SetupProgress.Waiting.ROOM, gate.waiting(photo("images:1")))
        room = true
        assertNull(gate.waiting(photo("images:1")))
    }

    @Test
    fun aSliceChecksTheNextUntilNoneIsLeft() {
        val left = mutableListOf(photo("images:1"), photo("images:2"))
        val checked = mutableListOf<String>()
        val slice = SetupSlice(SetupGate({ true }, { true }), { nowMs }, sliceMs = 1)

        val more = slice.run({ passed -> left.firstOrNull { it.key !in passed } }, { true }) {
            checked.add(it.key)
            left.remove(it)
        }

        assertEquals(listOf("images:1", "images:2"), checked)
        assertFalse(more)
    }

    @Test
    fun aSliceEndsWhenItsTimeIsUpAndSaysItMayGoOn() {
        val left = mutableListOf(photo("images:1"), photo("images:2"), photo("images:3"))
        var clock = nowMs
        val slice = SetupSlice(SetupGate({ true }, { true }), { clock }, sliceMs = 10)

        val more = slice.run({ passed -> left.firstOrNull { it.key !in passed } }, { true }) {
            left.remove(it)
            clock += 6
        }

        assertEquals(listOf("images:3"), left.map { it.key })
        assertTrue(more)
    }

    @Test
    fun aPhotoItCantReadHoldsUpNoneOfTheOthers() {
        val left = mutableListOf(photo("images:1"), photo("images:2"))
        val checked = mutableListOf<String>()
        val slice = SetupSlice(SetupGate({ true }, { true }), { nowMs }, sliceMs = 1)

        val more = slice.run({ passed -> left.firstOrNull { it.key !in passed } }, { true }) { item ->
            checked.add(item.key)
            if (item.key == "images:2") left.remove(item)
        }

        assertEquals(listOf("images:1", "images:2"), checked)
        assertEquals(listOf("images:1"), left.map { it.key })
        assertFalse(more)
    }

    @Test
    fun aSliceStopsWhenTheGateClosesOrScanningIsTurnedOff() {
        val left = mutableListOf(photo("images:1"), photo("images:2"))
        var plugged = true
        val unplugging = SetupSlice(SetupGate({ plugged }, { true }), { nowMs }, sliceMs = 1)

        assertFalse(unplugging.run({ left.firstOrNull() }, { true }) { left.remove(it); plugged = false })
        assertEquals(listOf("images:2"), left.map { it.key })

        var wanted = true
        val off = SetupSlice(SetupGate({ true }, { true }), { nowMs }, sliceMs = 1)

        assertFalse(off.run({ left.firstOrNull() }, { wanted }) { left.remove(it); wanted = false })
        assertTrue(left.isEmpty())
    }

    @Test
    fun turnedOffWithPhotosLeftItDoesntGoOn() {
        val left = mutableListOf(photo("images:1"), photo("images:2"))
        var wanted = true
        val slice = SetupSlice(SetupGate({ true }, { true }), { nowMs }, sliceMs = 1)

        assertFalse(slice.run({ passed -> left.firstOrNull { it.key !in passed } }, { wanted }) { left.remove(it); wanted = false })
        assertEquals(listOf("images:2"), left.map { it.key })
    }

    @Test
    fun onlyAPhotoItCouldntReadLeftDoesntGoOnAtOnce() {
        val left = mutableListOf(photo("images:1"), photo("images:2"))
        var clock = nowMs
        val slice = SetupSlice(SetupGate({ true }, { true }), { clock }, sliceMs = 10)

        val more = slice.run({ passed -> left.firstOrNull { it.key !in passed } }, { true }) { item ->
            if (item.key == "images:2") left.remove(item)
            clock += 6
        }

        assertEquals(listOf("images:1"), left.map { it.key })
        assertFalse(more)
    }

    @Test
    fun aVideosTimeStartsWithItsCheckHoweverLongItsFileTookToRead() {
        val video = photo("video:1")
        var clock = nowMs
        val slice = SetupSlice(SetupGate({ true }, { true }), { clock }, sliceMs = 10)
        val answers = mutableListOf<Boolean>()

        slice.run({ passed -> video.takeIf { it.key !in passed } }, { true }) {
            clock += 60
            val going = slice.going(it) { true }

            answers.add(going())
            clock += 10
            answers.add(going())
        }

        assertEquals(listOf(true, false), answers)
    }

    @Test
    fun theLastVideoGoesOnAtOnceAfterItsTimeButNotAfterItCouldntBeRead() {
        val video = photo("video:1")
        var clock = nowMs
        var plugged = true
        val slice = SetupSlice(SetupGate({ plugged }, { true }), { clock }, sliceMs = 10)

        fun run(check: (FoundItem) -> Unit): Boolean =
            slice.run({ passed -> video.takeIf { it.key !in passed } }, { true }, check)

        fun pausedByTime(item: FoundItem) {
            val going = slice.going(item) { true }

            clock += 10
            going()
        }

        assertTrue(run(::pausedByTime))
        assertFalse(run { clock += 10 })
        assertFalse(run { pausedByTime(it); plugged = false })
    }

    @Test
    fun aFoundPhotosDateGoesIntoItsRecord() {
        val scanned = ScannedPhoto(photo("images:1", datedMs = nowMs - day), 4_000, 3_000, "a".repeat(64))

        assertEquals(nowMs - day, scanned.record("nudity", CautionLevel.DEFAULT).datedMs)
        val new = FoundItem("images:2", FoundItem.Source.INDEX, nowMs, "2.jpg", 2_048, "image/jpeg", "DCIM/Camera/", "")

        assertNull(ScannedPhoto(new, 4_000, 3_000, "a".repeat(64)).record("nudity", CautionLevel.DEFAULT).datedMs)
    }

    @Test
    fun aSliceIsOpenOnlyWithAPhotoItMayCheck() {
        val slice = SetupSlice(SetupGate({ true }, { it.sizeBytes < 1_000 }), { nowMs }, sliceMs = 1)

        assertFalse(slice.open(null))
        assertFalse(slice.open(photo("images:1", sizeBytes = 2_000)))
        assertTrue(slice.open(photo("images:1", sizeBytes = 500)))
        assertThrows(IllegalArgumentException::class.java) { SetupSlice(SetupGate({ true }, { true }), { nowMs }, sliceMs = 0) }
    }

    @Test
    fun theHeartbeatSaysHowFarItIs() {
        val json = JSONObject()

        SafetyBacklog(0, null, 0, setup = SetupProgress(done = 1_800, left = 1_200, waiting = SetupProgress.Waiting.CHARGING))
            .addTo(json)

        assertEquals(3_000, json.getInt("safety_setup_total"))
        assertEquals(1_200, json.getInt("safety_setup_left"))
        assertEquals("charging", json.getString("safety_setup_waiting"))
    }

    @Test
    fun aScanThatRunsOrIsDoneWaitsForNothing() {
        val json = JSONObject()

        SetupProgress(done = 3_000, left = 0, waiting = null).addTo(json)

        assertEquals(3_000, json.getInt("safety_setup_total"))
        assertTrue(json.isNull("safety_setup_waiting"))
        assertThrows(IllegalArgumentException::class.java) { SetupProgress(3_000, 0, SetupProgress.Waiting.ROOM) }
        assertThrows(IllegalArgumentException::class.java) { SetupProgress(-1, 0, null) }
    }

    @Test
    fun anAppBeforeItSaysNothingOfIt() {
        val json = JSONObject()

        SafetyBacklog(0, null, 0).addTo(json)

        assertFalse(json.has("safety_setup_total"))
    }

    @Test
    fun aDatedPhotoKeepsItsDateWhenItMovesToARecycleBin() {
        val found = photo("images:1", datedMs = nowMs - day)
        val copy = FoundItem("hidden:Android/.Trash/1.jpg", FoundItem.Source.HIDDEN, nowMs + 1, "1.jpg", 2_048, "image/jpeg", "Android/.Trash", "")

        assertEquals(nowMs - day, found.movedTo(copy).datedMs)
        assertNull(copy.movedTo(found).datedMs)
        assertThrows(IllegalArgumentException::class.java) { photo("images:1", datedMs = -1) }
    }

    @Test
    fun itsAlertsSaySoAndGiveTheFilesDate() {
        val record = TextRecord(
            category = "nudity", foundMs = nowMs, source = "index", name = "IMG_1.jpg", folder = "DCIM/Camera/",
            mimeType = "image/jpeg", sizeBytes = 2_048, width = 4_000, height = 3_000, contentHash = "a".repeat(64),
            level = "STANDARD", datedMs = nowMs - day,
        )

        val flagged = checkNotNull(PhoneAlert.of(Verdict.SexualPath(record), "a-1")).toJson().getJSONObject("record")
        val deleted = PhoneAlert.deleted("d-1", "index", "IMG_1.jpg", "DCIM/Camera/", 2_048, nowMs, nowMs + 1, nowMs - day)
            .toJson().getJSONObject("record")

        assertTrue(flagged.getBoolean("setup") && deleted.getBoolean("setup"))
        assertEquals(nowMs - day, flagged.getLong("dated_ms"))
        assertEquals(nowMs - day, deleted.getLong("dated_ms"))
    }

    @Test
    fun aNewPhotosAlertSaysNeither() {
        val deleted = PhoneAlert.deleted("d-1", "index", "IMG_1.jpg", "DCIM/Camera/", 2_048, nowMs, nowMs + 1).toJson()

        assertFalse(deleted.getJSONObject("record").has("setup"))
        assertFalse(deleted.getJSONObject("record").has("dated_ms"))
    }
}
