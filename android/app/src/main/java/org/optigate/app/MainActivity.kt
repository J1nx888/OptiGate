package org.optigate.app

import android.annotation.SuppressLint
import android.app.Activity
import android.app.ActivityOptions
import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.provider.Settings
import android.text.format.DateUtils
import android.view.WindowManager
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.zxing.integration.android.IntentIntegrator
import java.io.IOException
import org.optigate.app.core.BoxError
import org.optigate.app.core.CaCertificate
import org.optigate.app.core.EnrolmentCode
import org.optigate.app.core.InstalledApp
import org.optigate.app.core.ParentCode
import org.optigate.app.core.ParentUnlock
import org.optigate.app.core.RecoveryCode
import org.optigate.app.core.ReminderLead
import org.optigate.app.core.SetupEnrolment
import org.optigate.app.device.Phone
import org.optigate.app.device.PhoneView
import org.optigate.app.device.RecoveryVault
import org.optigate.app.device.ReportLog
import org.optigate.app.ui.AppIcons
import org.optigate.app.ui.AppsCard
import org.optigate.app.ui.ButtonStyle
import org.optigate.app.ui.BypassCard
import org.optigate.app.ui.Column
import org.optigate.app.ui.KeptText
import org.optigate.app.ui.MessageClipboard
import org.optigate.app.ui.MessagesCard
import org.optigate.app.ui.ParentControls
import org.optigate.app.ui.ReminderCard
import org.optigate.app.ui.SingleAppCard
import org.optigate.app.ui.TimeCard
import org.optigate.app.ui.Tone

/**
 * The app's one screen (redesigned in internal #481): setup for a parent at
 * enrolment, then cards for the phone's protection, today's time with Ask
 * for more time, reminders, handing over one app, setup still to finish, the child's apps, and
 * the parent options behind the parent code or the recovery code.
 */
class MainActivity : Activity() {

    private lateinit var phone: Phone

    private lateinit var appsCard: AppsCard

    private lateinit var timeCard: TimeCard

    private lateinit var reminderCard: ReminderCard

    private lateinit var messagesCard: MessagesCard

    private var asking = false

    private lateinit var parentControls: ParentControls

    private lateinit var bypassCard: BypassCard

    private lateinit var singleAppCard: SingleAppCard

    // Single-app mode is starting (internal #716).
    private var pinning = false

    // A parent's change on the phone is being applied.
    private var changing = false

    // The recovery code as typed back, kept so the screen turning off
    // doesn't empty the field. The code itself and the enrolment are kept by
    // Phone, so turning the phone doesn't lose them (internal #463). The Parent
    // options field is never kept: on a protected phone a kid could find a
    // parent's code typed in.
    private val typedRecovery = KeptText()

    // While enrolling: a screen Android restarted meanwhile never hears the
    // end, so it looks again.
    private val enrollingRecheck = Runnable { if (resumed) render() }

    // The same while a parent's code is checked.
    private val codeRecheck = Runnable { if (resumed) render() }

    // On screen: only then does the Messages card count as read.
    private var resumed = false

    private var removed = false

    private var checkingIn = false

    private var message: String? = null

    // What Check in now last said; dropped when the screen comes back, since
    // the scheduled reports carry on and "Checked in at ..." would go stale.
    private var checkInResult: String? = null

