package org.optigate.app.core

/** What safety scanning flags (internal #534 step 3), as the box names it (dashboard/services/safety_categories.py). */
object SafetyCategory {
    const val NUDITY = "nudity"
    const val SEXUAL_TALK = "sexual_talk"
    const val GROOMING = "grooming"
    const val BULLYING = "bullying"
    const val PROFANITY = "profanity"

    /** The most serious first. */
    val ORDER = listOf("self_harm", NUDITY, SEXUAL_TALK, GROOMING, "violence", BULLYING, "weapons", "drugs", PROFANITY)

    /** What words can be flagged for, and a picture sent with: never nudity. */
    val OF_WORDS = ORDER.toSet() - NUDITY

    /** What the box judges a whole conversation for (internal #535 step 7). */
    val CONVERSATIONS = setOf(GROOMING, BULLYING)

    /** The most serious of some, at least one. */
    fun sorted(categories: Set<String>): List<String> {
        require(categories.isNotEmpty() && categories.all { it in ORDER }) { "categories the box knows" }

        return ORDER.filter { it in categories }
    }
}
