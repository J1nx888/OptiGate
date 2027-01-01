package org.optigate.app.spike

import android.accessibilityservice.AccessibilityService
import android.content.Intent
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import org.json.JSONArray
import org.json.JSONObject

/**
 * Measures what an accessibility service can read in the watched chat
 * apps (design note 12.2 #8): how many text nodes a screen has, how many
 * are editable, how many are passwords (never read), and a few short
 * samples. Measured, never shipped.
 */
class SpikeAccessibilityService : AccessibilityService() {

    private val lastLoggedMs = mutableMapOf<String, Long>()

    override fun onServiceConnected() {
        serviceInfo = serviceInfo.apply { packageNames = WatchedApps.PACKAGES.toTypedArray() }

        SpikeLog.of(this).append(SpikeLog.SERVICES, JSONObject().put(EVENT, "accessibility connected"))
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent) {
        val app = event.packageName?.toString() ?: return

        if (!WatchedApps.watched(app) || throttled(app, event.eventTime)) {
            return
        }

        val root = rootInActiveWindow ?: return

        val screen = Screen()

        screen.walk(root, depth = 0)

        SpikeLog.of(this).append(SpikeLog.ACCESSIBILITY, screen.describe(app))
    }

    override fun onInterrupt() = Unit

    override fun onUnbind(intent: Intent?): Boolean {
        SpikeLog.of(this).append(SpikeLog.SERVICES, JSONObject().put(EVENT, "accessibility unbound"))

        return super.onUnbind(intent)
    }

    private fun throttled(app: String, atMs: Long): Boolean {
        val last = lastLoggedMs[app]

        if (last != null && atMs - last < THROTTLE_MS) {
            return true
        }

        lastLoggedMs[app] = atMs

        return false
    }

    /** One walk of a window's nodes. */
    private class Screen {

        private var nodes = 0

        private var textNodes = 0

        private var editable = 0

        private var passwords = 0

        private val samples = mutableListOf<String>()

        fun walk(node: AccessibilityNodeInfo, depth: Int) {
            if (nodes >= MAX_NODES || depth > MAX_DEPTH) {
                return
            }

            nodes++

            when {
                node.isPassword -> passwords++
                !node.text.isNullOrEmpty() -> text(node)
            }

            if (node.isEditable) {
                editable++
            }

            (0 until node.childCount).forEach { index -> node.getChild(index)?.let { walk(it, depth + 1) } }
        }

        private fun text(node: AccessibilityNodeInfo) {
            textNodes++

            if (samples.size < MAX_SAMPLES) {
                samples.add(WatchedApps.sample(node.text))
            }
        }

        fun describe(app: String): JSONObject =
            JSONObject()
                .put("app", app)
                .put("nodes", nodes)
                .put("textNodes", textNodes)
                .put("editable", editable)
                .put("passwords", passwords)
                .put("samples", JSONArray(samples))
    }

    private companion object {
        const val EVENT = "event"
        const val THROTTLE_MS = 5000L
        const val MAX_NODES = 2000
        const val MAX_DEPTH = 40
        const val MAX_SAMPLES = 3
    }
}