    // What the parent options last said, shown with them rather than with the status.
    private var parentMessage: String? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        // The recovery code is on this screen: keep it out of screenshots and recents.
        window.setFlags(WindowManager.LayoutParams.FLAG_SECURE, WindowManager.LayoutParams.FLAG_SECURE)
        phone = (application as OptiGateApp).phone
        val icons = AppIcons(this)
        appsCard = AppsCard(this, icons) { openStore(it) }
        timeCard = TimeCard(this, icons) { askForTime(it) }
        reminderCard = ReminderCard(this, ReminderChanges())
        messagesCard = MessagesCard(this, MessageClipboard(this))
        parentControls = ParentControls(this, ParentChanges())
        bypassCard = BypassCard(this, BypassChanges())
        singleAppCard = SingleAppCard(this, icons) { confirmSingleApp(it) }
    }

    override fun onResume() {
        super.onResume()
        resumed = true
        if (!checkingIn) {
            checkInResult = null
        }
        render()
    }

    override fun onPause() {
        resumed = false
        super.onPause()
    }

    // Leaving the app or turning the screen off closes Parent options, so a
    // phone handed back to the child never has them open.
    override fun onStop() {
        if (!isChangingConfigurations) {
            parentMessage = null
            phone.closeParentOptions()
        }

        super.onStop()
    }

    @Deprecated("The scanner library reports through onActivityResult.")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        val scan = IntentIntegrator.parseActivityResult(requestCode, resultCode, data)

        if (scan == null) {
            super.onActivityResult(requestCode, resultCode, data)
            return
        }

        val contents = scan.contents ?: return
        enrol(contents)
    }

    private fun render() {
        if (isDestroyed) {
            return
        }

        window.decorView.removeCallbacks(codeRecheck)

        val view = phone.status()
        phone.takeEnrolFailure()?.let { message = describe(it) }

        when {
            phone.enrolling() -> enrollingPage()
            removed -> removedPage()
            view.enrolment != null -> statusPage(view)
            !view.owner -> notOwnerPage()
            else -> setupPage()
        }
    }

    private fun enrollingPage() {
        val page = Page(this)
        page.column.title(getString(R.string.app_name)).banner(Tone.INFO, getString(R.string.setup_enrolling))
        page.show()

        window.decorView.removeCallbacks(enrollingRecheck)
        window.decorView.postDelayed(enrollingRecheck, ENROLLING_RECHECK_MS)
    }

    private fun notOwnerPage() {
        val page = Page(this)
        page.column
            .title(getString(R.string.not_owner_title))
            .card { text(getString(R.string.not_owner_text, packageName)) }
        page.show()
    }

    private fun setupPage() {
        val recovery = phone.setupCode()
        val page = Page(this)

        page.column.title(getString(R.string.setup_title)).card {
            text(getString(R.string.setup_recovery))
            code(recovery.shown())
            text(getString(R.string.setup_confirm))

            // Typing it back proves the written copy is the code the phone will keep.
            val typed = input(getString(R.string.parent_code_hint))
            typedRecovery.keep(typed)

            message?.let { banner(Tone.WARN, it) }
            button(getString(R.string.setup_scan)) {
                if (phone.confirmSetupCode(typed.text.toString())) {
                    message = null
                    scan()
                } else {
                    message = getString(R.string.setup_confirm_wrong)
                    render()
                }
            }
        }
        page.show()
    }

    private fun statusPage(view: PhoneView) {
        val enrolment = view.enrolment ?: return
        val page = Page(this)
        val column = page.column

        column.title(getString(R.string.status_title))
        statusCard(column, view)
        messagesCard(column)
        timeCard.addTo(column, phone.timeToday(), asking)
        reminderCard.addTo(column, phone.reminders(), phone.remindersSilenced())

        if (phone.singleApp() == null) {
            singleAppCard.addTo(column, phone.singleAppChoices(), phone.screenLockSet(), pinning)
        }

        if (!enrolment.setupFinished) {
            column.card {
                heading(getString(R.string.setup_card_title))
                text(getString(R.string.finish_text))
                button(getString(R.string.add_account_button), ButtonStyle.TONAL) { addAccount() }
                button(getString(R.string.finish_button)) {
                    phone.finishSetup { failure ->
                        message = failure?.let { describe(it) }
                        render()
                    }
                }
            }
        }

        if (!view.dozeExempt) {
            column.card {
                heading(getString(R.string.battery_card_title))
                text(getString(R.string.battery_text))
                button(getString(R.string.battery_button), ButtonStyle.TONAL) { askBatteryExemption() }
            }
        }

        appsCard.addTo(column, phone.appStatuses())
        column.card { parentCard(this, view, enrolment.setupFinished) }
        page.show()
    }

    /** Protected or not, the last report, any failure, and Check in now. */
    private fun statusCard(column: Column, view: PhoneView) {
        val lastReport = if (view.lastReportAtMs > 0) {
            DateUtils.getRelativeTimeSpanString(view.lastReportAtMs)
        } else {
            getString(R.string.status_never)
        }

        val bypass = view.bypass

        if (bypass != null) {
            column.banner(Tone.WARN, bypassCard.status(bypass))
        } else {
            column.banner(
                if (view.protectionOn) Tone.GOOD else Tone.BAD,
                getString(if (view.protectionOn) R.string.status_protected else R.string.status_unprotected),
            )
        }
        column.card {
            heading(getString(R.string.status_card_title))
            caption(getString(R.string.status_last_report, lastReport))

            if (view.locationShared) {
                caption(getString(R.string.status_location_shared))
            }

            view.lastError?.let { banner(Tone.WARN, reportProblem(it)) }
            view.updateError?.let { banner(Tone.WARN, getString(R.string.status_update_failed, it)) }
            message?.let { banner(Tone.INFO, it) }
            checkInResult?.let { banner(Tone.INFO, it) }
            button(getString(R.string.status_check_in), ButtonStyle.TONAL, enabled = !checkingIn) { checkIn() }
        }
    }

    /** A parent's recent messages (internal #532); the ones on screen count as read. */
    private fun messagesCard(column: Column) {
        val messages = phone.messages().take(MESSAGES_SHOWN)

        if (messages.isEmpty()) {
            return
        }

        messagesCard.addTo(column, messages)

        if (resumed) {
            phone.messagesRead(messages.map { it.id }) {}
        }
    }

    private fun parentCard(column: Column, view: PhoneView, setupFinished: Boolean) {
        column.heading(getString(R.string.parent_title))
        column.caption(getString(R.string.parent_card_note))

        when {
            view.parentUnlocked -> parentOptions(column, view, setupFinished)
            phone.checkingCode() -> checkingForm(column)
            view.recoveryLockedForMs > 0 ->
                column.banner(Tone.BAD, getString(R.string.parent_locked, minutes(view.recoveryLockedForMs)))
            else -> unlockForm(column)
        }
    }

    /** Reports now and shows the result; a tap while one runs or just ran is ignored. */
    private fun checkIn() {
        val started = phone.checkIn {
            checkingIn = false
            val view = phone.status()
            checkInResult = if (view.lastError == null) {
                val at = DateUtils.formatDateTime(this, view.lastReportAtMs, DateUtils.FORMAT_SHOW_TIME)
                getString(R.string.check_in_done, at)
            } else {
                null
            }
            render()
        }

        checkingIn = started
        checkInResult = getString(if (started) R.string.check_in_running else R.string.check_in_wait)
        render()
    }

    /** The child asks a parent for more time on the whole phone (`packageName` null) or one app. */
    private fun askForTime(packageName: String?) {
        asking = true
        render()

        phone.askForTime(packageName) { failure ->
            asking = false
            message = when (failure) {
                null -> getString(R.string.limit_asked)
                is BoxError -> getString(R.string.limit_ask_refused, failure.message ?: failure.code)
                else -> getString(R.string.limit_ask_offline)
            }
            render()
        }
    }

    /** The app's Play Store page, so a parent or child can see what it is (internal #481). */
    private fun openStore(packageName: String) {
        open(Intent(Intent.ACTION_VIEW, Uri.parse(STORE_LINK + packageName)))
    }

    /** Android's own prompt to take OptiGate off battery optimization (internal #445). */
    @SuppressLint("BatteryLife")
    private fun askBatteryExemption() {
        open(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse(PACKAGE_SCHEME + packageName)))
    }

    /** Android's add-account screen, Google first, while accounts may still change (internal #444). */
    private fun addAccount() {
        open(Intent(Settings.ACTION_ADD_ACCOUNT).putExtra(Settings.EXTRA_ACCOUNT_TYPES, arrayOf(GOOGLE_ACCOUNT)))
    }

    private fun open(intent: Intent) {
        try {
            startActivity(intent)
        } catch (e: ActivityNotFoundException) {
            message = getString(R.string.error_no_screen)
            render()
        }
    }

    private fun unlockForm(column: Column) {
        column.caption(getString(R.string.parent_where))
        val field = column.input(getString(R.string.parent_code_hint))

        parentMessage?.let { column.banner(Tone.WARN, it) }
        column.button(getString(R.string.parent_unlock), ButtonStyle.TONAL) { unlock(field.text.toString()) }
    }

    /** A code is being checked: the button is off until it's known. */
    private fun checkingForm(column: Column) {
        column.caption(getString(R.string.parent_checking))
        column.button(getString(R.string.parent_unlock), ButtonStyle.TONAL, enabled = false) {}
        window.decorView.postDelayed(codeRecheck, CODE_RECHECK_MS)
    }

    /** Six digits are a parent code; twenty characters, the recovery code. */
    private fun unlock(text: String) {
        val shown: (RecoveryVault.Outcome) -> Unit = { outcome ->
            parentMessage = when (outcome) {
                is RecoveryVault.Outcome.Accepted -> null
                is RecoveryVault.Outcome.Refused -> getString(R.string.parent_wrong)
                is RecoveryVault.Outcome.Unchecked -> getString(R.string.parent_unchecked)
            }
            render()
        }

        try {
            phone.checkParentCode(ParentCode.typed(text), shown)
            render()
            return
        } catch (e: ParentCode.Mistyped) {
            // Not six digits: perhaps the recovery code.
        }

        try {
            phone.checkRecoveryCode(RecoveryCode.typed(text), shown)
            render()
        } catch (e: RecoveryCode.Mistyped) {
            parentMessage = getString(R.string.parent_mistyped)
            render()
        }
    }

    private fun parentOptions(column: Column, view: PhoneView, setupFinished: Boolean) {
        parentMessage?.let { column.banner(Tone.INFO, it) }

        parentControls.addTo(column, phone.rightNow(), changing, System.currentTimeMillis())
        bypassCard.addTo(column, view.bypass, phone.bypasses(), changing)
        column.heading(getString(R.string.parent_more_title))

        if (setupFinished) {
            column.button(getString(R.string.parent_accounts), ButtonStyle.TONAL) {
                phone.allowAccountChanges { failure ->
                    parentMessage = failure?.let { describe(it) } ?: getString(R.string.parent_accounts_done)
                    render()
                }
            }
        }

        column.button(getString(R.string.parent_remove), ButtonStyle.DANGER) { confirmRemoval() }
        column.button(getString(R.string.parent_close), ButtonStyle.TEXT) {
            parentMessage = null
            phone.closeParentOptions()
            render()
        }
    }

    /** The child's own choices, kept on the phone (internal #717). */
    private inner class ReminderChanges : ReminderCard.Actions {

        override fun remind(lead: ReminderLead, on: Boolean) = phone.remind(lead, on)

        override fun openSettings() =
            open(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, packageName))
    }

    /** A parent's change on the phone (Parent options, "Right now"); it reaches the box at the next report. */
    private inner class ParentChanges : ParentControls.Actions {

        override fun addTime(packageName: String?, minutes: Int) {
            parentChange(R.string.right_now_added) { done -> phone.addTimeOnPhone(packageName, minutes, done) }
        }

        override fun endHold() {
            parentChange(R.string.right_now_hold_ended) { done -> phone.endHoldOnPhone(done) }
        }

        override fun endSingleApp() {
            parentChange(R.string.right_now_single_app_ended) { done -> phone.endSingleAppByParent(done) }
        }

        override fun screenTimeOff(untilMs: Long) {
            parentChange(R.string.right_now_screen_time_done) { done -> phone.screenTimeOffOnPhone(untilMs, done) }
        }
    }

    /** The emergency bypass, behind the same parent code; it asks first, as removal does. */
    private inner class BypassChanges : BypassCard.Actions {

        override fun start(forMs: Long?, choice: CharSequence) {
            MaterialAlertDialogBuilder(this@MainActivity)
                .setTitle(R.string.bypass_confirm_title)
                .setMessage(getString(R.string.bypass_confirm, choice))
                .setPositiveButton(R.string.bypass_confirm_yes) { _, _ ->
                    parentChange(R.string.bypass_started) { done -> phone.startBypass(forMs, done) }
                }
                .setNegativeButton(R.string.cancel, null)
                .show()
        }

        override fun end() {
            parentChange(R.string.bypass_ended) { done -> phone.endBypassOnPhone(done) }
        }
    }

    /** Single-app mode (internal #716): asks first, then pins the phone to `app` and opens it. */
    private fun confirmSingleApp(app: InstalledApp) {
        MaterialAlertDialogBuilder(this)
            .setTitle(getString(R.string.single_app_confirm_title, app.label))
            .setMessage(getString(R.string.single_app_confirm, app.label))
            .setPositiveButton(R.string.single_app_start) { _, _ -> startSingleApp(app) }
            .setNegativeButton(R.string.cancel, null)
            .show()
    }

    private fun startSingleApp(app: InstalledApp) {
        pinning = true
        render()

        phone.startSingleApp(app.packageName) { failure ->
            pinning = false

            if (failure == null) {
                pin()
            } else {
                message = describe(failure)
            }
            render()
        }
    }

    /** Opens the single-app screen with Android's pin on; it opens the app. */
    private fun pin() {
        val screen = Intent(this, SingleAppActivity::class.java).putExtra(SingleAppActivity.OPEN_APP, true)

        try {
            startActivity(screen, ActivityOptions.makeBasic().setLockTaskEnabled(true).toBundle())
        } catch (e: RuntimeException) {
            phone.singleAppNotPinned()
            message = getString(R.string.single_app_failed)
        }
    }

    /** A change a parent made in Parent options: busy while it runs, then what happened. */
    private fun parentChange(doneText: Int, start: ((Throwable?) -> Unit) -> Unit) {
        changing = true
        render()

        start { failure ->
            changing = false
            parentMessage = failure?.let { describe(it) } ?: getString(doneText)
            render()
        }
    }

    private fun confirmRemoval() {
        MaterialAlertDialogBuilder(this)
            .setTitle(R.string.parent_remove)
            .setMessage(R.string.parent_remove_confirm)
            .setPositiveButton(R.string.parent_remove_yes) { _, _ ->
                phone.removeManagement { failure ->
                    if (failure == null) {
                        removed = true
                        message = null
                    } else {
                        parentMessage = describe(failure)
                    }
                    render()
                }
            }
            .setNegativeButton(R.string.cancel, null)
            .show()
    }

    private fun removedPage() {
        val page = Page(this)
        page.column
            .title(getString(R.string.removed_title))
            .banner(Tone.INFO, getString(R.string.removed_text))
        page.show()
    }

    private fun scan() {
        IntentIntegrator(this)
            .setDesiredBarcodeFormats(IntentIntegrator.QR_CODE)
            .setPrompt(getString(R.string.setup_scan_prompt))
            .setBeepEnabled(false)
            // Upright, as the setup page is.
            .setOrientationLocked(true)
            .initiateScan()
    }

    private fun enrol(contents: String) {
        val code = try {
            EnrolmentCode.parse(contents)
        } catch (e: EnrolmentCode.Unreadable) {
            message = e.message
            render()
            return
        }

        val start = phone.enrol(code) {
            if (phone.status().enrolment != null) {
                typedRecovery.clear()
            }

            render()
        }

        message = when (start) {
            SetupEnrolment.Start.STARTED, SetupEnrolment.Start.RUNNING -> null
            // Android ended the app while the scanner was open: the confirmed code is gone.
            SetupEnrolment.Start.NOT_CONFIRMED -> getString(R.string.setup_code_lost)
        }
        render()
    }

    /** The report log's last error, in words where the app has them. */
    private fun reportProblem(error: String): String =
        when (error) {
            ReportLog.CA_NOT_INSTALLED -> getString(R.string.status_ca_refused)
            BoxError.WRONG_CLOCK -> getString(R.string.status_report_failed, getString(R.string.error_clock))
            else -> getString(R.string.status_report_failed, error)
        }

    private fun describe(failure: Throwable): String =
        when (failure) {
            is BoxError ->
                if (failure.code == BoxError.WRONG_CLOCK) getString(R.string.error_clock)
                else getString(R.string.error_box, failure.code)
            is CaCertificate.Untrusted -> failure.message.orEmpty()
            is ParentUnlock.Closed -> getString(R.string.parent_closed)
            is IOException -> getString(R.string.error_network)
            else -> getString(R.string.error_other, failure.javaClass.simpleName)
        }

    private fun minutes(ms: Long): Long = (ms + MS_PER_MINUTE - 1) / MS_PER_MINUTE

    private companion object {
        const val MS_PER_MINUTE = 60L * 1000L
        const val ENROLLING_RECHECK_MS = 1000L
        const val CODE_RECHECK_MS = 1000L
        const val MESSAGES_SHOWN = 10
        const val PACKAGE_SCHEME = "package:"
        const val GOOGLE_ACCOUNT = "com.google"
        const val STORE_LINK = "market://details?id="
    }
}
