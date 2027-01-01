package org.optigate.app.device

import android.content.ContentValues
import android.content.Context
import android.database.Cursor
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import java.util.UUID
import org.json.JSONObject
import org.optigate.app.core.CheckOutcome
import org.optigate.app.core.FoundItem
import org.optigate.app.core.HiddenFile
import org.optigate.app.core.HiddenReconciliation
import org.optigate.app.core.IndexCursor
import org.optigate.app.core.IndexReconciliation
import org.optigate.app.core.PhoneAlert
import org.optigate.app.core.PhotoOrientation
import org.optigate.app.core.QueuedPhoto
import org.optigate.app.core.SafetyBacklog
import org.optigate.app.core.SetupWindow
import org.optigate.app.core.UnsentAlerts
import org.optigate.app.core.VideoProgress

/**
 * What safety scanning found on the phone (internal #534,
 * the internal design notes 4.2): where it stands in the media index,
 * the photos and videos found and not yet checked (with those that just
 * left the index, held), rows still being written, the hidden files seen,
 * and the items deleted before they could be checked. Metadata only, plus,
 * once checked (slice 2d), each file's keyed hash and the totals of what
 * the checks decided, and the text-only alerts the box hasn't confirmed
 * yet (slice 2e): a found item's record only when it raised one; and which
 * sealed photos wait to be sent (slice 2f), by their alert's id; and the
 * 60-day setup scan's reach and how far it is (slice 3e); and how far a
 * video's check got before it paused (step 4b); and flagged texts' alerts
 * (internal #535), which TextLedger keeps the rest for. It lives in
 * credential-encrypted storage, so it can only be read once the phone was
 * unlocked, and is deleted when a parent turns scanning off.
 */
