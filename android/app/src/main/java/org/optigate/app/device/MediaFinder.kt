package org.optigate.app.device

import java.io.File
import java.util.UUID
import org.optigate.app.core.CheckOutcome
import org.optigate.app.core.FoundItem
import org.optigate.app.core.GoneHold
import org.optigate.app.core.HiddenFile
import org.optigate.app.core.HiddenReconciliation
import org.optigate.app.core.IndexCursor
import org.optigate.app.core.IndexReconciliation
import org.optigate.app.core.PhoneAlert
import org.optigate.app.core.QueuedPhoto
import org.optigate.app.core.SafetyBacklog
import org.optigate.app.core.SetupProgress
import org.optigate.app.core.SystemThumbnail
import org.optigate.app.core.Verdict
import org.optigate.app.core.VideoProgress

/**
 * One look for new photos and videos (internal #534,
 * the internal design notes 4.2), saved to the ledger in one go.
 * The first look sets where the index stands: what was already on the
 * phone isn't new (the setup scan, step 3, checks it). After Android
 * rebuilds its index the ids change, so it starts over from there.
 * The hidden folders are walked only on a full look, and only with
 * all-files access; the first walk with it sets what's already there.
 * An item that left the index is held (`hold`) in case a walk finds it in
 * a Recycle bin; only then does it count as deleted. After the first look
 * at each, the photos and videos already in the index and the hidden
 * folders that the 60-day window reaches are listed for the setup scan
 * (slice 3e; videos since step 4b).
 */
