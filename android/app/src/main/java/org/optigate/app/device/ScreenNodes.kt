package org.optigate.app.device

import android.graphics.Rect
import android.view.accessibility.AccessibilityNodeInfo
import org.optigate.app.core.ScreenNode
import org.optigate.app.core.ViewTag

/**
 * A screen's nodes as the accessibility service reads them (internal #535):
 * each node's view id, text and place, and the view tags of the nodes it
 * sits inside. An editable or password node's text is never read; a deep
 * or crowded screen is cut off.
 */
object ScreenNodes {

    private const val MOST_NODES = 500
    private const val MOST_DEPTH = 40

    fun of(root: AccessibilityNodeInfo): List<ScreenNode> {
        val nodes = mutableListOf<ScreenNode>()

        walk(root, 0, emptySet(), nodes)

        return nodes
    }

    private fun walk(node: AccessibilityNodeInfo, depth: Int, within: Set<String>, nodes: MutableList<ScreenNode>) {
        if (nodes.size >= MOST_NODES || depth > MOST_DEPTH) {
            return
        }

        val read = node(node, within)

        nodes.add(read)

        val inside = if (read.viewId.isEmpty()) within else within + ViewTag.of(read.viewId)

        for (index in 0 until node.childCount) {
            node.getChild(index)?.let { walk(it, depth + 1, inside, nodes) }
        }
    }

    private fun node(node: AccessibilityNodeInfo, within: Set<String>): ScreenNode {
        val bounds = Rect().also { node.getBoundsInScreen(it) }
        val hidden = node.isEditable || node.isPassword
        val text = if (hidden) "" else node.text?.toString().orEmpty()

        return ScreenNode(
            node.viewIdResourceName.orEmpty(),
            text,
            bounds.left,
            bounds.right,
            bounds.top,
            node.isEditable,
            within,
        )
    }
}
