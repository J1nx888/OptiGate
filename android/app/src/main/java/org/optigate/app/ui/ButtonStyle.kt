package org.optigate.app.ui

import org.optigate.app.R
import com.google.android.material.R as MaterialR

/** The Material 3 button styles the screens use, most to least prominent. */
enum class ButtonStyle(val attr: Int) {
    /** The one main action on a screen or card. */
    PRIMARY(MaterialR.attr.materialButtonStyle),

    /** A second action next to the main one. */
    TONAL(R.attr.ogTonalButtonStyle),

    /** A quiet action, like closing or expanding. */
    TEXT(R.attr.ogTextButtonStyle),

    /** An action that lifts restrictions. */
    DANGER(R.attr.ogDangerButtonStyle),
}
