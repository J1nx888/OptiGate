package org.optigate.app.core

/**
 * The six digits a parent reads off the dashboard's device page or an
 * authenticator app to open Parent options (internal #484).
 */
class ParentCode private constructor(val digits: String) {

    class Mistyped : Exception("That isn't a parent code.")

    companion object {
        private val IGNORED = Regex("""[\s-]""")

        /** What a parent typed, forgiving spaces and dashes. */
        fun typed(text: String): ParentCode {
            val cleaned = text.replace(IGNORED, "")

            if (cleaned.length != Totp.DIGITS || !cleaned.all { it in '0'..'9' }) {
                throw Mistyped()
            }

            return ParentCode(cleaned)
        }
    }
}
