package org.optigate.app.core

import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import org.optigate.app.core.PhotoFiles.BODY
import org.optigate.app.core.PhotoFiles.END
import org.optigate.app.core.PhotoFiles.JPEG
import org.optigate.app.core.PhotoFiles.PNG
import org.optigate.app.core.PhotoFiles.START
import org.optigate.app.core.PhotoFiles.ascii
import org.optigate.app.core.PhotoFiles.exif
import org.optigate.app.core.PhotoFiles.segment

/** Which photos may be sent (internal #534, design note 4.7). */
class UploadCheckTest {

    private val item = FoundItem("images:42", FoundItem.Source.INDEX, 1_000L, "IMG_1.jpg", 2_048L, "image/jpeg", "DCIM/Camera/", "com.camera")

    private val scanned = ScannedPhoto(item, width = 40, height = 30, contentHash = "ab12")

    private val check = UploadCheck()

    private fun flag(category: String): Verdict.OtherFlag =
        Verdict.OtherFlag(scanned.record(category, CautionLevel.DEFAULT), MediaRef(item.key))

    private val sexual: Verdict = Verdict.SexualPath(scanned.record(VerdictRule.NUDITY, CautionLevel.DEFAULT))

    /** Scores the stripped photo of one flagged for what it shows; asked to look closer, it fails. */
    private fun shown(score: (PlainPhoto) -> Verdict?) = object : UploadCheck.Again {

        override fun shown(photo: PlainPhoto): PhotoVerdict? = score(photo)?.let(::undoubted)

        override fun closely(photo: PlainPhoto, first: Verdict.OtherFlag): Verdict? = throw AssertionError("looked closer")
    }

    /** Looks closer at one flagged only for its words; asked for less, it fails. */
    private fun closely(look: (PlainPhoto, Verdict.OtherFlag) -> Verdict?) = object : UploadCheck.Again {

        override fun shown(photo: PlainPhoto): PhotoVerdict? = throw AssertionError("not looked at closer")

        override fun closely(photo: PlainPhoto, first: Verdict.OtherFlag): Verdict? = look(photo, first)
    }

    private fun undoubted(verdict: Verdict) = PhotoVerdict(verdict, sendable = verdict !is Verdict.SexualPath)

    private fun UploadCheck.of(verdict: Verdict, bytes: ByteArray, again: UploadCheck.Again) = of(undoubted(verdict), bytes, again)

    private val neverAsked = shown { throw AssertionError("scored again") }

    private fun forWords(vararg categories: String): Verdict.OtherFlag =
        flag(categories.first()).let {
            val words = PictureWords("w", listOf("w"), categories.toSet())

            it.copy(record = it.record.copy(flaggedBy = FlaggedBy.WORDS, categories = categories.toList(), words = words))
        }

    @Test
    fun weaponsAndDrugsAreSentStripped() {
        listOf("weapons", "drugs").forEach { category ->
            val verdict = flag(category)
            val decision = check.of(verdict, START + exif(6) + BODY, shown { verdict })

            assertSame(verdict, decision.verdict)
            assertArrayEquals(JPEG, decision.photo?.photo?.bytes)
            assertEquals(PhotoOrientation.QUARTER, decision.photo?.photo?.orientation)
        }
    }

    @Test
    fun aPngIsSentToo() {
        assertArrayEquals(PNG, check.of(flag("drugs"), PNG, shown { flag("drugs") }).photo?.photo?.bytes)
    }

    @Test
    fun nothingElseIsEverSentOrEvenStripped() {
        listOf(sexual, Verdict.Clean, flag("violence")).forEach { verdict ->
            val decision = check.of(verdict, JPEG, neverAsked)

            assertSame(verdict, decision.verdict)
            assertNull(decision.photo)
        }
    }

    @Test
    fun oneANudityModelDoubtsStaysTextAndIsntEvenStripped() {
        listOf(flag("weapons"), forWords("bullying")).forEach { verdict ->
            val decision = check.of(PhotoVerdict(verdict, sendable = false), JPEG, neverAsked)

            assertSame(verdict, decision.verdict)
            assertNull(decision.photo)
        }
    }

    @Test
    fun oneANudityModelDoubtsOnceStrippedStaysText() {
        val verdict = flag("weapons")
        val doubted = object : UploadCheck.Again {

            override fun shown(photo: PlainPhoto): PhotoVerdict = PhotoVerdict(verdict, sendable = false)

            override fun closely(photo: PlainPhoto, first: Verdict.OtherFlag): Verdict? = throw AssertionError("looked closer")
        }

        val decision = check.of(verdict, JPEG, doubted)

        assertSame(verdict, decision.verdict)
        assertNull(decision.photo)
    }

