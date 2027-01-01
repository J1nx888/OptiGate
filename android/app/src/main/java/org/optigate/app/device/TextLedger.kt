package org.optigate.app.device

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import org.json.JSONObject
import org.optigate.app.core.AfterWait
import org.optigate.app.core.ConversationWindow

/**
 * Where checking texts stands on the phone (internal #535, design note 11.1):
 * how far the SMS and MMS databases were read, new texts and the 60-day
 * history apart, the keyed hashes of the flagged texts already alerted on,
 * so a text read twice (its database row, the screen, its notification)
 * alerts once, and the alerts waiting for the texts after them. Never a
 * text that wasn't flagged, or in a conversation the phone filter tripped
 * on (step 7): those wait here for the box, taking the later texts of
 * their conversation, and when each conversation's last window could go,
 * by its keyed hash. It lives in credential-encrypted
 * storage and is deleted when a parent turns scanning off.
 */
class TextLedger(private val context: Context) : SQLiteOpenHelper(context, NAME, null, VERSION) {

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            "CREATE TABLE reach (kind TEXT PRIMARY KEY, live INTEGER NOT NULL, history INTEGER NOT NULL, " +
                "history_end INTEGER NOT NULL)",
        )
        db.execSQL("CREATE TABLE $WINDOW (id INTEGER PRIMARY KEY CHECK (id = 1), $FROM_MS INTEGER NOT NULL)")
        db.execSQL("CREATE TABLE seen (hash TEXT PRIMARY KEY, at_ms INTEGER NOT NULL)")
        db.execSQL("CREATE TABLE waits (id TEXT PRIMARY KEY, body TEXT NOT NULL)")
        createConversations(db)
        addGrowing(db)
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        if (oldVersion < CONVERSATIONS_VERSION) {
            createConversations(db)
        }

        if (oldVersion < GROWING_VERSION) {
            addGrowing(db)
        }
    }

    private fun createConversations(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE $OUTBOX (id TEXT PRIMARY KEY, at_ms INTEGER NOT NULL, body TEXT NOT NULL)")
        db.execSQL("CREATE TABLE $SENT (hash TEXT PRIMARY KEY, at_ms INTEGER NOT NULL)")
    }

    /** A window's conversation, when it may go, and the window itself, so later texts can join it. */
    private fun addGrowing(db: SQLiteDatabase) {
        db.execSQL("ALTER TABLE $OUTBOX ADD COLUMN $HASH TEXT")
        db.execSQL("ALTER TABLE $OUTBOX ADD COLUMN $DUE_MS INTEGER NOT NULL DEFAULT 0")
        db.execSQL("ALTER TABLE $OUTBOX ADD COLUMN $KEPT TEXT")
    }

    /** When the conversation with this keyed hash last had a window that may go, if it did in the last day. */
    fun windowedAt(hash: String): Long? =
        readableDatabase.rawQuery("SELECT $AT_MS FROM $SENT WHERE hash = ?", arrayOf(hash)).use {
            if (it.moveToFirst()) it.getLong(0) else null
        }

    /** The window of the conversation with this keyed hash that waits for a check-in, if one does. */
    fun waitingWindow(hash: String): ConversationWindow? =
        readableDatabase.rawQuery("SELECT $KEPT FROM $OUTBOX WHERE $HASH = ? AND $KEPT IS NOT NULL", arrayOf(hash)).use {
            if (it.moveToFirst()) ConversationWindow.fromJson(JSONObject(it.getString(0))) else null
        }

    /** A window waits for the first check-in from `dueMs`; its conversation's next one waits an hour from then. */
    fun keepWindow(hash: String, window: ConversationWindow, nowMs: Long, dueMs: Long) {
        transaction { db ->
            val sent = ContentValues().apply {
                put("hash", hash)
                put(AT_MS, dueMs)
            }

            db.insertWithOnConflict(SENT, null, sent, SQLiteDatabase.CONFLICT_REPLACE)

            val waiting = ContentValues().apply {
                put("id", window.id)
                put(AT_MS, nowMs)
                put(HASH, hash)
                put(DUE_MS, dueMs)
                put(KEPT, window.toJson().toString())
                put(BODY, window.body())
            }

            db.insertWithOnConflict(OUTBOX, null, waiting, SQLiteDatabase.CONFLICT_REPLACE)
        }
    }

    /** A waiting window with a later text, or another family, added. */
    fun updateWindow(window: ConversationWindow) {
        val values = ContentValues().apply {
            put(KEPT, window.toJson().toString())
            put(BODY, window.body())
        }

        transaction { db -> db.update(OUTBOX, values, "id = ?", arrayOf(window.id)) }
    }

    /** The windows that may go, oldest first, each as its request body; those older than `keptMs` are dropped first. */
    fun windows(nowMs: Long, keptMs: Long): List<ConversationWindow.Waiting> {
        transaction { db ->
            val before = arrayOf((nowMs - keptMs).toString())

            db.delete(OUTBOX, "at_ms <= ?", before)
            db.delete(SENT, "at_ms <= ?", before)
        }

        return readableDatabase.rawQuery(
            "SELECT id, $BODY FROM $OUTBOX WHERE $DUE_MS <= ? ORDER BY at_ms", arrayOf(nowMs.toString()),
        ).use { rows ->
            val windows = mutableListOf<ConversationWindow.Waiting>()

            while (rows.moveToNext()) {
                windows.add(ConversationWindow.Waiting(rows.getString(0), rows.getString(1)))
            }

            windows
        }
    }

    /** The box holds it, or can never take it. */
    fun dropWindow(id: String) {
        transaction { db -> db.delete(OUTBOX, "id = ?", arrayOf(id)) }
    }

    /** False until checking texts first started. */
    fun started(): Boolean = readableDatabase.rawQuery("SELECT 1 FROM $WINDOW", null).use { it.moveToFirst() }

    /** New texts are those past `newest`; the history reads up to it, back to `fromMs`. */
    fun start(newest: Map<SmsStore.Kind, Long>, fromMs: Long) {
        transaction { db ->
            newest.forEach { (kind, id) ->
                val values = ContentValues().apply {
                    put(KIND, kind.name)
                    put(LIVE, id)
                    put(HISTORY, NOTHING_READ)
                    put(HISTORY_END, id)
                }

                db.insertWithOnConflict(REACH, null, values, SQLiteDatabase.CONFLICT_REPLACE)
            }

            val window = ContentValues().apply {
                put("id", 1)
                put(FROM_MS, fromMs)
            }

            db.insertWithOnConflict(WINDOW, null, window, SQLiteDatabase.CONFLICT_REPLACE)
        }
    }

    fun live(kind: SmsStore.Kind): Long = reach(kind, LIVE)

    fun moveLive(kind: SmsStore.Kind, id: Long) {
        move(kind, LIVE, id)
    }

    fun history(kind: SmsStore.Kind): Long = reach(kind, HISTORY)

    fun historyEnd(kind: SmsStore.Kind): Long = reach(kind, HISTORY_END)

    fun moveHistory(kind: SmsStore.Kind, id: Long) {
        move(kind, HISTORY, id)
    }

    fun historyFromMs(): Long =
        readableDatabase.rawQuery("SELECT $FROM_MS FROM $WINDOW", null).use { if (it.moveToFirst()) it.getLong(0) else 0L }

    fun historyDone(): Boolean = SmsStore.Kind.entries.all { history(it) >= historyEnd(it) }

    /** Whether a flagged text with this keyed hash was alerted on in the last day. */
    fun seen(hash: String, nowMs: Long): Boolean =
        readableDatabase.rawQuery(
            "SELECT 1 FROM seen WHERE hash = ? AND at_ms > ?", arrayOf(hash, (nowMs - SEEN_MS).toString()),
        ).use { it.moveToFirst() }

    fun markSeen(hash: String, nowMs: Long) {
        transaction { db ->
            db.delete(SEEN, "at_ms <= ?", arrayOf((nowMs - SEEN_MS).toString()))

            val values = ContentValues().apply {
                put("hash", hash)
                put("at_ms", nowMs)
            }

            db.insertWithOnConflict(SEEN, null, values, SQLiteDatabase.CONFLICT_REPLACE)
        }
    }

    fun waits(): List<AfterWait> =
        readableDatabase.rawQuery("SELECT body FROM waits", null).use { rows ->
            val waits = mutableListOf<AfterWait>()

            while (rows.moveToNext()) {
                waits.add(AfterWait.fromJson(JSONObject(rows.getString(0))))
            }

            waits
        }

    fun keepWait(wait: AfterWait) {
        val values = ContentValues().apply {
            put("id", wait.alert.id)
            put("body", wait.toJson().toString())
        }

        transaction { db -> db.insertWithOnConflict(WAITS, null, values, SQLiteDatabase.CONFLICT_REPLACE) }
    }

    fun dropWait(id: String) {
        transaction { db -> db.delete(WAITS, "id = ?", arrayOf(id)) }
    }

    /** Scanning was turned off, or management removed: nothing is kept. */
    fun forget() {
        close()
        context.deleteDatabase(NAME)
    }

    private fun reach(kind: SmsStore.Kind, column: String): Long =
        readableDatabase.rawQuery("SELECT $column FROM $REACH WHERE $KIND = ?", arrayOf(kind.name)).use {
            if (it.moveToFirst()) it.getLong(0) else NOTHING_READ
        }

    private fun move(kind: SmsStore.Kind, column: String, id: Long) {
        transaction { db -> db.update(REACH, ContentValues().apply { put(column, id) }, "$KIND = ?", arrayOf(kind.name)) }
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
        const val NAME = "text-ledger.db"
        const val VERSION = 3

        /** The version that added the phone filter's windows (internal #535 step 7). */
        const val CONVERSATIONS_VERSION = 2

        /** The version whose waiting windows take later texts, and wait out the hour (design note 11.5, 7e). */
        const val GROWING_VERSION = 3
        const val OUTBOX = "conversation_windows"
        const val SENT = "conversations_sent"
        const val AT_MS = "at_ms"
        const val HASH = "hash"
        const val DUE_MS = "due_ms"
        const val KEPT = "kept"
        const val BODY = "body"
        const val REACH = "reach"
        const val WINDOW = "history_window"
        const val SEEN = "seen"
        const val WAITS = "waits"
        const val KIND = "kind"
        const val LIVE = "live"
        const val HISTORY = "history"
        const val HISTORY_END = "history_end"
        const val FROM_MS = "from_ms"
        const val NOTHING_READ = 0L

        /** Two readings of one text come within minutes of each other; the same words a day later alert again. */
        const val SEEN_MS = 24L * 60L * 60L * 1000L
    }
}
