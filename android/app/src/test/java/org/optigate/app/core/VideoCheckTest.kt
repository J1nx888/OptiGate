package org.optigate.app.core

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** Checking a video's frames (internal #534 step 4b): which frames, turned and coloured how, and what they add up to. */
class VideoCheckTest {

    private val item = FoundItem("video:7", FoundItem.Source.INDEX, 1_000L, "VID_1.mp4", 50_000_000L, "video/mp4", "DCIM/Camera/", "com.camera")

    private val video = ScannedPhoto(item, width = 1_920, height = 1_080, contentHash = "c".repeat(64))

    private val rule = VerdictRule(CautionLevel.DEFAULT, VerdictRule.SCENE_THRESHOLD)

    private val second = FrameSampler.EVERY_US

    private val scene = -1L

    private fun weapons(): TextRecord = video.record("weapons", CautionLevel.DEFAULT)

    private fun wordsOnly(line: String): TextRecord =
        video.record("bullying", CautionLevel.DEFAULT).copy(
            categories = listOf("bullying"), flaggedBy = FlaggedBy.WORDS, words = PictureWords(line, listOf(line), setOf("bullying")),
        )

    @Test
    fun theFirstFrameIsSeenWholeAndTheSameSceneOnlyOnceASecond() {
        val sampler = FrameSampler()

        assertEquals(FrameSampler.Look.FULL, sampler.look(0, 0L, last = false))
        assertEquals(FrameSampler.Look.NONE, sampler.look(second / 2, 0L, last = false))
        assertEquals(FrameSampler.Look.NUDITY, sampler.look(second, 0L, last = false))
        assertEquals(FrameSampler.Look.NONE, sampler.look(second + 1, 0L, last = false))
    }

    @Test
    fun aSceneChangeIsCheckedAtOnceButAtMostFourASecond() {
        val sampler = FrameSampler()
        sampler.look(0, 0L, last = false)

        assertEquals(FrameSampler.Look.NONE, sampler.look(FrameSampler.LEAST_GAP_US - 1, scene, last = false))
        assertEquals(FrameSampler.Look.NUDITY, sampler.look(FrameSampler.LEAST_GAP_US, scene, last = false))
        assertEquals(FrameSampler.Look.NUDITY, sampler.look(2 * FrameSampler.LEAST_GAP_US, 0L, last = false))
    }

    @Test
    fun scenesAndWordsSeeANewPictureAtMostEveryFiveSeconds() {
        val sampler = FrameSampler()
        sampler.look(0, 0L, last = false)

        assertEquals(FrameSampler.Look.NUDITY, sampler.look(FrameSampler.FULL_EVERY_US - 1, scene, last = false))
        assertEquals(FrameSampler.Look.FULL, sampler.look(FrameSampler.FULL_EVERY_US + second, scene, last = false))
    }

    @Test
    fun aStillVideoIsNotSeenWholeAgain() {
        val sampler = FrameSampler()
        sampler.look(0, 0L, last = false)

        val looks = (1..30).map { sampler.look(it * second, 0L, last = false) }

        assertTrue(looks.all { it == FrameSampler.Look.NUDITY })
    }

    @Test
    fun theLastFrameIsAlwaysChecked() {
        val sampler = FrameSampler()
        sampler.look(0, 0L, last = false)

        assertEquals(FrameSampler.Look.NUDITY, sampler.look(1, 0L, last = true))
    }

    @Test
    fun aResumedSamplerPicksTheSameFrames() {
        val frames = (0L..40L).map { it * second / 4 to if (it % 9 == 0L) scene else 0L }
        val straight = FrameSampler()
        val expected = frames.map { (time, hash) -> straight.look(time, hash, last = false) }

        val first = FrameSampler()
        val before = frames.take(17).map { (time, hash) -> first.look(time, hash, last = false) }
        val resumed = FrameSampler(SamplerState.fromJson(JSONObject(first.state.toJson().toString())))
        val after = frames.drop(17).map { (time, hash) -> resumed.look(time, hash, last = false) }

        assertEquals(expected, before + after)
    }

    @Test
    fun aDifferenceHashComparesNeighboursAlongEachRow() {
        val rising = IntArray(DifferenceHash.GRID_WIDTH * DifferenceHash.GRID_HEIGHT) { it % DifferenceHash.GRID_WIDTH }
        val flat = IntArray(rising.size)

        assertEquals(-1L, DifferenceHash(rising).value())
        assertEquals(0L, DifferenceHash(flat).value())
        assertEquals(64, DifferenceHash.distance(DifferenceHash(rising).value(), DifferenceHash(flat).value()))
        assertThrows(IllegalArgumentException::class.java) { DifferenceHash(IntArray(3)) }
    }

