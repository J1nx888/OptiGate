package org.optigate.app.core

/**
 * The label AI Mode puts before each reply (internal #535, design note 11.4),
 * naming the question it answers. Only a sent question has one; the label
 * is English, so another language's isn't read.
 */
object AiModeReply {

    private const val LABEL = "AI Mode reply for "

    /** The question a node's text names; null for any other text. */
    fun question(text: String): String? {
        if (!text.startsWith(LABEL)) {
            return null
        }

        return text.removePrefix(LABEL).trim().ifEmpty { null }
    }
}
