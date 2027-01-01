package org.optigate.app.core

/**
 * What the phone found about the app's access to its photos and videos
 * (internal #534, the internal design notes 4.1), checked before it says how
 * scanning stands: `granted` the media permissions as the device owner set
 * them and as Android has them, `readable` an actual read of the media index
 * that worked, and `allFiles` all-files access, which reaches the hidden
 * folders chat apps keep their pictures in and which the child could
 * switch off.
 */
class MediaAccessState(val granted: Boolean, val readable: Boolean, val allFiles: Boolean)
