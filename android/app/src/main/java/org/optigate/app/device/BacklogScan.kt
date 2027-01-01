package org.optigate.app.device

import org.optigate.app.core.FoundItem
import org.optigate.app.core.SetupSlice
import org.optigate.app.core.VideoGate

/**
 * Checks the photos and videos waiting in the ledger (internal #534, design note
 * 4.2-4.5), after each look and only once the picture models are ready:
 * the new photos first, oldest first, one at a time, stopping as soon as
 * scanning is turned off. Then the new videos (step 4b), while the phone
 * is plugged in or on Wi-Fi, for a slice at most, each counted from when
 * its file was read: one cut off goes on where it paused; one flagged and plain is sealed to be sent (step 4c),
 * and none is checked while one waits to be sent, or the phone lacks the
 * room for it. Then a slice of the 60-day setup scan's (slice 3e),
 * photos and videos, newest first: the next look, for new photos, comes in
 * between. The results stay on the phone: the ledger keeps totals, and the
 * log gets them after each run, never anything about one photo or video.
 */
class BacklogScan(
    private val finder: MediaFinder,
    private val scanner: () -> SafetyScanner?,
    private val ready: () -> Boolean,
    private val setup: SetupSlice,
    private val videoGate: VideoGate,
    private val sender: VideoSender,
    private val clock: () -> Long,
    private val sliceMs: Long,
    private val log: (String) -> Unit,
) {

    init {
        require(sliceMs > 0) { "a slice takes some time" }
    }

    /** `wanted`: false once scanning is off. True when it may go on now: videos or the setup scan's are left. */
    fun run(wanted: () -> Boolean): Boolean {
        if (!wanted() || !ready()) {
            return false
        }

        val waiting = finder.waiting()
        val videos = if (videoGate.open()) finder.waitingVideos() else emptyList()

        if (waiting.isEmpty() && videos.isEmpty() && !setup.open(finder.nextSetup())) {
            return false
        }

        val checks = scanner() ?: return false
        var more = false

        checks.use {
            if (!it.start()) {
                log(NOT_STARTED)
                return false
            }

            for (item in waiting) {
                if (!wanted()) {
                    break
                }

                finder.record(item, it.scan(item), wanted)
            }

            val videoChecks = it.videos()

            more = newVideosLeft(videoChecks, videos, wanted) ||
                setup.run(finder::nextSetup, wanted) { item -> setupItem(it, videoChecks, item, wanted) }
        }

        log("$TOTALS ${finder.totals()}")

        return more
    }

    /** True when the slice ended with a video paused or left, and checking may go on: the setup scan waits. */
    private fun newVideosLeft(checks: VideoScanner, videos: List<FoundItem>, wanted: () -> Boolean): Boolean {
        val untilMs = clock() + sliceMs
        val going = { wanted() && videoGate.open() && clock() < untilMs }

        for (video in videos) {
            if (!going() || !finder.room(video)) {
                break
            }

            check(checks, video, { turn(wanted) }, wanted)
        }

        return clock() >= untilMs && wanted() && videoGate.open()
    }

    /** While a new video's check that starts now may go on. */
    private fun turn(wanted: () -> Boolean): () -> Boolean {
        val endMs = clock() + sliceMs

        return { wanted() && videoGate.open() && clock() < endMs }
    }

    private fun setupItem(photos: SafetyScanner, videos: VideoScanner, item: FoundItem, wanted: () -> Boolean) {
        if (finder.video(item)) {
            check(videos, item, { setup.going(item, wanted) }, wanted)
        } else {
            finder.record(item, photos.scan(item), wanted)
        }
    }

    private fun check(videos: VideoScanner, item: FoundItem, begin: () -> () -> Boolean, wanted: () -> Boolean) {
        val result = videos.scan(item, finder.progress(item.key), begin) { progress -> finder.keepProgress(item.key, progress, wanted) }

        if (result is VideoScanner.Result.Checked) {
            finder.record(item, result, sender.prepare(item, result), wanted)
        } else {
            finder.record(item, result, wanted)
        }
    }

    private companion object {
        const val NOT_STARTED = "safety scanning: a model didn't pass its check; photos and videos wait"
        const val TOTALS = "safety scanning: checked so far"
    }
}
