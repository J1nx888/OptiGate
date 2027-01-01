package org.optigate.app.device

import android.content.Context
import android.database.ContentObserver
import android.net.Uri
import android.os.Handler
import android.os.HandlerThread
import android.util.Log
import java.util.UUID
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import org.optigate.app.core.AfterWait
import org.optigate.app.core.ConversationWindow
import org.optigate.app.core.HeardText
import org.optigate.app.core.PhoneAlert
import org.optigate.app.core.Said
import org.optigate.app.core.SignFilter
import org.optigate.app.core.TextCheck
import org.optigate.app.core.TextMessage

/**
 * Checking texts while a parent has scanning on (internal #535, design note
 * 11.1). New rows of the SMS and MMS databases are read as they come, and
 * texts the screen reader heard on Google Messages' screen and in its
 * notifications are handed in, and searches submitted in a browser (11.2);
 * each is judged in memory, and a flagged
 * one's alert goes to the outbox at once, with the 5 texts before it. It goes again with the 2
 * texts after it once they came or the hour is up. The 60-day history runs
 * at any time, once the abuse model is ready, a slice at a time. A text
 * read twice alerts once. The models open only for a round with something
 * to judge. Rounds run on their own thread, one at a time.
 *
 * A new text the phone filter trips on (internal #535 step 7, design note 11.5)
 * puts its conversation's last 20 texts in the ledger for the next
 * check-in, at most once an hour per conversation: one that trips again
 * sooner waits for the hour. A waiting window takes its conversation's
 * later texts. The 60-day history never makes one.
 */
