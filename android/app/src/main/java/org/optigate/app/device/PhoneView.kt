package org.optigate.app.device

import org.optigate.app.core.Bypass

/** What the app's screen shows about the phone. */
class PhoneView(
    val owner: Boolean,
    val enrolment: Enrolment?,
    val protectionOn: Boolean,
    val lastReportAtMs: Long,
    val lastError: String?,
    val updateError: String?,
    val recoveryLockedForMs: Long,
    val parentUnlocked: Boolean,
    val dozeExempt: Boolean,
    /** A parent shares this phone's location (internal #532); the child is always told. */
    val locationShared: Boolean,
    /** The emergency bypass that's on, or null. */
    val bypass: Bypass?,
)