    @Test
    fun everyFlaggedCategoryButWeaponsAndDrugsStaysText() {
        val sent = VerdictRule.FLAGGED.filter { check.of(flag(it), JPEG, shown { _ -> flag(it) }).photo != null }

        assertEquals(setOf("weapons", "drugs"), sent.toSet())
    }

    @Test
    fun wordsAddedToWhatAPictureShowsChangeNothing() {
        val both = flag("weapons").let { it.copy(record = it.record.copy(category = "self_harm", categories = listOf("self_harm", "weapons"))) }

        assertArrayEquals(JPEG, check.of(both, JPEG, shown { flag("weapons") }).photo?.photo?.bytes)
    }

    @Test
    fun oneFlaggedOnlyForItsWordsIsSentWhateverForOnceLookedAtCloser() {
        SafetyCategory.OF_WORDS.forEach { category ->
            val verdict = forWords(category)
            val seen = mutableListOf<PlainPhoto>()

            val decision = check.of(verdict, START + exif(6) + BODY, closely { photo, first ->
                assertSame(verdict, first)
                first.also { seen.add(photo) }
            })

            assertSame(category, verdict, decision.verdict)
            assertSame(seen.single(), decision.photo?.photo)
            assertArrayEquals(JPEG, seen.single().bytes)
        }
    }

    @Test
    fun wordsNeverFlagNudity() {
        assertEquals(SafetyCategory.ORDER.toSet() - "nudity", SafetyCategory.OF_WORDS)
        assertNull(check.of(forWords("bullying", "nudity"), JPEG, neverAsked).photo)
        assertNull(check.of(flag("weapons").let { it.copy(record = it.record.copy(categories = listOf("weapons", "nudity"))) }, JPEG, neverAsked).photo)
    }

    @Test
    fun withoutASureCloserLookOnlyTheWordsAreTold() {
        val verdict = forWords("bullying")

        listOf(null, Verdict.Clean, flag("weapons")).forEach { second ->
            val decision = check.of(verdict, JPEG, closely { _, _ -> second })

            assertSame(verdict, decision.verdict)
            assertNull(decision.photo)
        }
    }

    @Test
    fun sexualOnACloserLookTakesTheSexualPath() {
        val decision = check.of(forWords("bullying"), JPEG, closely { _, _ -> sexual })

        assertSame(sexual, decision.verdict)
        assertNull(decision.photo)
    }

    @Test
    fun oneFlaggedForWhatItShowsIsntSentForItsWordsInstead() {
        assertNull(check.of(flag("weapons"), JPEG, shown { forWords("weapons") }).photo)
    }

    @Test
    fun oneFlaggedOnlyForItsWordsThatIsntPlainIsntLookedAtCloser() {
        assertNull(check.of(forWords("bullying"), JPEG + ascii("a motion photo's video"), closely { _, _ -> throw AssertionError("looked closer") }).photo)
    }

    @Test
    fun oneTooLargeForACloserLooksMemoryStaysAnAlert() {
        val verdict = forWords("bullying")

        assertSame(verdict, check.of(verdict, JPEG, closely { _, _ -> throw OutOfMemoryError() }).verdict)
    }

    @Test
    fun theStrippedPhotoIsWhatIsScoredAgain() {
        val seen = mutableListOf<PlainPhoto>()

        val decision = check.of(flag("weapons"), START + exif(3) + BODY, shown { flag("weapons").also { _ -> seen.add(it) } })

        assertSame(seen.single(), decision.photo?.photo)
        assertArrayEquals(JPEG, seen.single().bytes)
    }

    @Test
    fun sexualOnceStrippedTakesTheSexualPath() {
        val decision = check.of(flag("weapons"), JPEG, shown { sexual })

        assertSame(sexual, decision.verdict)
        assertNull(decision.photo)
    }

    @Test
    fun noLongerFlaggedOnceStrippedIsNotSentButStaysAnAlert() {
        val verdict = flag("weapons")

        listOf(Verdict.Clean, flag("violence"), null).forEach { again ->
            val decision = check.of(verdict, JPEG, shown { again })

            assertSame(verdict, decision.verdict)
            assertNull(decision.photo)
        }
    }

    @Test
    fun flaggedForTheOtherOneOnceStrippedIsSentUnderItsAlert() {
        val decision = check.of(flag("weapons"), JPEG, shown { flag("drugs") })

        assertEquals("weapons", decision.photo?.flag?.record?.category)
        assertEquals(decision.verdict, decision.photo?.flag)
    }

