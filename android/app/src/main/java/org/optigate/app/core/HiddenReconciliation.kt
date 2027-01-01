package org.optigate.app.core

/**
 * One look at the hidden folders against the files seen last time
 * (internal #534, the internal design notes 4.2 #5 and 4.6).
 *
 * A file counts once it was seen unchanged in two looks: one still being
 * written, or passing through on its way somewhere else, is never found
 * or missed. A file that settles new, or changed, is found; when it's the
 * same file (name and size) as a found item that just left the media index,
 * that item moved, to a Recycle bin say, and is still to check from where
 * it is now. A found file no longer there was deleted before it could be
 * checked.
 */
class HiddenReconciliation(
    private val known: Map<String, HiddenFile>,
    private val found: Set<String>,
    private val gone: List<FoundItem>,
) {

    fun of(files: List<HiddenFile>, nowMs: Long): Outcome {
        val next = files.map { file ->
            val before = known[file.path]

            if (before != null && before.sameAs(file) && (before.settled || file.sizeBytes > 0)) file.settled() else file
        }

        val fresh = next.filter { file ->
            file.settled && file.key !in found && known[file.path]?.settled != true
        }

        val unclaimed = gone.toMutableList()

        val items = fresh.map { file ->
            val copy = file.found(nowMs)
            val original = unclaimed.firstOrNull { it.sameFile(copy) }

            if (original == null) {
                copy
            } else {
                unclaimed.remove(original)
                original.movedTo(copy)
            }
        }

        val keys = files.map { it.key }.toSet()

        return Outcome(items, next, found - keys, (gone - unclaimed.toSet()).map { it.key }.toSet())
    }

    /** `known` replaces the files seen last time; `moved` are the gone items found again here. */
    class Outcome(
        val found: List<FoundItem>,
        val known: List<HiddenFile>,
        val vanished: Set<String>,
        val moved: Set<String>,
    )
}
