package org.optigate.app.ui

import org.optigate.app.R

/** What a banner says about the phone: its background and text colors. */
enum class Tone(val container: Int, val onContainer: Int) {
    GOOD(R.color.og_good_container, R.color.og_on_good_container),
    WARN(R.color.og_warn_container, R.color.og_on_warn_container),
    BAD(R.color.og_bad_container, R.color.og_on_bad_container),
    INFO(R.color.og_info_container, R.color.og_on_info_container),
}
