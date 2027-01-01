package org.optigate.app.device

import android.view.accessibility.AccessibilityNodeInfo
import org.optigate.app.core.AiModeReply
import org.optigate.app.core.Browser

/**
 * The newest question on a browser's AI Mode screen (internal #535, design note
 * 11.4). Only an AI Mode screen is walked: from the page's end, last child
 * first, to the first reply's label, and only so far. An editable or
 * password node is never read, nor anything inside it; nothing but the
 * question is kept.
 */
class AiModeNode(private val root: AccessibilityNodeInfo, private val browser: Browser) {

    private var walked = 0

    /** `shown`: what the browser's search node shows, null when unread. */
    fun newest(shown: String?): String? {
        val header = browser.aiModeViewId?.let { root.findAccessibilityNodeInfosByViewId(it).isNotEmpty() } ?: false

        if (!browser.mayShowAiMode(shown, header)) {
            return null
        }

        return lastQuestion(root, 0)
    }

    private fun lastQuestion(node: AccessibilityNodeInfo, depth: Int): String? {
        if (walked >= MOST_NODES || depth > MOST_DEPTH || node.isEditable || node.isPassword) {
            return null
        }

        walked++

        for (index in node.childCount - 1 downTo 0) {
            val question = node.getChild(index)?.let { lastQuestion(it, depth + 1) }

            if (question != null) {
                return question
            }
        }

        return node.text?.toString()?.let { AiModeReply.question(it) }
    }

    private companion object {
        const val MOST_NODES = 2_000
        const val MOST_DEPTH = 60
    }
}
