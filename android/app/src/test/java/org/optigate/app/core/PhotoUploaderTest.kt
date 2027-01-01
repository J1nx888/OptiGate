package org.optigate.app.core

import java.io.IOException
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Sending the sealed photos (internal #534, design note 4.7), one request at a time. */
class PhotoUploaderTest {

    private val photos = Photos()

    private val box = Box()

    private val tasks = mutableListOf<Pair<Long, () -> Unit>>()

    private val uploader = PhotoUploader(photos, box, { delayMs, task -> tasks.add(delayMs to task) }, { _, _ -> })

    private fun photo(id: String, size: Int = 2 * QueuedPhoto.PART_BYTES + 1) =
        QueuedPhoto(id, size, "ab", PhotoOrientation.QUARTER, queuedMs = 1)

    private fun runOne(): Long {
        val (delayMs, task) = tasks.removeAt(0)

        task()

        return delayMs
    }

    /** Runs what is queued now, until something waits for a pause or nothing is left. */
    private fun run() {
        while (tasks.isNotEmpty() && tasks.first().first == 0L) {
            runOne()
        }
    }

    @Test
    fun aPhotoIsAnnouncedThenSentInOrderAndDestroyed() {
        photos.waiting.add(photo("a"))

        uploader.keep()
        run()

        assertEquals(listOf("announce a", "send a 0", "send a 1", "send a 2"), box.requests)
        assertEquals(listOf("a"), photos.done)
        assertTrue(tasks.isEmpty())
    }

    @Test
    fun eachRequestIsItsOwnTask() {
        photos.waiting.add(photo("a"))
        uploader.keep()

        runOne()
        assertEquals(1, box.requests.size)

        runOne()
        assertEquals(2, box.requests.size)
    }

    @Test
    fun theNextPhotoFollows() {
        photos.waiting.addAll(listOf(photo("a", 1), photo("b", 1)))

        uploader.keep()
        run()

        assertEquals(listOf("a", "b"), photos.done)
        assertEquals(listOf("announce a", "send a 0", "announce b", "send b 0"), box.requests)
    }

    @Test
    fun nothingWaitingAsksTheBoxNothing() {
        uploader.keep()
        run()

        assertTrue(box.requests.isEmpty() && tasks.isEmpty())
    }

    @Test
    fun oneCutOffGoesOnWhereTheBoxStands() {
        photos.waiting.add(photo("a"))
        box.failOnce["send a 1"] = IOException("no signal")

        uploader.keep()
        run()
        assertEquals(60_000L, runOne())
        run()

        assertEquals(listOf("announce a", "send a 0", "send a 1", "announce a", "send a 1", "send a 2"), box.requests)
        assertEquals(listOf("a"), photos.done)
    }

    @Test
    fun thePauseDoublesUpToAQuarterOfAnHourAndStartsOver() {
        photos.waiting.add(photo("a"))
        box.always = IOException("no signal")

        uploader.keep()
        runOne()

        assertEquals(listOf(1L, 2L, 4L, 8L, 15L, 15L), (1..6).map { runOne() / 60_000L })

        box.always = null
        runOne()
        assertEquals(0L, tasks.single().first)

        box.always = IOException("no signal")
        runOne()
        assertEquals(60_000L, tasks.single().first)
    }

    @Test
    fun aCheckInEndsThePause() {
        photos.waiting.add(photo("a"))
        box.always = IOException("no signal")
        uploader.keep()
        runOne()

        tasks.removeAt(0)

        box.always = null
        uploader.keep()
        run()

        assertEquals(listOf("a"), photos.done)
    }

    @Test
    fun checkInsNeverSendAnythingTwice() {
        photos.waiting.add(photo("a"))

        repeat(3) { uploader.keep() }
        run()

        assertEquals(listOf("announce a", "send a 0", "send a 1", "send a 2"), box.requests)
    }

    @Test
    fun aPauseACheckInEndedDoesNothingLater() {
        photos.waiting.add(photo("a", 1))
        box.always = IOException("no signal")
        uploader.keep()
        runOne()
        val (_, pause) = tasks.removeAt(0)

        box.always = null
        uploader.keep()
        photos.waiting.add(photo("b", 1))
        runOne()
        val requests = box.requests.size

        pause()

        assertEquals(requests, box.requests.size)
    }

    @Test
    fun aCheckInDoesntShortenTheNextPause() {
        photos.waiting.add(photo("a"))
        box.always = IOException("no signal")
        uploader.keep()
        runOne()
        tasks.clear()

        uploader.keep()
        runOne()

        assertEquals(120_000L, tasks.single().first)
    }

    @Test
    fun aRefusalForGoodDestroysThePhoto() {
        listOf("media_received" to 409, "no_media_wanted" to 403, "media_differs" to 409, "media_refused" to 400).forEach { (code, status) ->
            photos.waiting.add(photo("a", 1))
            box.failOnce["announce a"] = BoxError(status, "managed.safety.$code", "")

            uploader.keep()
            run()

            assertEquals(code, listOf("a"), photos.done)
            photos.done.clear()
        }
    }

    @Test
    fun theLastPartRefusedDestroysThePhoto() {
        photos.waiting.add(photo("a", 1))
        box.failOnce["send a 0"] = BoxError(400, "managed.safety.media_refused", "")

        uploader.keep()
        run()

        assertEquals(listOf("a"), photos.done)
    }

    @Test
    fun aRefusalForNowKeepsThePhoto() {
        listOf("managed.safety.media_full" to 507, "managed.safety.no_vault" to 503, "managed.safety.media_part" to 409,
            "managed.unknown_phone" to 403, "http.unexpected" to 502).forEach { (code, status) ->
            photos.waiting.clear()
            photos.waiting.add(photo("a", 1))
            box.failOnce["announce a"] = BoxError(status, code, "")

            uploader.keep()
            run()

            assertTrue(code, photos.done.isEmpty() && tasks.single().first > 0)
            uploader.stop()
            runOne()
        }
    }

    @Test
    fun scanningOffStopsItWhereItIs() {
        photos.waiting.add(photo("a"))
        uploader.keep()
        runOne()
        runOne()

        uploader.stop()
        run()

        assertEquals(listOf("announce a", "send a 0"), box.requests)
        assertTrue(photos.done.isEmpty() && tasks.isEmpty())
    }

    @Test
    fun theBoxSayingScanningIsOffStopsIt() {
        photos.waiting.add(photo("a"))
        box.failOnce["announce a"] = BoxError(403, "managed.safety.not_scanning", "")

        uploader.keep()
        run()

        assertTrue(photos.done.isEmpty() && tasks.isEmpty())
    }

    @Test
    fun aPhotoThatCantBeOpenedIsDropped() {
        photos.waiting.add(photo("a"))
        photos.readable = false

        uploader.keep()
        run()

        assertEquals(listOf("announce a"), box.requests)
        assertEquals(listOf("a"), photos.done)
    }

    @Test
    fun aKeystoreThatFailsForNowKeepsThePhoto() {
        photos.waiting.add(photo("a"))
        photos.failure = java.security.ProviderException("busy")

        uploader.keep()
        run()

        assertTrue(photos.done.isEmpty() && tasks.single().first > 0)
    }

    @Test
    fun anAnswerThatDoesntFitIsTriedAgain() {
        val photo = photo("a")
        val answers = listOf(
            JSONObject().put("part_bytes", 1).put("parts", 3).put("next", 0).put("stored", false),
            JSONObject().put("part_bytes", QueuedPhoto.PART_BYTES).put("parts", 2).put("next", 0).put("stored", false),
            JSONObject().put("part_bytes", QueuedPhoto.PART_BYTES).put("parts", 3).put("next", 4).put("stored", false),
            JSONObject().put("part_bytes", QueuedPhoto.PART_BYTES).put("parts", 3).put("next", 1).put("stored", true),
            JSONObject().put("part_bytes", QueuedPhoto.PART_BYTES),
        )

        answers.forEach { answer ->
            photos.waiting.clear()
            photos.waiting.add(photo)
            box.answer = answer

            uploader.keep()
            run()

            assertTrue(photos.done.isEmpty() && tasks.single().first > 0)
            uploader.stop()
            runOne()
        }
    }

    @Test
    fun onePartIsSentOfThePhotoItBelongsTo() {
        photos.waiting.add(photo("a"))

        uploader.keep()
        runOne()
        photos.waiting.clear()
        photos.waiting.add(photo("b", 1))
        run()

        assertEquals(listOf("announce a", "announce b", "send b 0"), box.requests)
        assertFalse("a" in photos.done)
    }

    private class Photos : PhotoSource {

        val waiting = mutableListOf<QueuedPhoto>()

        val done = mutableListOf<String>()

        var readable = true

        var failure: RuntimeException? = null

        override fun next(): QueuedPhoto? = waiting.firstOrNull()

        override fun part(photo: QueuedPhoto, index: Int): ByteArray? {
            failure?.let { throw it }

            return if (readable) ByteArray(photo.part(index).count()) else null
        }

        override fun done(photo: QueuedPhoto) {
            waiting.removeAll { it.id == photo.id }
            done.add(photo.id)
        }
    }

    private class Box : PhotoBox {

        val requests = mutableListOf<String>()

        val failOnce = mutableMapOf<String, Exception>()

        var always: Exception? = null

        var answer: JSONObject? = null

        private val received = mutableMapOf<String, Int>()

        override fun announce(photo: QueuedPhoto): UploadProgress = request(photo, "announce ${photo.id}") {}

        override fun send(photo: QueuedPhoto, index: Int, part: ByteArray): UploadProgress =
            request(photo, "send ${photo.id} $index") {
                assertEquals(received[photo.id] ?: 0, index)
                received[photo.id] = index + 1
            }

        private fun request(photo: QueuedPhoto, what: String, work: () -> Unit): UploadProgress {
            requests.add(what)
            always?.let { throw it }
            failOnce.remove(what)?.let { throw it }
            work()

            val next = received[photo.id] ?: 0

            return UploadProgress(
                photo,
                answer ?: JSONObject().put("part_bytes", QueuedPhoto.PART_BYTES).put("parts", photo.parts).put("next", next)
                    .put("stored", next == photo.parts),
            )
        }
    }
}
