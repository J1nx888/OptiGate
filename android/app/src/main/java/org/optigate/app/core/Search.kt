package org.optigate.app.core

import org.json.JSONObject

/**
 * A browser whose submitted searches are read (internal #535, design note 11.2,
 * measured on Test-S23 2026-12-04): its package, and the one node that
 * holds a submitted search. Chrome's address bar holds the results page's
 * address once it isn't focused; the Google app's results page shows the
 * query itself. AI Mode's questions are read off its page (design note
 * 11.4): in the Google app while its AI Mode header is there.
 */
enum class Browser(
    val key: String,
    val packageName: String,
    val viewId: String,
    /** The node that marks AI Mode's screen; null where the address shows it. */
    val aiModeViewId: String?,
    private val showsAddress: Boolean,
) {
    CHROME("chrome", "com.android.chrome", "com.android.chrome:id/url_bar", null, true),
    GOOGLE_APP(
        "google_app",
        "com.google.android.googlequicksearchbox",
        "com.google.android.googlequicksearchbox:id/googleapp_srp_search_box_text",
        "com.google.android.googlequicksearchbox:id/googleapp_srp_aim_unified_header_compose",
        false,
    ),
    ;

    /** The search its node shows, read at `nowMs`; null when it shows no search. */
    fun search(shown: String, nowMs: Long): Search? {
        if (showsAddress) {
            return SearchEngines.search(this, shown, nowMs)
        }

        return asked(shown, nowMs)
    }

    /** A question asked here, read at `nowMs`; null for no words. */
    fun asked(question: String, nowMs: Long): Search? {
        val words = question.trim()

        return if (words.isEmpty()) null else Search(this, SearchEngines.GOOGLE, words, nowMs)
    }

    /**
     * Whether AI Mode may be on screen: its header in the Google app, a
     * Google search's address in Chrome (`shown`, null when unread).
     */
    fun mayShowAiMode(shown: String?, aiModeHeader: Boolean): Boolean {
        if (!showsAddress) {
            return aiModeHeader
        }

        return shown != null && SearchEngines.engineShowing(shown) == SearchEngines.GOOGLE
    }

    companion object {
        fun of(key: String): Browser = entries.first { it.key == key }

        fun showing(packageName: String?): Browser? = entries.firstOrNull { it.packageName == packageName }
    }
}

/**
 * One submitted search (internal #535, design note 11.2): the browser it was made
 * in, the search engine, the query, and when it was read. All of a child's
 * searches are one thread, so the searches around a flagged one come from
 * any browser.
 */
data class Search(
    val browser: Browser,
    val engine: String,
    override val text: String,
    override val sentMs: Long,
) : Said {

    override val thread: String
        get() = THREAD

    init {
        require(text.isNotBlank()) { "a search has words" }
        require(ENGINE.matches(engine)) { "a search engine is a short lowercase word" }
        require(sentMs >= 0) { "a search's time is the phone's, in milliseconds" }
    }

    /** The same words searched in the same browser, whatever their case and spacing. */
    override fun identity(): String =
        listOf(THREAD, browser.key, Said.words(text).lowercase()).joinToString(Said.SEPARATOR)

    override fun reader(): String = browser.key

    override fun line(): JSONObject =
        JSONObject()
            .put("text", text.take(TextMessage.MAX_TEXT))
            .put("sent_ms", sentMs)
            .put(BROWSER, browser.key)

    override fun toJson(): JSONObject = line().put(ENGINE_KEY, engine)

    override fun alert(
        id: String,
        categories: List<String>,
        before: List<Said>,
        foundMs: Long,
        setup: Boolean,
        after: List<Said>?,
    ): PhoneAlert {
        require(!setup) { "searches have no history to scan" }

        return PhoneAlert.search(id, this, categories, before, foundMs)
    }

    companion object {
        const val BROWSER = "browser"

        private const val ENGINE_KEY = "engine"

        /** No text's conversation is empty (a text is with someone), so searches never share a thread with texts. */
        private const val THREAD = ""

        private val ENGINE = Regex("[a-z]{1,32}")

        fun fromJson(json: JSONObject): Search =
            Search(
                Browser.of(json.getString(BROWSER)),
                json.getString(ENGINE_KEY),
                json.getString("text"),
                json.getLong("sent_ms"),
            )
    }
}
