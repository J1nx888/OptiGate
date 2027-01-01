package org.optigate.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** The verdict, the floor and the caution levels (internal #534, design note 4.4 and 5). */
class VerdictTest {

    private val item = FoundItem("images:42", FoundItem.Source.INDEX, 1_000L, "IMG_1.jpg", 2_048L, "image/jpeg", "DCIM/Camera/", "com.camera")

    private val photo = ScannedPhoto(item, width = 4_000, height = 3_000, contentHash = "ab12")

    private val rule = VerdictRule(CautionLevel.DEFAULT, VerdictRule.SCENE_THRESHOLD)

    private val none = NudityScores(nsfw = 0f, explicit = 0f)

    private val marqoAlone = NudityScores(nsfw = 1f, explicit = 0f)

    private val nudenetAlone = NudityScores(nsfw = 0f, explicit = 1f)

    private val calm = mapOf("weapons" to 0.01f, "violence" to 0.02f, "drugs" to 0.01f, "neutral" to 0.96f)

    @Test
    fun theFloorIsWhatTheOwnerSet() {
        assertEquals(0.5f, SafetyFloor.MARQO)
        assertEquals(0.5f, SafetyFloor.NUDENET)
        assertEquals(CautionLevel.STANDARD, CautionLevel.DEFAULT)
    }

    @Test
    fun noLevelIsLooserThanTheFloor() {
        CautionLevel.entries.forEach { level ->
            assertTrue(level.name, level.marqo <= SafetyFloor.MARQO && level.nudenet <= SafetyFloor.NUDENET)
        }
    }

    @Test
    fun bothModelsAgreeOrOneDoubts() {
        assertEquals(Nudity.AGREED, CautionLevel.STANDARD.nudity(NudityScores(nsfw = 0.3f, explicit = 0.4f)))
        assertEquals(Nudity.DOUBTFUL, CautionLevel.STANDARD.nudity(NudityScores(nsfw = 1f, explicit = 0.39f)))
        assertEquals(Nudity.DOUBTFUL, CautionLevel.STANDARD.nudity(NudityScores(nsfw = 0.29f, explicit = 1f)))
        assertEquals(Nudity.NONE, CautionLevel.STANDARD.nudity(NudityScores(nsfw = 0.29f, explicit = 0.39f)))
    }

    @Test
    fun strictHoldsBackMoreThanStandard() {
        val scores = NudityScores(nsfw = 0.25f, explicit = 0.35f)

        assertEquals(Nudity.NONE, CautionLevel.STANDARD.nudity(scores))
        assertEquals(Nudity.AGREED, CautionLevel.STRICT.nudity(scores))
    }

    @Test
    fun aPhotoIsSexualOnlyWhenBothModelsAgreeOnOneView() {
        val agreed = NudityScores(nsfw = 0.3f, explicit = 0.4f)
        val judged = rule.of(photo, listOf(none, agreed), sequence { throw AssertionError("scenes looked at") })

        assertTrue(judged.verdict is Verdict.SexualPath)
        assertFalse(judged.sendable)
        assertEquals(Verdict.Clean, rule.of(photo, listOf(marqoAlone, nudenetAlone), sequenceOf(calm, calm)).verdict)
    }

    @Test
    fun aPhotoOneModelDoubtsIsToldOfForWhatElseItShowsButNeverSent() {
        val weapons = calm + ("weapons" to 0.97f)

        listOf(marqoAlone, nudenetAlone).forEach { doubted ->
            val judged = rule.of(photo, listOf(none, doubted), sequenceOf(calm, weapons))

            assertEquals("weapons", (judged.verdict as Verdict.OtherFlag).record.category)
            assertFalse(judged.sendable)
        }

        assertTrue(rule.of(photo, listOf(none), sequenceOf(weapons)).sendable)
    }

    @Test
    fun aBlankPhotoIsClean() {
        assertEquals(Verdict.Clean, rule.of(photo, emptyList(), emptySequence()).verdict)
    }

    @Test
    fun theSexualPathIsNeverSendable() {
        assertThrows(IllegalArgumentException::class.java) { PhotoVerdict(rule.sexualPath(photo), sendable = true) }
    }

    @Test
    fun aScoreOutsideZeroToOneIsRefused() {
        assertThrows(IllegalArgumentException::class.java) { NudityScores(nsfw = 1.5f, explicit = 0f) }
    }

    @Test
    fun theSexualPathHoldsTextAndNumbersOnly() {
        val verdict = rule.sexualPath(photo) as Verdict.SexualPath

        assertEquals("nudity", verdict.record.category)
        assertEquals("possible", verdict.record.confidence)

        val allowed = setOf(
            String::class.java, Long::class.javaPrimitiveType, Long::class.javaObjectType, Int::class.javaPrimitiveType, Boolean::class.javaPrimitiveType,
            TextRecord::class.java, PictureWords::class.java, FlaggedBy::class.java, VideoFacts::class.java,
        )
        val texts = setOf("java.util.List<java.lang.String>", "java.util.Set<java.lang.String>", "java.util.List<java.lang.Long>")

        listOf(Verdict.SexualPath::class.java, TextRecord::class.java, PictureWords::class.java, VideoFacts::class.java).forEach { type ->
            type.declaredFields.filterNot { java.lang.reflect.Modifier.isStatic(it.modifiers) }.forEach { field ->
                assertTrue("${type.simpleName}.${field.name} is ${field.type}", field.type in allowed || field.genericType.typeName in texts)
            }
        }
    }

    @Test
    fun aFlaggedSceneIsOtherPathWithItsPlace() {
        val verdict = rule.of(photo, calm + ("weapons" to 0.97f)) as Verdict.OtherFlag

        assertEquals("weapons", verdict.record.category)
        assertEquals(MediaRef("images:42"), verdict.media)
        assertEquals(4_000, verdict.record.width)
    }

    @Test
    fun onlyAPictureOfOneColourIsBlank() {
        listOf(0, 1, 127, 255).forEach { value ->
            assertTrue("$value", Detail(IntArray(9) { grey(value) }).none())
        }

        assertTrue(Detail(IntArray(9) { SKIN_TONE }).none())
        assertTrue(Detail(intArrayOf(SKIN_TONE)).none())
        assertThrows(IllegalArgumentException::class.java) { Detail(IntArray(0)) }
    }

    @Test
    fun onePixelFurtherThanNoiseInAnyColourIsDetail() {
        val channels = listOf(16, 8, 0)

        (0 until 9).forEach { at ->
            channels.forEach { channel ->
                listOf(1, -1).forEach { way ->
                    val step = way shl channel

                    assertTrue("$at $channel", Detail(IntArray(9) { SKIN_TONE }.also { it[at] += step * Detail.MOST_SPREAD }).none())
                    assertFalse("$at $channel", Detail(IntArray(9) { SKIN_TONE }.also { it[at] += step * (Detail.MOST_SPREAD + 1) }).none())
                }
            }
        }

        assertFalse(Detail(intArrayOf(grey(0), grey(255))).none())
        assertEquals(8, Detail.MOST_SPREAD)
    }

    @Test
    fun theHighestFlaggedSceneNamesIt() {
        val verdict = rule.of(photo, calm + ("weapons" to 0.95f) + ("drugs" to 0.99f)) as Verdict.OtherFlag

        assertEquals("drugs", verdict.record.category)
    }

    @Test
    fun aPictureNeverRaisesAViolenceAlert() {
        assertEquals(Verdict.Clean, rule.of(photo, calm + ("violence" to 1f)))

        val both = rule.of(photo, calm + ("violence" to 0.99f) + ("weapons" to 0.95f)) as Verdict.OtherFlag

        assertEquals("weapons", both.record.category)
        assertEquals(setOf("weapons", "drugs"), VerdictRule.FLAGGED)
    }

    @Test
    fun belowTheSceneThresholdOrNeutralIsClean() {
        assertEquals(Verdict.Clean, rule.of(photo, calm + ("drugs" to 0.94f)))
        assertEquals(Verdict.Clean, rule.of(photo, calm + ("neutral" to 1f)))
    }

    @Test
    fun aCategoryTurnedOffFlagsNothing() {
        val rule = VerdictRule(CautionLevel.DEFAULT, VerdictRule.SCENE_THRESHOLD) { setOf("weapons") }

        assertEquals(Verdict.Clean, rule.of(photo, calm + ("weapons" to 1f)))
        assertEquals("drugs", (rule.of(photo, calm + ("drugs" to 1f)) as Verdict.OtherFlag).record.category)
    }

    private fun words(vararg categories: String) =
        PictureWords("some words", if (categories.isEmpty()) emptyList() else listOf("some words"), categories.toSet())

    @Test
    fun wordsAloneFlagAPictureAndSaySo() {
        val verdict = rule.withWords(Verdict.Clean, photo, words("drugs", "self_harm")) as Verdict.OtherFlag

        assertEquals("self_harm", verdict.record.category)
        assertEquals(listOf("self_harm", "drugs"), verdict.record.categories)
        assertEquals(FlaggedBy.WORDS, verdict.record.flaggedBy)
        assertEquals("some words", verdict.record.words?.text)
        assertEquals(MediaRef("images:42"), verdict.media)
    }

    @Test
    fun wordsThatFlagNothingLeaveACleanPictureClean() {
        assertEquals(Verdict.Clean, rule.withWords(Verdict.Clean, photo, words()))
        assertEquals(Verdict.Clean, rule.withWords(Verdict.Clean, photo, null))
    }

    @Test
    fun wordsAddToWhatAPictureShows() {
        val shown = rule.of(photo, calm + ("weapons" to 1f))
        val verdict = rule.withWords(shown, photo, words("violence")) as Verdict.OtherFlag

        assertEquals(listOf("violence", "weapons"), verdict.record.categories)
        assertEquals(FlaggedBy.PICTURE, verdict.record.flaggedBy)
        assertEquals("some words", (rule.withWords(shown, photo, words()) as Verdict.OtherFlag).record.words?.text)
    }

    @Test
    fun noWordsTakeAPictureOffTheSexualPath() {
        listOf(words(), words("self_harm"), words("profanity"), null).forEach { read ->
            val verdict = rule.withWords(rule.sexualPath(photo), photo, read)

            assertTrue(verdict is Verdict.SexualPath)
            assertTrue("nudity" in (verdict as Verdict.SexualPath).record.categories)
        }
    }

    @Test
    fun aRecordsCategoryIsItsMostSerious() {
        val record = photo.record("weapons", CautionLevel.DEFAULT)

        assertThrows(IllegalArgumentException::class.java) { record.copy(categories = listOf("drugs", "weapons")) }
        assertThrows(IllegalArgumentException::class.java) { record.copy(flaggedBy = FlaggedBy.WORDS) }
    }

    private fun grey(value: Int): Int = (255 shl 24) or (value shl 16) or (value shl 8) or value

    private companion object {
        const val SKIN_TONE = (255 shl 24) or (200 shl 16) or (150 shl 8) or 120
    }
}
