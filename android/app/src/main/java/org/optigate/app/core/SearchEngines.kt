package org.optigate.app.core

import java.net.URLDecoder
import java.nio.charset.StandardCharsets

/** Where one search engine shows its results: its hosts, their paths, and the parameter holding the query. */
class SearchEngine(val key: String, private val host: Regex, private val paths: Set<String>, val parameter: String) {

    fun results(address: ShownAddress): Boolean = host.matches(address.host) && address.path in paths
}

/**
 * An address as a browser's address bar shows it (internal #535): its scheme
 * often left out, and its query partly unescaped (a quote mark, not %22), so
 * it is split by hand rather than parsed as a strict URI.
 */
class ShownAddress private constructor(val host: String, val path: String, val query: String) {

    companion object {
        private val SCHEME = Regex("^[A-Za-z][A-Za-z0-9+.-]*://")
        private const val QUERY = '?'
        private const val FRAGMENT = '#'
        private const val PATH = '/'
        private const val USER = '@'
        private const val PORT = ':'
        private const val ROOT = "/"

        /** Null for one with no host. */
        fun of(shown: String): ShownAddress? {
            val address = shown.trim().replaceFirst(SCHEME, "").substringBefore(FRAGMENT)
            val place = address.substringBefore(QUERY)
            val host = place.substringBefore(PATH).substringAfterLast(USER).substringBefore(PORT).lowercase()

            if (host.isEmpty()) {
                return null
            }

            val path = if (place.contains(PATH)) PATH + place.substringAfter(PATH) else ROOT

            return ShownAddress(host, path, address.substringAfter(QUERY, ""))
        }
    }
}

/**
 * The search engines whose results addresses count as a search (design note
 * 11.2), and the query read out of such an address. Any other address,
 * typed or visited, is no search: the sites visited are the box's job.
 */
object SearchEngines {

    const val GOOGLE = "google"

    private const val PAIRS = '&'
    private const val NAME_AND_VALUE = '='

    private val ENGINES = listOf(
        SearchEngine(GOOGLE, Regex("(www\\.)?google(\\.[a-z]{2,3}){1,2}"), setOf("/search"), "q"),
        SearchEngine("bing", Regex("(www\\.)?bing\\.com"), setOf("/search"), "q"),
        SearchEngine("duckduckgo", Regex("(www\\.|html\\.)?duckduckgo\\.com"), setOf("/", "/html"), "q"),
        SearchEngine("yahoo", Regex("([a-z]{2}\\.)?search\\.yahoo\\.com"), setOf("/search"), "p"),
        SearchEngine("ecosia", Regex("(www\\.)?ecosia\\.org"), setOf("/search"), "q"),
        SearchEngine("brave", Regex("search\\.brave\\.com"), setOf("/search"), "q"),
    )

    /** The search an address bar shows, read at `nowMs`; null for an address that isn't a results page. */
    fun search(browser: Browser, shown: String, nowMs: Long): Search? {
        val address = ShownAddress.of(shown) ?: return null
        val engine = engineOf(address) ?: return null
        val query = parameters(address.query)[engine.parameter]?.trim().orEmpty()

        return if (query.isEmpty()) null else Search(browser, engine.key, query, nowMs)
    }

    /** The engine whose results page an address bar shows; null for any other address. */
    fun engineShowing(shown: String): String? = ShownAddress.of(shown)?.let { engineOf(it)?.key }

    private fun engineOf(address: ShownAddress): SearchEngine? = ENGINES.firstOrNull { it.results(address) }

    /** The first value of each parameter, decoded. */
    private fun parameters(query: String): Map<String, String> =
        query.split(PAIRS)
            .filter { it.contains(NAME_AND_VALUE) }
            .map { it.substringBefore(NAME_AND_VALUE) to it.substringAfter(NAME_AND_VALUE) }
            .distinctBy { it.first }
            .associate { (name, value) -> name to decode(value) }

    /** A value Chrome showed unescaped, with a lone % in it, is kept as shown. */
    private fun decode(value: String): String =
        try {
            URLDecoder.decode(value, StandardCharsets.UTF_8.name())
        } catch (failure: IllegalArgumentException) {
            value
        }
}
