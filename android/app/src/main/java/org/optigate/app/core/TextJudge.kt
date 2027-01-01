package org.optigate.app.core

/**
 * What one text is flagged for (internal #534 slice 3c, internal #535): the word list,
 * and the abuse model, when there is one, on what is left without the
 * swearing, which would otherwise only echo it. `off`: the categories a
 * parent doesn't want raised. Words in pictures and text messages are
 * judged alike.
 */
class TextJudge(private val list: WordList, private val abuse: ((String) -> Float)?, private val off: Set<String>) {

    fun categories(text: String): Set<String> {
        val match = list.match(text)
        val abusive = match.clean.any { it.isLetter() } && abuse != null && abuse.invoke(match.clean) >= ABUSE

        return (if (abusive) match.categories + SafetyCategory.BULLYING else match.categories) - off
    }

    companion object {
        /** Measured 2026-11-30 (design note 13, 3c): 0.7% of 4,518 real texts, and "you should just die" scores 0.947. */
        const val ABUSE = 0.9f
    }
}
