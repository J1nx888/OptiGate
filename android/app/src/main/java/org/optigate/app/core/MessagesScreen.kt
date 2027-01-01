package org.optigate.app.core

/**
 * One node of a screen as the accessibility service read it: its view id,
 * its text, where it is, and the view ids of the nodes it sits inside.
 */
class ScreenNode(
    val viewId: String,
    val text: String,
    val left: Int,
    val right: Int,
    val top: Int,
    val editable: Boolean,
    val within: Set<String> = emptySet(),
)

/**
 * A view id as a screen names it (internal #535): a classic view's comes with
 * its app, "app:id/name"; a Compose screen's test tag comes alone, "name".
 */
object ViewTag {

    private const val ID_MARK = ":id/"

    fun of(viewId: String): String = viewId.substringAfter(ID_MARK)
}

/** A text bubble of an open conversation, top to bottom. */
class Bubble(val direction: Direction, val text: String)

/** An open conversation as its screen shows it: who with, and its bubbles, oldest at the top. */
class OpenThread(val party: String, val bubbles: List<Bubble>)

/**
 * Reads an open conversation off Google Messages' screen (internal #535, design
 * note 11.1): the first text in its title row is who it is with, and a
 * bubble is received when it sits on the left half, sent when on the
 * right. The day and time dividers between bubbles are left out, and the
 * typing box is never read. Null for any other screen.
 */
class MessagesScreen(private val widthPx: Int) {

    init {
        require(widthPx > 0) { "a screen has a width" }
    }

    fun thread(nodes: List<ScreenNode>): OpenThread? {
        val title = nodes.firstOrNull { TITLE_ROW in it.within && it.text.isNotBlank() } ?: return null

        val bubbles = nodes
            .filter { isBubble(it) }
            .sortedBy { it.top }
            .map { Bubble(side(it), it.text) }

        return OpenThread(title.text, bubbles)
    }

    private fun isBubble(node: ScreenNode): Boolean =
        ViewTag.of(node.viewId) == BUBBLE && DIVIDER !in node.within && !node.editable && node.text.isNotBlank()

    private fun side(node: ScreenNode): Direction =
        if ((node.left + node.right) / HALVES < widthPx / HALVES) Direction.IN else Direction.OUT

    companion object {
        const val PACKAGE = "com.google.android.apps.messaging"

        /**
         * Google Messages' own view tags, as its Compose screens name them
         * (read on Test-S23, Messages 2026-11-13, design note 12.5).
         */
        const val TITLE_ROW = "top_app_bar_title_row"
        const val BUBBLE = "message_text"
        const val DIVIDER = "text_separator"

        private const val HALVES = 2
    }
}

/**
 * Which bubbles of an open conversation are new (internal #535): those that
 * appear below every bubble already seen. Opening a conversation only
 * notes what it shows; scrolling up shows older bubbles above, never new
 * ones. A new bubble comes with the bubbles above it as its texts before.
 * Times are when the screen was read: the screen shows none per text.
 */
class ThreadWatch {

    private var party: String? = null

    private var seen: List<String> = emptyList()

    fun read(thread: OpenThread, nowMs: Long): List<HeardText> {
        val keys = keys(thread.bubbles)

        if (thread.party != party) {
            party = thread.party
            seen = keys
            return emptyList()
        }

        val lastSeen = keys.indexOfLast { it in seen }

        seen = (seen + keys).distinct()

        if (lastSeen < 0) {
            return emptyList()
        }

        val messages = thread.bubbles.mapIndexed { index, bubble ->
            TextMessage(MessageSource.SCREEN, bubble.direction, thread.party, bubble.text, nowMs + index)
        }

        return (lastSeen + 1 until messages.size).map { index ->
            HeardText(messages[index], messages.subList(maxOf(0, index - PhoneAlert.MOST_BEFORE), index))
        }
    }

    /** A bubble's key counts the same words sent the same way before it: "ok" twice is two bubbles. */
    private fun keys(bubbles: List<Bubble>): List<String> {
        val counts = mutableMapOf<String, Int>()

        return bubbles.map { bubble ->
            val words = "${bubble.direction.key}$SEPARATOR${bubble.text}"
            val count = counts.getOrDefault(words, 0)

            counts[words] = count + 1
            "$words$SEPARATOR$count"
        }
    }

    private companion object {
        const val SEPARATOR = "\n"
    }
}
