package org.optigate.app.core

/**
 * What the phone found about the app's access to text messages (internal #535):
 * `granted` the SMS and contacts permissions as the device owner set them
 * and as Android has them, `readable` an actual read of the SMS database
 * that worked, and whether the screen reader for Google Messages, which
 * also reads its notifications, is on: the child could switch it off.
 */
class TextAccessState(val granted: Boolean, val readable: Boolean, val screen: Boolean)