class TextWatch(
    private val context: Context,
    private val store: SmsStore,
    private val ledger: TextLedger,
    private val outbox: (PhoneAlert) -> Unit,
    private val judges: () -> MessageJudge?,
    private val abuseReady: () -> Boolean,
    private val hash: (String) -> String,
    private val unlocked: () -> Boolean,
    private val alerted: () -> Unit,
    private val clock: () -> Long,
    /** Words handed to the judge, for their readers' counts (design note 11.3). */
    private val counted: (List<Said>) -> Unit,
) {

    private val work: ExecutorService = Executors.newSingleThreadExecutor()

    private val handler: Handler by lazy { Handler(HandlerThread(THREAD).apply { start() }.looper) }

    private var observer: ContentObserver? = null

    /** False once scanning is off: a round still queued then must not make a new ledger. */
    @Volatile
    private var watching = false

    /** One round for a burst of database changes. */
    private val round = Runnable { look() }

    /** Watching again if something stopped it, and a round now; false while the phone is still locked. */
    fun keep(): Boolean {
        if (!unlocked()) {
            return false
        }

        watching = true
        observe()
        look()

        return true
    }

    /**
     * Scanning is off: nothing watches, and the ledger is deleted now, once
     * the phone can reach it; before the access goes, since taking it away
     * ends the app's process.
     */
    @Synchronized
    fun stop() {
        watching = false
        observer?.let { context.contentResolver.unregisterContentObserver(it) }
        observer = null
        handler.removeCallbacks(round)

        if (unlocked()) {
            ledger.forget()
        }
    }

    /** New database rows, waits whose hour is up, and a slice of the history. */
    fun look(done: () -> Unit = {}) {
        work.execute {
            try {
                if (watching && unlocked()) {
                    readDatabases()
                }
            } catch (failure: RuntimeException) {
                Log.w(TAG, "safety scanning: checking texts failed", failure)
            } finally {
                done()
            }
        }
    }

    /** An SMS arrived: its row is read once the messages app wrote it. */
    fun arrived() {
        ARRIVAL_LOOKS_MS.forEach { handler.postDelayed({ look() }, it) }
    }

    /** Texts the screen reader heard on Google Messages' screen or in its notifications, and searches it read. */
    fun heard(texts: List<HeardText>) {
        if (texts.isEmpty()) {
            return
        }

        work.execute {
            try {
                if (watching && unlocked()) {
                    judge { check ->
                        texts.forEach { heard -> hear(check, heard.message) { heard.before } }
                        counted(texts.map { it.message })
                        false
                    }
                }
            } catch (failure: RuntimeException) {
                Log.w(TAG, "safety scanning: checking a text on screen failed", failure)
            }
        }
    }

    private fun readDatabases() {
        if (!ledger.started()) {
            ledger.start(SmsStore.Kind.entries.associateWith { store.newest(it) }, clock() - HISTORY_MS)
        }

        if (flushWaits()) {
            alerted()
        }

        val fresh = SmsStore.Kind.entries.any { store.after(it, ledger.live(it), 1).isNotEmpty() }
        val history = abuseReady() && !ledger.historyDone()

        if (!fresh && !history) {
            return
        }

        val more = judge { check ->
            SmsStore.Kind.entries.forEach { readNew(check, it) }
            historySlice(check)
        }

        if (more && watching) {
            look()
        }
    }

    /** Runs `work` with a judge, and sends a check-in if it alerted; false without the word list. */
    private fun judge(task: (Judged) -> Boolean): Boolean {
        val opened = judges() ?: return false

        return opened.use {
            val judged = Judged(TextCheck(it.judge) { UUID.randomUUID().toString() }, it.complete, it.signs)
            val more = task(judged)

            if (judged.alerted) {
                alerted()
            }

            more
        }
    }

    private fun readNew(check: Judged, kind: SmsStore.Kind) {
        while (watching) {
            val rows = store.after(kind, ledger.live(kind), BATCH)

            rows.forEach { row ->
                hear(check, row.message) { store.before(row, ConversationWindow.MOST_BEFORE) }
                ledger.moveLive(kind, row.id)
            }

            counted(rows.map { it.message })

            if (rows.size < BATCH) {
                return
            }
        }
    }

    /**
     * A text from any reading, or a search: heard by the alerts waiting for
     * those after, then judged unless alerted on already, and by the phone
     * filter. `before` is read once, for the filter and a flagged one.
     */
    private fun hear(check: Judged, message: Said, read: () -> List<Said>) {
        val nowMs = clock()
        val earlier = lazy(read)
        val before = { earlier.value }

        ledger.waits().forEach { wait ->
            val next = wait.heard(message)

            if (next !== wait) {
                keepOrSend(next, nowMs)
            }
        }

        window(check.signs, message, before, nowMs)

        val key = hash(message.identity())

        if (ledger.seen(key, nowMs)) {
            return
        }

        val alert = check.text.alert(message, before, nowMs) ?: return

        ledger.markSeen(key, nowMs)
        outbox(alert)
        ledger.keepWait(AfterWait.of(alert, message, nowMs))
        check.alerted = true
    }

    /**
     * A text of a conversation whose window waits joins it. One that trips
     * the filter otherwise puts its conversation in a window, which may go
     * an hour after the conversation's last one could.
     */
    private fun window(signs: SignFilter?, message: Said, before: () -> List<Said>, nowMs: Long) {
        if (signs == null || message !is TextMessage) {
            return
        }

        val risks = signs.risks(message, before())
        val key = hash(listOf(CONVERSATION, message.conversation).joinToString(Said.SEPARATOR))
        val waiting = ledger.waitingWindow(key)

        if (waiting != null) {
            val grown = waiting.heard(message, risks)

            if (grown !== waiting) {
                ledger.updateWindow(grown)
            }

            return
        }

        if (risks.isEmpty()) {
            return
        }

        val dueMs = ledger.windowedAt(key)?.let { maxOf(nowMs, it + ConversationWindow.EVERY_MS) } ?: nowMs

        ledger.keepWindow(key, ConversationWindow(UUID.randomUUID().toString(), message, before(), risks), nowMs, dueMs)
    }

    /** The windows waiting for the box, each as its request body; none before the first unlock. */
    fun windows(): List<ConversationWindow.Waiting> =
        if (watching && unlocked()) ledger.windows(clock(), ConversationWindow.KEPT_MS) else emptyList()

    /** The box holds it, or can never take it. */
    fun windowSent(id: String) {
        if (unlocked()) {
            ledger.dropWindow(id)
        }
    }

    /** True when one went again with its texts after. */
    private fun flushWaits(): Boolean {
        val nowMs = clock()
        val done = ledger.waits().filter { it.done(nowMs) }

        done.forEach { keepOrSend(it, nowMs) }

        return done.isNotEmpty()
    }

    private fun keepOrSend(wait: AfterWait, nowMs: Long) {
        if (!wait.done(nowMs)) {
            ledger.keepWait(wait)
            return
        }

        outbox(wait.complete())
        ledger.dropWait(wait.alert.id)
    }

    /** One slice of the 60-day history, with the abuse model only; true while more is left. */
    private fun historySlice(check: Judged): Boolean {
        if (!check.complete || ledger.historyDone()) {
            return false
        }

        val fromMs = ledger.historyFromMs()
        var left = HISTORY_SLICE

        for (kind in SmsStore.Kind.entries) {
            val end = ledger.historyEnd(kind)

            if (left <= 0 || !watching) {
                break
            }

            if (ledger.history(kind) >= end) {
                continue
            }

            val rows = store.after(kind, ledger.history(kind), left, end, fromMs)

            rows.forEach { row -> checkPast(check, row) }

            if (rows.size < left) {
                ledger.moveHistory(kind, end)
            }

            left -= rows.size
        }

        return !ledger.historyDone()
    }

    /** A text from the history comes with the texts after it already: its alert goes once. */
    private fun checkPast(check: Judged, row: SmsStore.Stored) {
        val nowMs = clock()
        val key = hash(row.message.identity())

        if (!ledger.seen(key, nowMs)) {
            val before = { store.before(row, PhoneAlert.MOST_BEFORE) }
            val after = { store.following(row, AfterWait.MOST) }

            check.text.alert(row.message, before, nowMs, setup = true, after = after)?.let { alert ->
                ledger.markSeen(key, nowMs)
                outbox(alert)
                check.alerted = true
            }
        }

        ledger.moveHistory(row.kind, row.id)
    }

    @Synchronized
    private fun observe() {
        if (observer != null) {
            return
        }

        val watchingTexts = object : ContentObserver(handler) {
            override fun onChange(selfChange: Boolean, uri: Uri?) {
                handler.removeCallbacks(round)
                handler.postDelayed(round, QUIET_MS)
            }
        }

        try {
            context.contentResolver.registerContentObserver(TEXTS, true, watchingTexts)
            observer = watchingTexts
        } catch (failure: SecurityException) {
            Log.w(TAG, "safety scanning: can't watch the SMS database yet", failure)
        }
    }

    /** One round's judge and phone filter, and whether it alerted. */
    private class Judged(val text: TextCheck, val complete: Boolean, val signs: SignFilter?) {
        var alerted = false
    }

    private companion object {
        const val TAG = "OptiGate"
        const val THREAD = "safety-text-observer"

        /** Keeps a conversation's keyed hash apart from a text's. */
        const val CONVERSATION = "conversation"
        const val BATCH = 100
        const val HISTORY_SLICE = 200
        const val QUIET_MS = 1_500L
        const val HISTORY_MS = 60L * 24L * 60L * 60L * 1000L

        /** The messages app writes a received SMS's row soon after it arrives, but not at once. */
        val ARRIVAL_LOOKS_MS = listOf(3_000L, 30_000L)

        val TEXTS: Uri = Uri.parse("content://mms-sms/")
    }
}
