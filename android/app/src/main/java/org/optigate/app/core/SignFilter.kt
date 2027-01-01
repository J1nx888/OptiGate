package org.optigate.app.core

/**
 * The phone's filter (internal #535 step 7, design note 11.5): which families of
 * warning signs a text is near enough to trip, so that only its
 * conversation goes to the box to be judged. The text is compared alone
 * and joined with the 2 texts before it, since a sign can be spread over a
 * few texts. Someone who isn't in the phone's contacts trips it at a lower
 * bar. `off`: the categories a parent doesn't want raised. Searches never
 * trip it.
 */
class SignFilter(
    private val signs: WarningSigns,
    private val embedding: (String) -> FloatArray,
    private val off: Set<String>,
) {

    /** `before`: the texts before it in its conversation, oldest first. */
    fun risks(said: Said, before: List<Said> = emptyList()): Set<String> {
        if (said !is TextMessage || said.text.none { it.isLetter() }) {
            return emptySet()
        }

        val bar = if (said.fromContact) CONTACT_BAR else STRANGER_BAR
        val alone = signs.closeness(embedding(said.text))
        val recent = before.filterIsInstance<TextMessage>().takeLast(JOINED - 1)

        val joined = if (recent.isEmpty()) {
            alone
        } else {
            signs.closeness(embedding((recent + said).joinToString(LINE_BREAK) { it.text }))
        }

        return alone.keys.filter { maxOf(alone.getValue(it), joined[it] ?: 0f) >= bar }.toSet() - off
    }

    companion object {
        /** Measured 2026-12-05 on 26,517 harmless texts (design note 11.5): 0.12% of texts trip it. */
        const val CONTACT_BAR = 0.75f

        /** 2.7% of the same texts: more is sent about someone the child hasn't saved. */
        const val STRANGER_BAR = 0.70f

        /** The text and the 2 before it (measured 2026-12-06, design note 11.5). */
        const val JOINED = 3

        private const val LINE_BREAK = "\n"
    }
}
