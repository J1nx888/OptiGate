package org.optigate.app

import android.accessibilityservice.AccessibilityService
import android.app.Notification
import android.os.Handler
import android.os.Looper
import android.view.accessibility.AccessibilityEvent
import org.optigate.app.core.Browser
import org.optigate.app.core.MessagesScreen
import org.optigate.app.core.SearchWatch
import org.optigate.app.core.ThreadWatch
import org.optigate.app.device.AiModeNode
import org.optigate.app.device.BrowserNode
import org.optigate.app.device.MessagesNotification
import org.optigate.app.device.ScreenNodes

/**
 * Reads the open conversation off Google Messages' screen (internal #535, design
 * note 11.1): RCS texts, which aren't in the SMS database, and what the
 * child sends; and Google Messages' conversation notifications, for an RCS
 * text that arrives while the screen is off or another app is open. Reads
 * the searches submitted in Chrome and the Google app too (design note
 * 11.2), and the questions sent in their AI Mode (11.4). Its configuration
 * lets Android hand it those apps' events only; typing boxes and password
 * fields are never read, so a text counts once it was sent and a search once
 * it was submitted. A burst of changes in Google
 * Messages is read once it settles; a browser's page may never settle, so
 * it is read a second after its changes begin, and again after the next.
 */
class TextScreenService : AccessibilityService() {

    private val watch = ThreadWatch()

    private val searches = SearchWatch()

    private val main = Handler(Looper.getMainLooper())

    private val read = Runnable { readScreen() }

    private val readSearch = Runnable { readSearch() }

    override fun onAccessibilityEvent(event: AccessibilityEvent) {
        val app = event.packageName?.toString()

        if (Browser.showing(app) != null) {
            if (!main.hasCallbacks(readSearch)) {
                main.postDelayed(readSearch, QUIET_MS)
            }

            return
        }

        if (app != MessagesScreen.PACKAGE) {
            return
        }

        if (event.eventType == AccessibilityEvent.TYPE_NOTIFICATION_STATE_CHANGED) {
            notified(event)
            return
        }

        main.removeCallbacks(read)
        main.postDelayed(read, QUIET_MS)
    }

    override fun onInterrupt() = Unit

    override fun onDestroy() {
        main.removeCallbacks(read)
        main.removeCallbacks(readSearch)
        super.onDestroy()
    }

    private fun notified(event: AccessibilityEvent) {
        val notification = event.parcelableData as? Notification ?: return
        val heard = MessagesNotification.of(notification)?.newest() ?: return

        (application as OptiGateApp).phone.textsHeard(listOf(heard))
    }

    private fun readScreen() {
        val root = rootInActiveWindow ?: return

        if (root.packageName?.toString() != MessagesScreen.PACKAGE) {
            return
        }

        val thread = MessagesScreen(resources.displayMetrics.widthPixels).thread(ScreenNodes.of(root)) ?: return

        (application as OptiGateApp).phone.textsHeard(watch.read(thread, System.currentTimeMillis()))
    }

    /** AI Mode's newest question first (design note 11.4), then the search node. */
    private fun readSearch() {
        val root = rootInActiveWindow ?: return
        val browser = Browser.showing(root.packageName?.toString()) ?: return
        val shown = BrowserNode.shown(root, browser)
        val nowMs = System.currentTimeMillis()
        val asked = AiModeNode(root, browser).newest(shown)?.let { browser.asked(it, nowMs) }
        val search = asked ?: shown?.let { browser.search(it, nowMs) } ?: return
        val heard = searches.read(search, nowMs) ?: return

        (application as OptiGateApp).phone.textsHeard(listOf(heard))
    }

    private companion object {
        const val QUIET_MS = 1_000L
    }
}
