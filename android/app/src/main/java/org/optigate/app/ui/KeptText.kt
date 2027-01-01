package org.optigate.app.ui

import android.text.Editable
import android.text.TextWatcher
import android.widget.EditText

/**
 * What was typed into a field, kept in memory while the screen is drawn
 * again. Each time the screen comes back (the phone's screen turned off and
 * on, another app opened and closed) every field is new and empty; keeping
 * the text puts it back.
 */
class KeptText : TextWatcher {
    private var text = ""

    /** Fills a newly drawn field with the kept text and keeps what is typed next. */
    fun keep(field: EditText) {
        field.setText(text)
        field.setSelection(text.length)
        field.addTextChangedListener(this)
    }

    fun clear() {
        text = ""
    }

    override fun afterTextChanged(typed: Editable) {
        text = typed.toString()
    }

    override fun beforeTextChanged(typed: CharSequence, start: Int, count: Int, after: Int) = Unit

    override fun onTextChanged(typed: CharSequence, start: Int, before: Int, count: Int) = Unit
}
