package org.optigate.app.core

/**
 * Whether a picture hides nothing in see-through pixels (internal #534, design
 * note 4.7): the models see them on black, a parent's page on its own
 * background, so what was checked wouldn't be what is seen. `pixels`: ARGB.
 */
class Opacity(private val pixels: IntArray) {

    fun full(): Boolean = pixels.all { it ushr ALPHA_AT == OPAQUE }

    private companion object {
        const val ALPHA_AT = 24
        const val OPAQUE = 255
    }
}