    @Test
    fun aFrameIsTurnedUprightByQuarters() {
        fun topLeft(degrees: Int): Pair<Int, Int> = FrameTurn(degrees, 4, 2).let { it.sourceX(0, 0) to it.sourceY(0, 0) }

        assertEquals(0 to 0, topLeft(0))
        assertEquals(0 to 1, topLeft(90))
        assertEquals(3 to 1, topLeft(180))
        assertEquals(3 to 0, topLeft(270))
        assertEquals(2 to 4, FrameTurn(90, 4, 2).let { it.uprightWidth to it.uprightHeight })
        assertEquals(3 to 0, FrameTurn(90, 4, 2).let { it.sourceX(1, 3) to it.sourceY(1, 3) })
        assertThrows(IllegalArgumentException::class.java) { FrameTurn(45, 4, 2) }
    }

    @Test
    fun videoColourBecomesPixels() {
        YuvMatrix.entries.forEach { matrix ->
            assertEquals(argb(0, 0, 0), matrix.argb(16, 128, 128))
            assertEquals(argb(255, 255, 255), matrix.argb(235, 128, 128))
        }

        val red = YuvMatrix.BT709.argb(63, 102, 240)

        assertTrue(channel(red, 16) > 240 && channel(red, 8) < 20 && channel(red, 0) < 20)
    }

    @Test
    fun twoAgreedFramesTakeTheWholeVideoOnTheSexualPath() {
        val findings = VideoFindings()
        findings.checked(strict = false)
        findings.flagged(1_000, weapons())
        findings.checked(strict = true)
        findings.agreed(500)
        findings.agreed(2_500)

        val verdict = findings.verdict(video, 60_000, rule)
        val record = (verdict.verdict as Verdict.SexualPath).record

        assertFalse(verdict.sendable)
        assertEquals("nudity", record.category)
        assertEquals(VideoFacts(60_000, 2, listOf(500L, 1_000L, 2_500L)), record.video)
    }

    @Test
    fun oneAgreedFrameRaisesNothingButKeepsTheVideoFromBeingSent() {
        val quiet = VideoFindings()
        quiet.checked(strict = false)
        quiet.agreed(24_176)
        quiet.agreed(24_176)

        assertFalse(quiet.onSexualPath())
        assertEquals(Verdict.Clean, quiet.verdict(video, 111_000, rule).verdict)

        quiet.flagged(30_000, weapons())

        val verdict = quiet.verdict(video, 111_000, rule)

        assertFalse(verdict.sendable)
        assertEquals(listOf("weapons"), (verdict.verdict as Verdict.OtherFlag).record.categories)
        assertEquals(listOf(30_000L), verdict.verdict.record.video?.flaggedAtMs)
    }

    @Test
    fun agreedFramesAreCountedAcrossAPauseAndAnOlderPauseHasNone() {
        val findings = VideoFindings()
        findings.agreed(2_900)
        val older = findings.toJson().apply { remove("agreed_at_ms") }

        val resumed = VideoFindings.fromJson(JSONObject(findings.toJson().toString()))
        val updated = VideoFindings.fromJson(JSONObject(older.toString()))
        listOf(resumed, updated).forEach { it.agreed(40_000) }

        assertTrue(resumed.onSexualPath())
        assertFalse(updated.onSexualPath())
    }

    @Test
    fun aSexualVideosTimesAreTwentyAtMostAndItsAgreedFramesAmongThem() {
        val findings = VideoFindings()
        (0 until 30).forEach { findings.flagged(it * 1_000L, weapons()) }
        listOf(50_000L, 51_000L).forEach(findings::agreed)

        val times = checkNotNull((findings.verdict(video, 60_000, rule).verdict as Verdict.SexualPath).record.video).flaggedAtMs

        assertEquals(20, times.size)
        assertEquals(listOf(50_000L, 51_000L), times.takeLast(2))
    }

    @Test
    fun aPictureFlagIsSentWithEveryCategoryAndWhenEachWas() {
        val findings = VideoFindings()
        repeat(3) { findings.checked(strict = false) }
        findings.flagged(4_000, weapons())
        findings.flagged(9_000, wordsOnly("first line"))

        val verdict = findings.verdict(video, 12_000, rule)
        val record = (verdict.verdict as Verdict.OtherFlag).record

        assertTrue(verdict.sendable)
        assertEquals(listOf("bullying", "weapons"), record.categories)
        assertEquals(FlaggedBy.PICTURE, record.flaggedBy)
        assertEquals(listOf("first line"), record.words?.flagged)
        assertEquals(VideoFacts(12_000, 3, listOf(4_000L, 9_000L)), record.video)
        assertEquals(MediaRef("video:7"), (verdict.verdict as Verdict.OtherFlag).media)
    }

    @Test
    fun wordsAloneAreSentOnlyWhenNoFrameReachedStrictAndEachWasSure() {
        fun words(strict: Boolean, unsure: Boolean): VideoVerdict {
            val findings = VideoFindings()
            findings.checked(strict)
            findings.flagged(0, wordsOnly("a line"))
            if (unsure) findings.unsure()

            return findings.verdict(video, 1_000, rule)
        }

        assertTrue(words(strict = false, unsure = false).sendable)
        assertFalse(words(strict = true, unsure = false).sendable)
        assertFalse(words(strict = false, unsure = true).sendable)
        assertEquals(FlaggedBy.WORDS, (words(strict = false, unsure = false).verdict as Verdict.OtherFlag).record.flaggedBy)
    }

