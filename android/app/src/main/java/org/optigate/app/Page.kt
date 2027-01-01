package org.optigate.app

import android.app.Activity
import android.widget.ScrollView
import org.optigate.app.ui.Column

/** One screen: a scrolling column on the theme's background (ui/Column.kt). */
class Page(private val activity: Activity) {

    val column = Column(activity)

    fun show() {
        val padding = activity.resources.getDimensionPixelSize(R.dimen.og_screen_padding)
        column.view.setPadding(padding, padding, padding, padding)

        // Android 15 draws apps edge to edge: keep the column clear of the system bars.
        activity.setContentView(
            ScrollView(activity).apply {
                fitsSystemWindows = true
                addView(column.view)
            }
        )
    }
}
