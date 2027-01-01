package org.optigate.app.ui

import android.content.Context
import android.graphics.Typeface
import android.graphics.drawable.Drawable
import android.text.InputType
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.widget.EditText
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import androidx.core.content.ContextCompat
import com.google.android.material.button.MaterialButton
import com.google.android.material.card.MaterialCardView
import com.google.android.material.materialswitch.MaterialSwitch
import com.google.android.material.textfield.TextInputEditText
import com.google.android.material.textfield.TextInputLayout
import org.optigate.app.R
import com.google.android.material.R as MaterialR

/**
 * A vertical run of views in the app's Material 3 look (internal #481): text,
 * banners, buttons, fields, cards, collapsible groups and app rows. A
 * screen and each card on it are columns.
 */
class Column(private val context: Context) {

    val view: LinearLayout = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }

    private var first = true

    fun title(text: CharSequence): Column =
        add(label(text, R.dimen.og_title_size, MaterialR.attr.colorOnSurface, bold = true))

    fun heading(text: CharSequence): Column =
        add(label(text, R.dimen.og_heading_size, MaterialR.attr.colorOnSurface, bold = true))

    /** `selectable`: a long press selects the text, for Android's own Copy. */
    fun text(text: CharSequence, selectable: Boolean = false): Column =
        add(
            label(text, R.dimen.og_body_size, MaterialR.attr.colorOnSurface, bold = false).apply {
                setTextIsSelectable(selectable)
            }
        )

    fun caption(text: CharSequence): Column =
        add(label(text, R.dimen.og_caption_size, MaterialR.attr.colorOnSurfaceVariant, bold = false))

    /** The recovery code: large, monospace, easy to copy by hand. */
    fun code(text: CharSequence): Column =
        add(
            label(text, R.dimen.og_code_size, MaterialR.attr.colorOnSurface, bold = true).apply {
                typeface = Typeface.create(Typeface.MONOSPACE, Typeface.BOLD)
                gravity = Gravity.CENTER_HORIZONTAL
            }
        )

    /** A tinted card that says one thing about the phone, like whether it is protected. */
    fun banner(tone: Tone, text: CharSequence): Column {
        val card = card(ContextCompat.getColor(context, tone.container))
        val label = label(text, R.dimen.og_body_size, 0, bold = true).apply {
            setTextColor(ContextCompat.getColor(context, tone.onContainer))
        }

        card.addView(label, padded())
        return add(card)
    }

    fun button(
        text: CharSequence,
        style: ButtonStyle = ButtonStyle.PRIMARY,
        enabled: Boolean = true,
        onClick: () -> Unit,
    ): Column =
        add(
            MaterialButton(context, null, style.attr).apply {
                this.text = text
                isEnabled = enabled
                minHeight = px(R.dimen.og_row_height)
                setOnClickListener { onClick() }
            }
        )

    /** A choice that is on or off, named by its own label. */
    fun switch(text: CharSequence, on: Boolean, onChange: (Boolean) -> Unit): Column =
        add(
            MaterialSwitch(context).apply {
                this.text = text
                isChecked = on
                minHeight = px(R.dimen.og_row_height)
                setOnCheckedChangeListener { _, checked -> onChange(checked) }
            }
        )

    /** Small buttons side by side, sharing the row: a choice like +15 min, +1 hour, No limit today. */
    fun buttonRow(actions: List<Action>, enabled: Boolean = true): Column {
        val row = LinearLayout(context).apply { orientation = LinearLayout.HORIZONTAL }

        actions.forEachIndexed { index, action ->
            row.addView(
                MaterialButton(context, null, ButtonStyle.TONAL.attr).apply {
                    text = action.label
                    contentDescription = action.description
                    isEnabled = enabled
                    minHeight = px(R.dimen.og_row_height)
                    setOnClickListener { action.onClick() }
                },
                LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                    if (index > 0) {
                        marginStart = px(R.dimen.og_gap)
                    }
                },
            )
        }

        return add(row)
    }

    /** A text field that keeps what's typed out of the keyboard's suggestions. */
    fun input(hint: CharSequence): EditText {
        val layout = TextInputLayout(context, null, MaterialR.attr.textInputOutlinedStyle).apply { this.hint = hint }
        val field = TextInputEditText(layout.context).apply {
            inputType = InputType.TYPE_CLASS_TEXT or
                InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS or
                InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD
        }

        layout.addView(field)
        add(layout)
        return field
    }

    /** A card holding its own column, for one part of a screen. */
    fun card(fill: Column.() -> Unit): Column {
        val card = card(themeColor(MaterialR.attr.colorSurface)).apply {
            strokeWidth = px(R.dimen.og_card_stroke)
            strokeColor = themeColor(MaterialR.attr.colorOutline)
        }
        val inside = Column(context).apply(fill)

        card.addView(inside.view, padded())
        return add(card)
    }

    /**
     * A heading with a count that opens and closes the rows under it, so a
     * long list doesn't fill the screen. Starts open when `open`.
     */
    fun group(heading: CharSequence, count: Int, open: Boolean, fill: Column.() -> Unit): Column {
        val rows = Column(context).apply(fill)
        rows.view.visibility = if (open) View.VISIBLE else View.GONE

        val toggle = MaterialButton(context, null, ButtonStyle.TEXT.attr).apply {
            text = context.getString(R.string.group_heading, heading, count)
            gravity = Gravity.START or Gravity.CENTER_VERTICAL
            minHeight = px(R.dimen.og_row_height)
            contentDescription = describe(open, heading, count)
            setOnClickListener {
                val opening = rows.view.visibility != View.VISIBLE
                rows.view.visibility = if (opening) View.VISIBLE else View.GONE
                contentDescription = describe(opening, heading, count)
            }
        }

        add(toggle)
        return add(rows.view)
    }

    /** A small button at the end of a row, like Ask or Play Store. */
    class Action(val label: CharSequence, val description: CharSequence, val onClick: () -> Unit)

    /**
     * One app: its icon (a placeholder for an app no longer installed),
     * name, a note, and an action at the end.
     */
    fun appRow(icon: Drawable?, name: CharSequence, note: CharSequence? = null, action: Action? = null): Column {
        val size = px(R.dimen.og_app_icon)
        val row = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            minimumHeight = px(R.dimen.og_row_height)
        }

        val image = ImageView(context).apply {
            setImageDrawable(icon ?: ContextCompat.getDrawable(context, android.R.drawable.sym_def_app_icon))
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        }
        row.addView(image, LinearLayout.LayoutParams(size, size))

        val words = Column(context).text(name)
        note?.let { words.caption(it) }
        row.addView(
            words.view,
            LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                marginStart = px(R.dimen.og_gap)
            },
        )

        action?.let {
            row.addView(
                actionButton(it),
                LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT),
            )
        }

        return add(row)
    }

    /** A small action on its own line, at the end: like Copy under a message. */
    fun endAction(action: Action): Column {
        val row = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.END
        }

        row.addView(
            actionButton(action),
            LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT),
        )
        return add(row)
    }

    private fun actionButton(action: Action): MaterialButton =
        MaterialButton(context, null, ButtonStyle.TEXT.attr).apply {
            text = action.label
            contentDescription = action.description
            minHeight = px(R.dimen.og_row_height)
            setOnClickListener { action.onClick() }
        }

    /** What TalkBack says for a group's heading: its name, its count, and what a tap does. */
    private fun describe(open: Boolean, heading: CharSequence, count: Int): String =
        context.resources.getQuantityString(
            if (open) R.plurals.group_close else R.plurals.group_open, count, heading, count,
        )

    fun add(child: View): Column {
        val gap = if (first) 0 else px(R.dimen.og_gap)
        first = false

        view.addView(
            child,
            LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = gap }
        )
        return this
    }

    private fun card(background: Int): MaterialCardView =
        MaterialCardView(context).apply {
            setCardBackgroundColor(background)
            radius = px(R.dimen.og_card_corner).toFloat()
            cardElevation = 0f
        }

    private fun padded(): LinearLayout.LayoutParams {
        val padding = px(R.dimen.og_card_padding)

        return LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT,
        ).apply { setMargins(padding, padding, padding, padding) }
    }

    private fun label(text: CharSequence, size: Int, colorAttr: Int, bold: Boolean): TextView =
        TextView(context).apply {
            this.text = text
            setTextSize(TypedValue.COMPLEX_UNIT_PX, context.resources.getDimension(size))
            if (colorAttr != 0) {
                setTextColor(themeColor(colorAttr))
            }
            if (bold) {
                setTypeface(typeface, Typeface.BOLD)
            }
        }

    private fun themeColor(attr: Int): Int {
        val value = TypedValue()
        context.theme.resolveAttribute(attr, value, true)
        return value.data
    }

    private fun px(dimension: Int): Int = context.resources.getDimensionPixelSize(dimension)
}
