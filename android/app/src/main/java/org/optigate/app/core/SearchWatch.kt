package org.optigate.app.core

/**
 * Which searches a browser's screen shows are new (internal #535, design note
 * 11.2). A results page is read again and again while it is open, and once
 * more when its tab comes back; each search is handed on once, with the
 * child's searches before it. Those are kept in memory only, the last 5 for
 * an hour at most, and leave the phone only in a flagged search's alert.
 */
class SearchWatch {

    private val shown = mutableMapOf<Browser, String>()

    private var recent: List<Search> = emptyList()

    /** The search with those before it, oldest first; null for one already handed on. */
    fun read(search: Search, nowMs: Long): HeardText? {
        if (shown[search.browser] == search.identity()) {
            return null
        }

        shown[search.browser] = search.identity()

        val kept = recent.filter { nowMs - it.sentMs < KEEP_MS }

        if (kept.any { it.identity() == search.identity() }) {
            recent = kept
            return null
        }

        recent = (kept + search).takeLast(PhoneAlert.MOST_BEFORE)

        return HeardText(search, kept.takeLast(PhoneAlert.MOST_BEFORE))
    }

    private companion object {
        /** The searches before a flagged one are those of the last hour (design note 11.2). */
        const val KEEP_MS = 60L * 60L * 1000L
    }
}
