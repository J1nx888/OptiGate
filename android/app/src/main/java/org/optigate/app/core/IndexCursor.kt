package org.optigate.app.core

/**
 * Where the ledger stands in Android's media index (internal #534,
 * the internal design notes 4.2 #3): the index's version, which
 * changes when Android rebuilds it, and the last generation looked at.
 */
class IndexCursor(val version: String, val generation: Long) {

    init {
        require(generation >= 0) { "negative generation" }
    }

    fun rebuilt(current: String): Boolean = current != version
}
