package org.optigate.app.core

/**
 * What a start of the app does about a removal: one cut short is finished,
 * never undone by the start putting protection back. `started` is the
 * removal's own mark, kept from its first step until its last; `owner` is
 * whether the app is still device owner.
 */
class RemovalProgress(private val started: Boolean, private val owner: Boolean) {

    enum class Next {
        /** No removal was under way: protection is applied as usual. */
        NOTHING,

        /** Still device owner: every step runs again; each one can run twice. */
        RELEASE,

        /** Device owner is already given up: only the steps after it are left. */
        FINISH,
    }

    fun next(): Next =
        when {
            !started -> Next.NOTHING
            owner -> Next.RELEASE
            else -> Next.FINISH
        }
}