    @Test
    fun whatIsntAPlainPhotoStaysText() {
        val files = listOf(
            JPEG + ascii("a motion photo's video"), ascii("....ftypheic"), ascii("RIFF....WEBP"), ascii("GIF89a"), ByteArray(0),
            START + segment(226, ascii("MPF") + ByteArray(4)) + BODY,
        )

        files.forEach { file ->
            assertNull(check.of(flag("weapons"), file, neverAsked).photo)
        }
    }

    /** A plain JPEG of exactly this many bytes, its compressed picture padded out. */
    private fun jpegOf(size: Int): ByteArray = JPEG.copyOf(JPEG.size - END.size) + ByteArray(size - JPEG.size) + END

    @Test
    fun oneTooLargeForTheBoxStaysText() {
        val largest = jpegOf(PlainPhoto.MAX_BYTES)

        assertArrayEquals(largest, check.of(flag("weapons"), largest, shown { flag("weapons") }).photo?.photo?.bytes)
        assertNull(check.of(flag("weapons"), jpegOf(PlainPhoto.MAX_BYTES + 1), neverAsked).photo)
    }

    @Test
    fun oneTooLargeForThePhonesMemoryStaysAnAlert() {
        val verdict = flag("weapons")
        val decision = check.of(verdict, JPEG, shown { throw OutOfMemoryError() })

        assertSame(verdict, decision.verdict)
        assertNull(decision.photo)
    }

    @Test
    fun aPictureWithAnySeeThroughPixelIsntOpaque() {
        val opaque = IntArray(9) { 255 shl 24 }

        assertTrue(Opacity(opaque).full())
        assertTrue(Opacity(IntArray(9) { -1 }).full())
        assertTrue(Opacity(IntArray(0)).full())

        opaque.indices.forEach { at ->
            listOf(0, 1, 127, 254).forEach { alpha ->
                assertEquals("$at $alpha", false, Opacity(opaque.copyOf().also { it[at] = (alpha shl 24) or 1 }).full())
            }
        }
    }

    @Test
    fun anUploadIsMadeOnlyFromAnOtherPathVerdict() {
        val made = OutgoingPhoto::class.java.declaredConstructors.filterNot { it.isSynthetic }

        assertEquals(listOf(listOf(Verdict.OtherFlag::class.java, PlainPhoto::class.java)), made.map { it.parameterTypes.toList() })
        assertThrows(IllegalArgumentException::class.java) { OutgoingPhoto(flag("violence"), PlainPhoto(JPEG, PhotoOrientation.UPRIGHT)) }
    }

    @Test
    fun itIsCutIntoPartsAndAnnounced() {
        val bytes = ByteArray(2 * QueuedPhoto.PART_BYTES + 1)
        val photo = QueuedPhoto.of("a-1", PlainPhoto(bytes, PhotoOrientation.QUARTER), nowMs = 5)

        assertEquals(3, photo.parts)
        assertEquals(listOf(QueuedPhoto.PART_BYTES, QueuedPhoto.PART_BYTES, 1), (0 until 3).map { photo.part(it).count() })
        assertEquals(1, QueuedPhoto.of("a-1", PlainPhoto(ByteArray(QueuedPhoto.PART_BYTES), PhotoOrientation.UPRIGHT), 5).parts)
        assertThrows(IllegalArgumentException::class.java) { photo.part(3) }

        val told = JSONObject(String(photo.announcement()))

        assertEquals(setOf("size_bytes", "sha256", "rotation"), told.keys().asSequence().toSet())
        assertEquals(bytes.size, told.getInt("size_bytes"))
        assertEquals(6, told.getInt("rotation"))
        assertEquals(Sha256(bytes).toString(), told.getString("sha256"))
    }

    @Test
    fun theBoxsLimitsAreTheSame() {
        // dashboard/services/safety_media.py: MAX_PHOTO_BYTES and PART_BYTES.
        assertEquals(32 * 1024 * 1024, PlainPhoto.MAX_BYTES)
        assertEquals(256 * 1024, QueuedPhoto.PART_BYTES)
        assertEquals(72L, QueuedPhoto.KEPT_MS / 3_600_000L)
    }

    @Test
    fun anExpiredPhotosAlertSaysNothingAboutIt() {
        val alert = PhoneAlert.expired("e-1", expiredMs = 7).toJson()

        assertEquals("queue_expired", alert.getString("kind"))
        assertTrue(alert.isNull("category"))
        assertEquals(0, alert.getJSONObject("record").length())
        assertEquals(alert.toString(), PhoneAlert.fromJson(alert).toJson().toString())
    }
}
