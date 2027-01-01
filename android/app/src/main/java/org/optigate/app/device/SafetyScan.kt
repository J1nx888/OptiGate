package org.optigate.app.device

import org.json.JSONObject
import org.optigate.app.core.HeardText
import org.optigate.app.core.ModelState
import org.optigate.app.core.PhoneAlert
import org.optigate.app.core.PhotoUploader
import org.optigate.app.core.SafetyReport
import org.optigate.app.core.WindowSender

/**
 * Safety scanning on the phone (internal #534, the internal design notes):
 * the media access follows the switch last heard from the box, applied
 * again at every start and check-in so a change made around it is undone,
 * and every check-in says how scanning stands. A new switch is reported at
 * once (`changed`), so the device page shows within seconds whether the
 * grant worked. While it is on, new photos and videos are found and kept
 * in the ledger (`watch`), and the models are checked and the box's
 * downloaded (`models`); off deletes the ledger. Alerts go with a check-in,
 * and after them the flagged photos that may be sent (`photos`). The same
 * switch checks texts (internal #535): the SMS access and the two Google
 * Messages readers follow it (`textAccess`), and `texts` reads them.
 */
class SafetyScan(
    private val store: SafetyStore,
    private val access: MediaAccess,
    private val watch: MediaWatch,
    private val textAccess: TextAccess,
    private val texts: TextWatch,
    private val reads: ReadCountStore,
    private val models: SafetyModels,
    private val photos: PhotoUploader,
    private val readsWords: () -> Boolean,
    private val changed: () -> Unit,
    private val isUnlocked: () -> Boolean,
) {

    /**
     * `scanning`: the switch the box sent; `off`: what it must not flag. A
     * new switch clears the read counts first: turning off ends the process.
     */
    fun check(scanning: Boolean, off: Set<String>) {
        val fresh = scanning != store.scanning()

        if (fresh) {
            reads.clear()
        }

        store.save(scanning, off)
        apply()

        if (fresh) {
            if (scanning) watch.start()
            changed()
        }
    }

    /**
     * Off deletes the ledgers before it takes the access away: Android ends
     * the app's process the moment it does, and a ledger left by an off
     * cut short is deleted at the next start, as is an access still held.
     */
    fun apply() {
        if (store.scanning()) {
            access.allow()
            textAccess.allow()
            textAccess.keepServices()
            watch.keep()
            texts.keep()
            models.keep()
        } else {
            models.stop()
            photos.stop()
            watch.stop()
            texts.stop()
            textAccess.dropServices()
            access.deny()
            textAccess.deny()
        }
    }

    /** The phone was unlocked after a restart: a full look, or the ledgers left from before an off are deleted. */
    fun unlocked() {
        if (store.scanning()) {
            watch.start()
            texts.keep()
        } else {
            watch.stop()
            texts.stop()
        }
    }

    /** Texts the screen reader heard on Google Messages' screen or in its notifications, and searches it read. */
    fun heard(heard: List<HeardText>) {
        if (store.scanning()) {
            texts.heard(heard)
        }
    }

    /** An SMS arrived. */
    fun arrived() {
        if (store.scanning()) {
            texts.arrived()
        }
    }

    fun mediaChanged(done: () -> Unit) {
        if (!store.scanning()) {
            done()
            return
        }

        watch.look(full = false) {
            done()
            watch.scheduleTrigger()
        }
    }

    /** Also puts back a Google Messages reader the child switched off, and reads the texts again. */
    fun sweep(done: () -> Unit) {
        if (store.scanning()) {
            textAccess.keepServices()
            texts.keep()
        }

        if (!store.scanning() || !watch.keep()) {
            done()
            return
        }

        watch.look(full = true, done)
    }

    /**
     * The alerts waiting on the phone, to the box (slice 2e): `post` sends a
     * batch, as many as one request may hold, and answers the box's reply.
     * Those the box holds leave the outbox, and the next batch follows; the
     * rest wait for the next check-in.
     */
    fun sendAlerts(post: (ByteArray) -> JSONObject?) {
        if (!store.scanning()) {
            return
        }

        while (true) {
            val batch = PhoneAlert.fitting(watch.pendingAlerts())

            if (batch.isEmpty()) {
                break
            }

            val received = PhoneAlert.received(post(PhoneAlert.body(batch)) ?: return)

            watch.alertsSent(received)

            if (batch.any { it.id !in received }) {
                break
            }
        }

        photos.keep()
    }

    /**
     * The conversations the phone filter tripped on, to the box to be judged
     * (internal #535 step 7): `post` sends one and answers the box's reply.
     */
    fun sendConversations(post: (ByteArray) -> JSONObject?) {
        if (store.scanning()) {
            WindowSender(texts::windows, post, texts::windowSent, reads::windowSent).send()
        }
    }

    /**
     * For the heartbeat: off, or how the access stands, what waits, how each
     * model stands, and what was read. Null before the first unlock after a
     * restart, when Android keeps photos and texts shut: nothing can be
     * checked, so the heartbeat says nothing and the box changes nothing (a
     * failed read used to drop every check-in, and a guess would end a real
     * alert).
     */
    fun report(): SafetyReport? {
        if (!store.scanning()) {
            return SafetyReport.OFF
        }
        if (!isUnlocked()) {
            return null
        }

        val states = models.states()
        val reading = ModelState.reading(PictureReader.MODELS, states, readsWords())

        return SafetyReport.of(
            access.state(),
            watch.backlog(),
            states + reading,
            SafetyScanner.MODELS + reading.model,
            textAccess.state(),
            reads.counts(),
        )
    }

    /** Management is removed: nothing found is kept; the access goes with the removal (GrantRelease). */
    fun lift() {
        photos.stop()
        watch.stop()
        texts.stop()
        textAccess.dropServices()
        models.clear()
        reads.clear()
        store.clear()
    }
}
