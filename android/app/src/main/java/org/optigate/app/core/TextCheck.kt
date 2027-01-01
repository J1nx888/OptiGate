package org.optigate.app.core

/**
 * Judges one text or search (internal #535, design notes 11.1 and 11.2) and, when
 * it is flagged, makes its alert: the most serious category first, with the
 * words before it in its thread, read only then, and those after it when
 * they are already known (the 60-day history reads them straight away).
 */
class TextCheck(private val judge: TextJudge, private val newId: () -> String) {

    /** Null for words nothing was found in. */
    fun alert(
        message: Said,
        before: () -> List<Said>,
        nowMs: Long,
        setup: Boolean = false,
        after: (() -> List<Said>)? = null,
    ): PhoneAlert? {
        val categories = judge.categories(message.text)

        if (categories.isEmpty()) {
            return null
        }

        return message.alert(newId(), SafetyCategory.sorted(categories), before(), nowMs, setup, after?.invoke())
    }
}