    @Test
    fun aVideoWithNothingFlaggedIsClean() {
        val findings = VideoFindings()
        repeat(5) { findings.checked(strict = true) }

        val verdict = findings.verdict(video, 5_000, rule)

        assertEquals(Verdict.Clean, verdict.verdict)
        assertFalse(verdict.sendable)
    }

    @Test
    fun aLineSeenInManyFramesIsToldOnceAndTwentyTimesAtMost() {
        val findings = VideoFindings()
        (0 until 30).forEach { findings.flagged(it * 1_000L, wordsOnly("the same line")) }
        findings.flagged(0, wordsOnly("the same line"))

        val record = (findings.verdict(video, 30_000, rule).verdict as Verdict.OtherFlag).record

        assertEquals("the same line", record.words?.text)
        assertEquals(listOf("the same line"), record.words?.flagged)
        assertEquals((0 until 20).map { it * 1_000L }, record.video?.flaggedAtMs)
    }

    @Test
    fun aPausedCheckGoesOnWithWhatItFound() {
        val findings = VideoFindings()
        findings.checked(strict = true)
        findings.flagged(3_000, weapons())
        val sampler = FrameSampler()
        sampler.look(0, 0L, last = false)

        val progress = VideoProgress.fromJson(JSONObject(VideoProgress.of("c".repeat(64), 3_000_000, sampler.state, findings).toJson().toString()))
        val resumed = progress.findings()
        resumed.checked(strict = false)

        val verdict = resumed.verdict(video, 6_000, rule)

        assertEquals(3_000_000, progress.doneUs)
        assertEquals(sampler.state, progress.sampler)
        assertFalse(verdict.sendable)
        assertEquals(VideoFacts(6_000, 2, listOf(3_000L)), (verdict.verdict as Verdict.OtherFlag).record.video)
    }

    @Test
    fun aVideoIsCheckedWhilePluggedInOrOnWifi() {
        assertTrue(VideoGate({ true }, { false }).open())
        assertTrue(VideoGate({ false }, { true }).open())
        assertFalse(VideoGate({ false }, { false }).open())
    }

    @Test
    fun aVideosAlertSaysSoAndAPhotosDoesnt() {
        val record = weapons().copy(video = VideoFacts(125_000, 140, listOf(12_400L, 65_000L)))
        val json = checkNotNull(PhoneAlert.of(Verdict.OtherFlag(record, MediaRef("video:7")), "v-1")).toJson().getJSONObject("record")
        val photo = checkNotNull(PhoneAlert.of(Verdict.OtherFlag(weapons().copy(video = null), MediaRef("video:7")), "p-1")).toJson().getJSONObject("record")

        assertTrue(json.getBoolean("video"))
        assertEquals(125_000, json.getLong("duration_ms"))
        assertEquals(140, json.getInt("frames_checked"))
        assertEquals("[12400,65000]", json.getJSONArray("flagged_at_ms").toString())
        assertFalse(photo.has("video") || photo.has("duration_ms") || photo.has("flagged_at_ms"))
    }

    @Test
    fun aVideosFactsAreCountsAndTwentyTimesAtMost() {
        assertThrows(IllegalArgumentException::class.java) { VideoFacts(1_000, 1, List(21) { it.toLong() }) }
        assertThrows(IllegalArgumentException::class.java) { VideoFacts(-1, 1, emptyList()) }
        assertNull(weapons().video)
    }

    @Test
    fun aWholeVideoIsQueuedOnlyFromASendableOtherPathVerdict() {
        val made = OutgoingVideo::class.java.declaredConstructors.filterNot { it.isSynthetic }
        val facts = VideoFacts(1_000, 1, listOf(0L))

        fun flag(record: TextRecord) = Verdict.OtherFlag(record, MediaRef(item.key))

        assertEquals(listOf(listOf(Verdict.OtherFlag::class.java)), made.map { it.parameterTypes.toList() })
        assertEquals("weapons", OutgoingVideo(flag(weapons().copy(video = facts))).flag.record.category)
        assertThrows(IllegalArgumentException::class.java) { OutgoingVideo(flag(video.record("violence", CautionLevel.DEFAULT).copy(video = facts))) }
        assertThrows(IllegalArgumentException::class.java) { OutgoingVideo(flag(weapons())) }
        assertThrows(IllegalArgumentException::class.java) { OutgoingVideo(flag(weapons().copy(video = facts.copy(frameOnly = true)))) }
        assertThrows(IllegalArgumentException::class.java) { OutgoingVideo(flag(weapons().copy(video = facts.copy(fileChanged = true)))) }
    }

    @Test
    fun onlyAnOtherPathVideoIsEverSent() {
        assertThrows(IllegalArgumentException::class.java) { VideoVerdict(Verdict.SexualPath(weapons()), sendable = true) }
        assertThrows(IllegalArgumentException::class.java) { VideoVerdict(Verdict.Clean, sendable = true) }
    }

    private fun argb(r: Int, g: Int, b: Int): Int = (255 shl 24) or (r shl 16) or (g shl 8) or b

    private fun channel(pixel: Int, shift: Int): Int = (pixel shr shift) and 255
}
