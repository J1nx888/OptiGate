package org.optigate.app.core

/**
 * How a found photo left the waiting list (internal #534, design note 4.2-4.4),
 * as the ledger counts it. `checked`: the models looked at it, or at the
 * same file before; a file that isn't a photo, or can't be read, wasn't.
 */
enum class CheckOutcome(val key: String, val checked: Boolean) {
    CLEAN("clean", true),
    SEXUAL("sexual", true),
    OTHER("other", true),

    /** The same file was checked before: a copy, or a restore from a Recycle bin. */
    AGAIN("again", true),
    NOT_MEDIA("not_media", false),
    UNREADABLE("unreadable", false),
    ;

    companion object {
        fun of(verdict: Verdict): CheckOutcome =
            when (verdict) {
                Verdict.Clean -> CLEAN
                is Verdict.SexualPath -> SEXUAL
                is Verdict.OtherFlag -> OTHER
            }
    }
}
