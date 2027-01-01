package org.optigate.app.core

/** Which code a parent opened Parent options with. */
enum class UnlockCode(val wire: String) {
    PARENT_CODE("parent_code"),
    RECOVERY_CODE("recovery_code");

    companion object {
        fun of(wire: String): UnlockCode =
            values().firstOrNull { it.wire == wire } ?: throw IllegalArgumentException("unknown code")
    }
}