class SafetyLedger(
    private val context: Context,
    private val clock: () -> Long,
) : SQLiteOpenHelper(context, NAME, null, VERSION) {

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            "CREATE TABLE cursor (id INTEGER PRIMARY KEY CHECK (id = 1), version TEXT NOT NULL, " +
                "generation INTEGER NOT NULL, hidden_seen INTEGER NOT NULL)",
        )
        db.execSQL(
            "CREATE TABLE found (key TEXT PRIMARY KEY, source TEXT NOT NULL, found_ms INTEGER NOT NULL, " +
                "name TEXT NOT NULL, size_bytes INTEGER NOT NULL, mime_type TEXT NOT NULL, folder TEXT NOT NULL, " +
                "owner_package TEXT NOT NULL, checks TEXT NOT NULL, gone_ms INTEGER, dated_ms INTEGER)",
        )
        db.execSQL("CREATE TABLE pending (key TEXT PRIMARY KEY)")
        db.execSQL(
            "CREATE TABLE hidden (path TEXT PRIMARY KEY, size_bytes INTEGER NOT NULL, " +
                "modified_ms INTEGER NOT NULL, mime_type TEXT NOT NULL, settled INTEGER NOT NULL)",
        )
        db.execSQL(
            "CREATE TABLE vanished (key TEXT NOT NULL, source TEXT NOT NULL, found_ms INTEGER NOT NULL, " +
                "vanished_ms INTEGER NOT NULL, size_bytes INTEGER NOT NULL, folder TEXT NOT NULL)",
        )
        createCheckTables(db)
        createSetup(db)
    }

    /**
     * Only test phones had version 1: it starts again, from where the index
     * stands then. Later versions gain tables; a phone already scanning gains
     * the setup scan too, once, of the 60 days before now, and one whose
     * setup scan listed only photos lists its videos of the same 60 days.
     */
    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        if (oldVersion < FIRST_KEPT_VERSION) {
            TABLES.forEach { db.execSQL("DROP TABLE IF EXISTS $it") }
            onCreate(db)
            return
        }

        createCheckTables(db)

        if (oldVersion < SETUP_VERSION) {
            db.execSQL("ALTER TABLE found ADD COLUMN dated_ms INTEGER")
            createSetup(db)
        } else if (oldVersion < VIDEO_VERSION) {
            VIDEOS_LISTED.forEach { db.execSQL("ALTER TABLE setup ADD COLUMN $it INTEGER NOT NULL DEFAULT 0") }
        }

        if (oldVersion < VIDEO_VERSION && !hasColumn(db, PHOTOS, VIDEO)) {
            db.execSQL("ALTER TABLE $PHOTOS ADD COLUMN $VIDEO INTEGER NOT NULL DEFAULT 0")
        }
    }

    /** What the setup scan reaches, from when scanning was turned on. */
    fun setupWindow(): SetupWindow =
        readableDatabase.rawQuery("SELECT from_ms FROM setup", null).use {
            it.moveToFirst()
            SetupWindow(it.getLong(0))
        }

    /** Whether that source's photos were listed for the setup scan. */
    fun setupListed(source: FoundItem.Source): Boolean = flag(listedColumn(source))

    /** Whether that source's videos were listed too: false only on a phone that listed its photos before step 4b. */
    fun videosListed(source: FoundItem.Source): Boolean = flag(videosColumn(source))

    /** The setup scan's photos and videos from that source; one already found as new stays new. */
    fun listSetup(source: FoundItem.Source, items: List<FoundItem>) {
        transaction { db ->
            items.forEach { insert(db, it) }
            db.execSQL("UPDATE setup SET ${listedColumn(source)} = 1, ${videosColumn(source)} = 1")
        }
    }

    /** The setup scan's next photo or video, the newest first, other than those `passed`; null once none is left. */
    fun nextSetup(passed: Set<String> = emptySet()): FoundItem? {
        val notPassed = if (passed.isEmpty()) "" else "AND key NOT IN (${passed.joinToString { "?" }}) "

        return readableDatabase.rawQuery(
            "SELECT $FOUND_COLUMNS FROM found WHERE dated_ms IS NOT NULL AND gone_ms IS NULL " +
                "${notPassed}ORDER BY dated_ms DESC LIMIT 1",
            passed.toTypedArray(),
        ).use { if (it.moveToFirst()) item(it) else null }
    }

    /** How many photos and videos the setup scan finished, and how many are left. */
    fun setupCounts(): Pair<Int, Int> {
        val done = readableDatabase.rawQuery("SELECT done FROM setup", null).use {
            it.moveToFirst()
            it.getInt(0)
        }

        val left = readableDatabase.rawQuery("SELECT COUNT(*) FROM found WHERE dated_ms IS NOT NULL", null).use {
            it.moveToFirst()
            it.getInt(0)
        }

        return done to left
    }

    /** Whether a file with this keyed hash was checked before. */
    fun known(contentHash: String): Boolean =
        readableDatabase.rawQuery("SELECT 1 FROM scanned WHERE hash = ?", arrayOf(contentHash)).use { it.moveToFirst() }

    /** A file checked before, found again: no longer waiting, and counted as again; not as the setup scan's. */
    fun again(key: String) {
        transaction { db ->
            db.delete(FOUND, "$KEY = ?", arrayOf(key))
            db.delete(PROGRESS, "$KEY = ?", arrayOf(key))
            count(db, CheckOutcome.AGAIN, "")
        }
    }

    /** The alerts the box hasn't confirmed yet, oldest first. */
    fun pendingAlerts(limit: Int): List<PhoneAlert> =
        readableDatabase.rawQuery("SELECT body FROM alerts ORDER BY created_ms, rowid LIMIT ?", arrayOf(limit.toString())).use { rows ->
            val alerts = mutableListOf<PhoneAlert>()

            while (rows.moveToNext()) {
                alerts.add(PhoneAlert.fromJson(JSONObject(rows.getString(0))))
            }

            alerts
        }

    fun alertIds(): Set<String> = keys("SELECT id FROM $ALERTS", null)

    /**
     * A text's alert (internal #535) to the outbox. Its version with the texts
     * after it takes the first one's place; when that was sent already, it
     * is sent again and the box adds the texts after.
     */
    fun queueText(alert: PhoneAlert) {
        writableDatabase.execSQL(
            "INSERT INTO $ALERTS (id, body, created_ms) VALUES (?, ?, ?) ON CONFLICT (id) DO UPDATE SET body = excluded.body",
            arrayOf<Any>(alert.id, alert.toJson().toString(), clock()),
        )
    }

    /** The box holds these now: they leave the phone's outbox. */
    fun alertsSent(ids: Set<String>) {
        transaction { db -> ids.forEach { db.delete(ALERTS, "id = ?", arrayOf(it)) } }
    }

    /** The new photos to check, oldest first: neither held, nor a video, nor the setup scan's. */
    fun waiting(): List<FoundItem> = found("mime_type NOT LIKE ?")

    /** The new videos to check, oldest first (step 4b): neither held nor the setup scan's. */
    fun waitingVideos(): List<FoundItem> = found("mime_type LIKE ?")

    /** Where a video's check paused; null when it hasn't begun. */
    fun progress(key: String): VideoProgress? =
        readableDatabase.rawQuery("SELECT body FROM $PROGRESS WHERE key = ?", arrayOf(key)).use {
            if (it.moveToFirst()) VideoProgress.fromJson(JSONObject(it.getString(0))) else null
        }

    /** Only for a video still waiting: a check that ended meanwhile, or a file deleted, keeps none. */
    fun keepProgress(key: String, progress: VideoProgress) {
        writableDatabase.execSQL(
            "INSERT OR REPLACE INTO $PROGRESS (key, body) SELECT ?, ? WHERE EXISTS (SELECT 1 FROM found WHERE key = ?)",
            arrayOf<Any>(key, progress.toJson().toString(), key),
        )
    }

    /** A hidden file named like a photo that is a video: it waits for the video check. */
    fun markVideo(key: String) {
        writableDatabase.execSQL("UPDATE found SET mime_type = ? WHERE key = ?", arrayOf<Any>(UNKNOWN_VIDEO, key))
    }

    /**
     * Checked: no longer waiting, its hash kept; a file already checked (a
     * copy, a restore) counts as again, raises no alert and sends no
     * `photo`. False then.
     */
    fun checked(
        key: String,
        contentHash: String,
        outcome: CheckOutcome,
        category: String,
        alert: PhoneAlert?,
        photo: QueuedPhoto?,
        nowMs: Long,
    ): Boolean {
        var fresh = false

        transaction { db ->
            val setup = isSetup(db, key)

            db.delete(FOUND, "$KEY = ?", arrayOf(key))
            db.delete(PROGRESS, "$KEY = ?", arrayOf(key))

            val values = ContentValues().apply {
                put("hash", contentHash)
                put("at_ms", nowMs)
            }

            fresh = db.insertWithOnConflict(SCANNED, null, values, SQLiteDatabase.CONFLICT_IGNORE) != NOT_INSERTED

            count(db, if (fresh) outcome else CheckOutcome.AGAIN, if (fresh) category else "")

            if (setup && fresh) {
                setupDone(db)
            }

            if (fresh && alert != null) {
                queue(db, alert, nowMs)
            }

            if (fresh && photo != null) {
                queue(db, photo)
            }
        }

        return fresh
    }

    /** The oldest sealed photo whose alert the box holds: photos first, a video only `withVideo` (step 4c: on Wi-Fi). */
    fun nextPhoto(withVideo: Boolean = false): QueuedPhoto? =
        readableDatabase.rawQuery(
            "SELECT id, size_bytes, sha256, rotation, queued_ms, video FROM photos WHERE id NOT IN (SELECT id FROM alerts) " +
                "AND video <= ? ORDER BY video, queued_ms, rowid LIMIT 1",
            arrayOf(if (withVideo) TRUE.toString() else FALSE.toString()),
        ).use {
            if (it.moveToFirst()) {
                QueuedPhoto(it.getString(0), it.getInt(1), it.getString(2), PhotoOrientation.of(it.getInt(3)), it.getLong(4), it.getInt(5) == TRUE)
            } else {
                null
            }
        }

    fun queuedPhotos(): Set<String> = keys("SELECT id FROM photos", null)

    /** The photos waiting to be sent; a video is counted apart. */
    fun queuedBytes(): Long =
        readableDatabase.rawQuery("SELECT COALESCE(SUM(size_bytes), 0) FROM photos WHERE video = 0", null).use {
            it.moveToFirst()
            it.getLong(0)
        }

    /** Whether a video waits to be sent: one at a time. */
    fun queuedVideo(): Boolean = readableDatabase.rawQuery("SELECT 1 FROM photos WHERE video = 1 LIMIT 1", null).use { it.moveToFirst() }

    fun photoDone(id: String) {
        transaction { db -> db.delete(PHOTOS, "id = ?", arrayOf(id)) }
    }

    /** The photos queued before `beforeMs` leave the queue, and each is a parents' alert. */
    fun expirePhotos(beforeMs: Long, nowMs: Long) {
        transaction { db ->
            val expired = db.delete(PHOTOS, "queued_ms < ?", arrayOf(beforeMs.toString()))

            repeat(expired) { queue(db, PhoneAlert.expired(UUID.randomUUID().toString(), nowMs), nowMs) }
        }
    }

    /** Not checked and no longer waiting: not a photo, or one that can't be read. */
    fun dropped(key: String, outcome: CheckOutcome) {
        transaction { db ->
            if (isSetup(db, key)) {
                setupDone(db)
            }

            db.delete(FOUND, "$KEY = ?", arrayOf(key))
            db.delete(PROGRESS, "$KEY = ?", arrayOf(key))
            count(db, outcome, "")
        }
    }

    /** What the checks decided so far, by outcome and category: counts only. */
    fun totals(): Map<String, Int> =
        readableDatabase.rawQuery("SELECT outcome, category, count FROM totals ORDER BY outcome, category", null).use { rows ->
            val totals = linkedMapOf<String, Int>()

            while (rows.moveToNext()) {
                val category = rows.getString(1)

                totals[if (category.isEmpty()) rows.getString(0) else "${rows.getString(0)}/$category"] = rows.getInt(2)
            }

            totals
        }

    fun cursor(): IndexCursor? =
        readableDatabase.rawQuery("SELECT version, generation FROM cursor", null).use {
            if (it.moveToFirst()) IndexCursor(it.getString(0), it.getLong(1)) else null
        }

    /** Whether the hidden folders were readable once, so the files there since then count as new. */
    fun hiddenSeen(): Boolean =
        readableDatabase.rawQuery("SELECT hidden_seen FROM cursor", null).use { it.moveToFirst() && it.getInt(0) == TRUE }

    /** The found items still where they were found. */
    fun foundKeys(source: FoundItem.Source): Set<String> =
        keys("SELECT key FROM found WHERE source = ? AND gone_ms IS NULL", arrayOf(source.key))

    /** The found items that left the media index, held. */
    fun gone(): List<FoundItem> =
        readableDatabase.rawQuery("SELECT $FOUND_COLUMNS FROM found WHERE gone_ms IS NOT NULL", null).use { rows ->
            val items = mutableListOf<FoundItem>()

            while (rows.moveToNext()) {
                items.add(item(rows))
            }

            items
        }

    fun pending(): Set<String> = keys("SELECT key FROM pending", null)

    fun hidden(): Map<String, HiddenFile> =
        readableDatabase.rawQuery("SELECT path, size_bytes, modified_ms, mime_type, settled FROM hidden", null).use { rows ->
            val files = mutableMapOf<String, HiddenFile>()

            while (rows.moveToNext()) {
                files[rows.getString(0)] =
                    HiddenFile(rows.getString(0), rows.getLong(1), rows.getLong(2), rows.getString(3), rows.getInt(4) == TRUE)
            }

            files
        }

    /** Something is held or still settling, so another look should follow soon. */
    fun unsettled(): Boolean =
        readableDatabase.rawQuery(
            "SELECT EXISTS (SELECT 1 FROM found WHERE gone_ms IS NOT NULL) OR EXISTS (SELECT 1 FROM hidden WHERE settled = 0)",
            null,
        ).use { it.moveToFirst() && it.getInt(0) == TRUE }

    /**
     * Where the index stands now; nothing before it counts as new. Found
     * hidden items are kept. The index's photos are listed for the setup
     * scan again: after Android rebuilds its index, the ids it had are gone.
     */
    fun startAt(cursor: IndexCursor) {
        transaction { db ->
            db.delete(PENDING, null, null)
            db.delete(FOUND, "source = ?", arrayOf(FoundItem.Source.INDEX.key))
            db.execSQL("UPDATE setup SET ${listedColumn(FoundItem.Source.INDEX)} = 0")
            db.execSQL(
                "INSERT INTO cursor (id, version, generation, hidden_seen) VALUES (1, ?, ?, 0) " +
                    "ON CONFLICT (id) DO UPDATE SET version = excluded.version, generation = excluded.generation",
                arrayOf<Any>(cursor.version, cursor.generation),
            )
        }
    }

    /** The hidden files there now; none of them counts as new. */
    fun startHiddenAt(files: List<HiddenFile>) {
        transaction { db ->
            replaceHidden(db, files.map { it.settled() })
            db.execSQL("UPDATE cursor SET hidden_seen = 1")
        }
    }

    fun save(outcome: IndexReconciliation.Outcome, nowMs: Long) {
        transaction { db ->
            outcome.gone.forEach { key ->
                db.execSQL("UPDATE found SET gone_ms = ? WHERE key = ?", arrayOf<Any>(nowMs, key))
            }
            outcome.found.forEach { insert(db, it) }
            db.delete(PENDING, null, null)
            outcome.pending.forEach { db.insert(PENDING, null, ContentValues().apply { put(KEY, it) }) }
            db.execSQL("UPDATE cursor SET generation = ?", arrayOf<Any>(outcome.generation))
        }
    }

    fun save(outcome: HiddenReconciliation.Outcome, nowMs: Long) {
        transaction { db ->
            outcome.moved.forEach { db.delete(FOUND, "$KEY = ?", arrayOf(it)) }
            vanish(db, outcome.vanished, nowMs)
            outcome.found.forEach { insert(db, it) }
            replaceHidden(db, outcome.known)
        }
    }

    /** Held items that never turned up again: deleted before they could be checked. */
    fun vanish(keys: Set<String>, nowMs: Long) {
        transaction { db -> vanish(db, keys, nowMs) }
    }

    fun backlog(): SafetyBacklog {
        val waiting = readableDatabase.rawQuery("SELECT COUNT(*), MIN(found_ms) FROM found WHERE dated_ms IS NULL", null).use {
            it.moveToFirst()
            Pair(it.getInt(0), if (it.isNull(1)) null else it.getLong(1))
        }

        val vanished = readableDatabase.rawQuery("SELECT COUNT(*) FROM vanished", null).use {
            it.moveToFirst()
            it.getInt(0)
        }

        val checkedKeys = CheckOutcome.entries.filter { it.checked }.map { it.key }

        val checked = readableDatabase.rawQuery(
            "SELECT COALESCE(SUM(count), 0) FROM totals WHERE outcome IN (${checkedKeys.joinToString { "?" }})",
            checkedKeys.toTypedArray(),
        ).use {
            it.moveToFirst()
            it.getInt(0)
        }

        val unsent = readableDatabase.rawQuery("SELECT COUNT(*), MIN(created_ms) FROM $ALERTS", null).use {
            it.moveToFirst()
            UnsentAlerts(it.getInt(0), if (it.isNull(1)) null else it.getLong(1))
        }

        return SafetyBacklog(waiting.first, waiting.second, vanished, checked, unsent = unsent)
    }

    /** Scanning was turned off, or management removed: nothing found is kept. */
    fun forget() {
        close()
        context.deleteDatabase(NAME)
    }

    private fun found(kind: String): List<FoundItem> =
        readableDatabase.rawQuery(
            "SELECT $FOUND_COLUMNS FROM found WHERE gone_ms IS NULL AND dated_ms IS NULL AND $kind ORDER BY found_ms",
            arrayOf(VIDEO_TYPES),
        ).use { rows ->
            val items = mutableListOf<FoundItem>()

            while (rows.moveToNext()) {
                items.add(item(rows))
            }

            items
        }

    private fun hasColumn(db: SQLiteDatabase, table: String, column: String): Boolean =
        db.rawQuery("PRAGMA table_info($table)", null).use { rows ->
            var found = false

            while (rows.moveToNext()) {
                found = found || rows.getString(rows.getColumnIndexOrThrow(NAME_COLUMN)) == column
            }

            found
        }

    private fun flag(column: String): Boolean =
        readableDatabase.rawQuery("SELECT $column FROM setup", null).use { it.moveToFirst() && it.getInt(0) == TRUE }

    private fun keys(query: String, arguments: Array<String>?): Set<String> =
        readableDatabase.rawQuery(query, arguments).use { rows ->
            val found = mutableSetOf<String>()

            while (rows.moveToNext()) {
                found.add(rows.getString(0))
            }

            found
        }

    private fun item(row: Cursor): FoundItem =
        FoundItem(
            key = row.getString(0),
            source = FoundItem.Source.of(row.getString(1)),
            foundMs = row.getLong(2),
            name = row.getString(3),
            sizeBytes = row.getLong(4),
            mimeType = row.getString(5),
            folder = row.getString(6),
            ownerPackage = row.getString(7),
            checks = row.getString(8).split(CHECK_SEPARATOR).filter { it.isNotEmpty() }.toSet(),
            goneMs = if (row.isNull(9)) null else row.getLong(9),
            datedMs = if (row.isNull(10)) null else row.getLong(10),
        )

    private fun insert(db: SQLiteDatabase, item: FoundItem) {
        val values = ContentValues().apply {
            put(KEY, item.key)
            put("source", item.source.key)
            put("found_ms", item.foundMs)
            put("name", item.name)
            put("size_bytes", item.sizeBytes)
            put("mime_type", item.mimeType)
            put("folder", item.folder)
            put("owner_package", item.ownerPackage)
            put("checks", item.checks.sorted().joinToString(CHECK_SEPARATOR))
            put("dated_ms", item.datedMs)
        }

        db.insertWithOnConflict(FOUND, null, values, SQLiteDatabase.CONFLICT_IGNORE)
    }

    /** Found items gone before their check move to `vanished`, and each one is a parents' alert (slice 2e). */
    private fun vanish(db: SQLiteDatabase, keys: Set<String>, nowMs: Long) {
        keys.forEach { key ->
            db.rawQuery("SELECT source, name, folder, size_bytes, found_ms, dated_ms FROM found WHERE key = ?", arrayOf(key)).use { row ->
                if (row.moveToFirst()) {
                    val datedMs = if (row.isNull(5)) null else row.getLong(5)

                    val alert = PhoneAlert.deleted(
                        UUID.randomUUID().toString(), row.getString(0), row.getString(1), row.getString(2), row.getLong(3),
                        row.getLong(4), nowMs, datedMs,
                    )

                    queue(db, alert, nowMs)

                    if (datedMs != null) {
                        setupDone(db)
                    }
                }
            }

            db.execSQL(
                "INSERT INTO vanished (key, source, found_ms, vanished_ms, size_bytes, folder) " +
                    "SELECT key, source, found_ms, ?, size_bytes, folder FROM found WHERE key = ?",
                arrayOf<Any>(nowMs, key),
            )
            db.delete(FOUND, "$KEY = ?", arrayOf(key))
            db.delete(PROGRESS, "$KEY = ?", arrayOf(key))
        }
    }

    private fun replaceHidden(db: SQLiteDatabase, files: List<HiddenFile>) {
        db.delete(HIDDEN, null, null)

        files.forEach { file ->
            val values = ContentValues().apply {
                put("path", file.path)
                put("size_bytes", file.sizeBytes)
                put("modified_ms", file.modifiedMs)
                put("mime_type", file.mimeType)
                put("settled", if (file.settled) TRUE else FALSE)
            }

            db.insert(HIDDEN, null, values)
        }
    }

    private fun queue(db: SQLiteDatabase, alert: PhoneAlert, nowMs: Long) {
        val values = ContentValues().apply {
            put("id", alert.id)
            put("body", alert.toJson().toString())
            put("created_ms", nowMs)
        }

        db.insertWithOnConflict(ALERTS, null, values, SQLiteDatabase.CONFLICT_IGNORE)
    }

    private fun queue(db: SQLiteDatabase, photo: QueuedPhoto) {
        val values = ContentValues().apply {
            put("id", photo.id)
            put("size_bytes", photo.sizeBytes)
            put("sha256", photo.sha256)
            put("rotation", photo.orientation.exif)
            put("queued_ms", photo.queuedMs)
            put(VIDEO, if (photo.video) TRUE else FALSE)
        }

        db.insertOrThrow(PHOTOS, null, values)
    }

    private fun createCheckTables(db: SQLiteDatabase) {
        db.execSQL(
            "CREATE TABLE IF NOT EXISTS photos (id TEXT PRIMARY KEY, size_bytes INTEGER NOT NULL, sha256 TEXT NOT NULL, " +
                "rotation INTEGER NOT NULL, queued_ms INTEGER NOT NULL, video INTEGER NOT NULL DEFAULT 0)",
        )
        db.execSQL("CREATE TABLE IF NOT EXISTS alerts (id TEXT PRIMARY KEY, body TEXT NOT NULL, created_ms INTEGER NOT NULL)")
        db.execSQL("CREATE TABLE IF NOT EXISTS scanned (hash TEXT PRIMARY KEY, at_ms INTEGER NOT NULL)")
        db.execSQL("CREATE TABLE IF NOT EXISTS $PROGRESS (key TEXT PRIMARY KEY, body TEXT NOT NULL)")
        db.execSQL(
            "CREATE TABLE IF NOT EXISTS totals (outcome TEXT NOT NULL, category TEXT NOT NULL, " +
                "count INTEGER NOT NULL, PRIMARY KEY (outcome, category))",
        )
    }

    /** The setup scan reaches back 60 days from now: from when scanning was turned on, or from this update. */
    private fun createSetup(db: SQLiteDatabase) {
        db.execSQL(
            "CREATE TABLE setup (id INTEGER PRIMARY KEY CHECK (id = 1), from_ms INTEGER NOT NULL, " +
                "index_listed INTEGER NOT NULL, hidden_listed INTEGER NOT NULL, done INTEGER NOT NULL, " +
                "index_videos INTEGER NOT NULL, hidden_videos INTEGER NOT NULL)",
        )
        db.execSQL(
            "INSERT INTO setup (id, from_ms, index_listed, hidden_listed, done, index_videos, hidden_videos) VALUES (1, ?, 0, 0, 0, 0, 0)",
            arrayOf<Any>(SetupWindow.endingAt(clock()).fromMs),
        )
    }

    private fun isSetup(db: SQLiteDatabase, key: String): Boolean =
        db.rawQuery("SELECT 1 FROM found WHERE key = ? AND dated_ms IS NOT NULL", arrayOf(key)).use { it.moveToFirst() }

    private fun setupDone(db: SQLiteDatabase) {
        db.execSQL("UPDATE setup SET done = done + 1")
    }

    private fun listedColumn(source: FoundItem.Source): String =
        when (source) {
            FoundItem.Source.INDEX -> "index_listed"
            FoundItem.Source.HIDDEN -> "hidden_listed"
        }

    private fun videosColumn(source: FoundItem.Source): String =
        when (source) {
            FoundItem.Source.INDEX -> INDEX_VIDEOS
            FoundItem.Source.HIDDEN -> HIDDEN_VIDEOS
        }

    private fun count(db: SQLiteDatabase, outcome: CheckOutcome, category: String) {
        db.execSQL(
            "INSERT INTO totals (outcome, category, count) VALUES (?, ?, 1) " +
                "ON CONFLICT (outcome, category) DO UPDATE SET count = count + 1",
            arrayOf<Any>(outcome.key, category),
        )
    }

    private fun transaction(work: (SQLiteDatabase) -> Unit) {
        val db = writableDatabase

        db.beginTransaction()

        try {
            work(db)
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
    }

    private companion object {
        const val NAME = "safety-ledger.db"
        const val VERSION = 7
        const val SETUP_VERSION = 6
        const val VIDEO_VERSION = 7
        const val PROGRESS = "video_progress"
        const val VIDEO = "video"
        const val NAME_COLUMN = "name"
        const val INDEX_VIDEOS = "index_videos"
        const val HIDDEN_VIDEOS = "hidden_videos"
        const val ALERTS = "alerts"
        const val PHOTOS = "photos"
        const val FIRST_KEPT_VERSION = 2
        const val SCANNED = "scanned"
        const val NOT_INSERTED = -1L
        const val VIDEO_TYPES = "video/%"
        const val UNKNOWN_VIDEO = "video/unknown"
        const val FOUND = "found"
        const val PENDING = "pending"
        const val HIDDEN = "hidden"
        const val KEY = "key"
        const val CHECK_SEPARATOR = ","
        const val TRUE = 1
        const val FALSE = 0

        const val FOUND_COLUMNS =
            "key, source, found_ms, name, size_bytes, mime_type, folder, owner_package, checks, gone_ms, dated_ms"

        val TABLES = listOf("cursor", FOUND, PENDING, HIDDEN, "vanished", SCANNED, "totals", ALERTS, PHOTOS, "setup", PROGRESS)

        val VIDEOS_LISTED = listOf(INDEX_VIDEOS, HIDDEN_VIDEOS)
    }
}
