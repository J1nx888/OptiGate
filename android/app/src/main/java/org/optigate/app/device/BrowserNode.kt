package org.optigate.app.device

import android.view.accessibility.AccessibilityNodeInfo
import org.optigate.app.core.Browser

/**
 * What a browser's search node shows (internal #535, design note 11.2): only that
 * node, found by its view id, never the page. While it is focused it holds
 * what is still being typed, so it isn't read then; a password never is.
 */
object BrowserNode {

    fun shown(root: AccessibilityNodeInfo, browser: Browser): String? {
        val node = root.findAccessibilityNodeInfosByViewId(browser.viewId).firstOrNull() ?: return null

        if (node.isFocused || node.isPassword) {
            return null
        }

        return node.text?.toString()
    }
}