class MediaFinder(
    private val index: MediaIndex,
    private val hidden: HiddenMedia,
    private val ledger: SafetyLedger,
    private val hold: GoneHold,
    private val photos: PhotoQueue,
    private val clock: () -> Long,
    private val freeBytes: () -> Long,
) {

    /** The hidden folders the last full look walked, for the folder watchers. */
    var hiddenFolders: List<File> = emptyList()
        private set

    /** `wanted`: asked under the same lock as `forget`, so no look after it makes a new ledger. */
    @Synchronized
    fun look(full: Boolean, wanted: () -> Boolean) {
        if (!wanted()) {
            return
        }

        lookInIndex()

        if (full && hidden.allowed()) {
            lookInHiddenFolders()
        }

        ledger.vanish(hold.expired(ledger.gone(), clock()), clock())
        photos.expire()
    }

    /** Something is held or still settling: another full look should follow in a few seconds. */
    fun unsettled(): Boolean = ledger.unsettled()

    @Synchronized
    fun forget() {
        hiddenFolders = emptyList()
        photos.forget()
        ledger.forget()
    }

    /** `waiting`: why the setup scan can't go on now, if it can't. */
    fun backlog(waiting: (FoundItem) -> SetupProgress.Waiting?): SafetyBacklog {
        val backlog = ledger.backlog()
        val (done, left) = ledger.setupCounts()
        val next = ledger.nextSetup()
        val setup = SetupProgress(done, left, next?.let(waiting))

        return SafetyBacklog(backlog.waiting, backlog.oldestFoundMs, backlog.vanished, backlog.checked, setup, backlog.unsent)
    }

    /** The new photos waiting to be checked, oldest first. */
    fun waiting(): List<FoundItem> = ledger.waiting()

    /** The new videos waiting to be checked, oldest first (step 4b). */
    fun waitingVideos(): List<FoundItem> = ledger.waitingVideos()

    /** Where a video's check paused; null when it hasn't begun. */
    fun progress(key: String): VideoProgress? = ledger.progress(key)

    /** Unless scanning was turned off meanwhile (`wanted`, under `forget`'s lock). */
    @Synchronized
    fun keepProgress(key: String, progress: VideoProgress, wanted: () -> Boolean) {
        if (wanted()) {
            ledger.keepProgress(key, progress)
        }
    }

    /** The setup scan's next photo or video other than those `passed`, or null once none is left. */
    fun nextSetup(passed: Set<String> = emptySet()): FoundItem? = ledger.nextSetup(passed)

    /** Whether a file with this keyed hash was checked before. */
    @Synchronized
    fun known(contentHash: String): Boolean = ledger.known(contentHash)

    /**
     * Whether the files waiting to be sent leave room for this one, should
     * it be flagged: photos up to 256 MB in all; one video at a time
     * (step 4c), with room on the phone for it and 2 GB besides.
     */
    fun room(item: FoundItem): Boolean =
        if (video(item)) {
            !ledger.queuedVideo() && freeBytes() >= minOf(item.sizeBytes, QueuedPhoto.MAX_VIDEO_BYTES.toLong()) + SPARE_BYTES
        } else {
            ledger.queuedBytes() + item.sizeBytes <= QueuedPhoto.MAX_QUEUED_BYTES
        }

    fun video(item: FoundItem): Boolean = item.mimeType.startsWith(VIDEO)

    /** One check's result into the ledger; nothing once scanning is off (`wanted`, under `forget`'s lock). */
    @Synchronized
    fun record(item: FoundItem, result: SafetyScanner.Result, wanted: () -> Boolean) {
        if (!wanted()) {
            return
        }

        when (result) {
            is SafetyScanner.Result.Checked -> record(item, result)
            SafetyScanner.Result.Known -> ledger.again(item.key)
            SafetyScanner.Result.Video -> ledger.markVideo(item.key)
            SafetyScanner.Result.NotMedia -> ledger.dropped(item.key, CheckOutcome.NOT_MEDIA)
            SafetyScanner.Result.Unreadable -> ledger.dropped(item.key, CheckOutcome.UNREADABLE)
            SafetyScanner.Result.Missing -> Unit
        }
    }

    /** One video check's result; nothing once scanning is off (`wanted`, under `forget`'s lock). */
    @Synchronized
    fun record(item: FoundItem, result: VideoScanner.Result, wanted: () -> Boolean) {
        if (!wanted()) {
            return
        }

        when (result) {
            is VideoScanner.Result.Checked -> video(item, result.contentHash, result.verdict.verdict, UUID.randomUUID().toString(), null)

            is VideoScanner.Result.Paused -> ledger.keepProgress(item.key, result.progress)
            VideoScanner.Result.Known -> ledger.again(item.key)
            VideoScanner.Result.Unreadable -> ledger.dropped(item.key, CheckOutcome.UNREADABLE)
            VideoScanner.Result.Missing -> Unit
        }
    }

    /** A checked video whose file, or flagged frame, was sealed under `id` (step 4c); nothing once scanning is off. */
    @Synchronized
    fun record(item: FoundItem, checked: VideoScanner.Result.Checked, sent: SentVideo, wanted: () -> Boolean) {
        if (wanted()) {
            video(item, checked.contentHash, sent.verdict, sent.id, sent.queued)
        } else {
            sent.queued?.let { photos.discard(it) }
        }
    }

    private fun video(item: FoundItem, contentHash: String, verdict: Verdict, id: String, queued: QueuedPhoto?) {
        val fresh = ledger.checked(item.key, contentHash, CheckOutcome.of(verdict), category(verdict), PhoneAlert.of(verdict, id), queued, clock())

        if (queued != null && !fresh) {
            photos.discard(queued)
        }
    }

    /** Work on the queued photos, or null once scanning is off (`wanted`, under `forget`'s lock). */
    @Synchronized
    fun <T> withPhotos(wanted: () -> Boolean, work: (PhotoQueue) -> T): T? = if (wanted()) work(photos) else null

    /** Counts only, by outcome and category. */
    fun totals(): Map<String, Int> = ledger.totals()

    /** Every alert in the outbox, by its id. */
    fun alertIds(): Set<String> = ledger.alertIds()

    fun pendingAlerts(): List<PhoneAlert> = ledger.pendingAlerts(PhoneAlert.MAX_PER_REQUEST)

    @Synchronized
    fun alertsSent(ids: Set<String>, wanted: () -> Boolean) {
        if (wanted()) {
            ledger.alertsSent(ids)
        }
    }

    /** The photo is sealed before its alert is kept, and goes again if there is none. */
    private fun record(item: FoundItem, result: SafetyScanner.Result.Checked) {
        val id = UUID.randomUUID().toString()
        val queued = result.photo?.let { photos.seal(id, it) }

        val fresh = ledger.checked(
            item.key, result.contentHash, CheckOutcome.of(result.verdict), category(result.verdict),
            PhoneAlert.of(result.verdict, id), queued, clock(),
        )

        if (queued != null && !fresh) {
            photos.discard(queued)
        }
    }

    private fun category(verdict: Verdict): String =
        when (verdict) {
            Verdict.Clean -> ""
            is Verdict.SexualPath -> verdict.record.category
            is Verdict.OtherFlag -> verdict.record.category
        }

    private fun lookInIndex() {
        val version = index.version()
        val cursor = ledger.cursor()

        if (cursor == null || cursor.rebuilt(version)) {
            ledger.startAt(IndexCursor(version, index.generation()))
            listSetupInIndex()
            return
        }

        listSetupInIndex()
        listSetupVideosInIndex()

        val found = ledger.foundKeys(FoundItem.Source.INDEX)
        val pending = ledger.pending()
        val rows = index.changedSince(cursor.generation)
        val present = index.present(found + pending)

        val outcome = IndexReconciliation(found, pending, cursor.generation).of(rows, present, clock())

        ledger.save(outcome, clock())
    }

    private fun lookInHiddenFolders() {
        val folders = hidden.folders()
        val files = withoutSystemThumbnails(hidden.files(folders))

        hiddenFolders = folders

        if (!ledger.hiddenSeen()) {
            ledger.startHiddenAt(files)
        } else {
            reconcileHidden(files)
        }

        val listed = ledger.setupListed(FoundItem.Source.HIDDEN)

        if (!listed || !ledger.videosListed(FoundItem.Source.HIDDEN)) {
            val window = ledger.setupWindow()
            val listing = if (listed) files.filter { it.mimeType.startsWith(VIDEO) } else files

            val reached = listing.mapNotNull { file ->
                window.dated(null, file.modifiedMs)?.let { file.found(clock()).dated(it) }
            }

            ledger.listSetup(FoundItem.Source.HIDDEN, reached)
        }
    }

    /** Once per turning-on, and again after Android rebuilt its index. */
    private fun listSetupInIndex() {
        if (!ledger.setupListed(FoundItem.Source.INDEX)) {
            ledger.listSetup(FoundItem.Source.INDEX, index.existing(ledger.setupWindow(), clock()))
        }
    }

    /** A phone whose setup scan listed only its photos, before step 4b, lists its videos of the same 60 days once. */
    private fun listSetupVideosInIndex() {
        if (!ledger.videosListed(FoundItem.Source.INDEX)) {
            ledger.listSetup(FoundItem.Source.INDEX, index.existing(ledger.setupWindow(), clock(), setOf(MediaIndex.VIDEO)))
        }
    }

    private fun reconcileHidden(files: List<HiddenFile>) {
        val reconciliation = HiddenReconciliation(ledger.hidden(), ledger.foundKeys(FoundItem.Source.HIDDEN), ledger.gone())

        ledger.save(reconciliation.of(files, clock()), clock())
    }

    /** Android's own thumbnails of indexed photos and videos: those are checked themselves. */
    private fun withoutSystemThumbnails(files: List<HiddenFile>): List<HiddenFile> {
        val thumbnails = files.associateWith { SystemThumbnail(it.path).keys }.filterValues { it.isNotEmpty() }

        if (thumbnails.isEmpty()) {
            return files
        }

        val indexed = index.present(thumbnails.values.flatten().toSet())

        return files.filterNot { file -> thumbnails[file]?.any { it in indexed } == true }
    }

    private companion object {
        const val VIDEO = "video/"

        /** Left free on the phone beside a video waiting to be sent. */
        const val SPARE_BYTES = 2L * 1024 * 1024 * 1024
    }
}
