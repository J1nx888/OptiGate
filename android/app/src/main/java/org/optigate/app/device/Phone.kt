package org.optigate.app.device

import android.content.Context
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import com.wireguard.android.backend.GoBackend
import java.io.File
import java.security.SecureRandom
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledExecutorService
import java.util.concurrent.TimeUnit
import org.optigate.app.BuildConfig
import org.optigate.app.BypassReceiver
import org.optigate.app.DebugReceiver
import org.optigate.app.core.AppStatuses
import org.optigate.app.core.BoxReach
import org.optigate.app.core.Bypass
import org.optigate.app.core.CautionLevel
import org.optigate.app.core.CloserLook
import org.optigate.app.core.VerdictRule
import org.optigate.app.core.TimeToday
import org.optigate.app.core.CheckInGate
import org.optigate.app.core.GoneHold
import org.optigate.app.core.HeardText
import org.optigate.app.core.EndpointSearch
import org.optigate.app.core.EnrolmentCode
import org.optigate.app.core.OutsideApps
import org.optigate.app.core.ParentUnlock
import org.optigate.app.core.PhotoUploader
import org.optigate.app.core.UploadCheck
import org.optigate.app.core.ParentCode
import org.optigate.app.core.PhoneMessage
import org.optigate.app.core.RecoveryCode
import org.optigate.app.core.ReminderLead
import org.optigate.app.core.Reminders
import org.optigate.app.core.RequestClock
import org.optigate.app.core.SetupEnrolment
import org.optigate.app.core.SetupGate
import org.optigate.app.core.SetupSlice
import org.optigate.app.core.SingleApp
import org.optigate.app.core.InstalledApp
import org.optigate.app.core.TunnelWatch
import org.optigate.app.core.UnlockCode
import org.optigate.app.core.VideoGate

/**
 * `context` is device-protected storage (internal #513); `lockedUntilUnlock` is
 * the ordinary, credential-encrypted storage, for what must not be readable
 * before the first unlock.
 *
 * Builds the app's parts. Everything that talks to the box runs on one
 * background thread, in order (`work`). What only changes the phone at an
 * alarm, a new install or a parent's tap runs on another (`enforcement`),
 * under PhoneChanges, so it never waits behind a check-in or a download
 * (internal #463). A parent's code is checked on a third, `codeChecks`, so it
 * waits behind neither (internal #819).
 */
class Phone(context: Context, lockedUntilUnlock: Context) {

    /** The scanner reads the media through it, as the media index does. */
    private val appContext = context

    private val work: ScheduledExecutorService = Executors.newSingleThreadScheduledExecutor()

    private val enforcement: ScheduledExecutorService = Executors.newSingleThreadScheduledExecutor()

    private val codeChecks: ExecutorService = Executors.newSingleThreadExecutor()

    private val changes = PhoneChanges()

    private val main = Handler(Looper.getMainLooper())

    private val keystore = AndroidKeystore()

    private val store = EnrolmentStore(context)

    private val log = ReportLog(context)

    private val signingKey = SigningKey(keystore)

    private val tunnelKeys = TunnelKeyVault(context, keystore)

    private val parentCodes = ParentCodeKey(context, keystore)

    private val recovery = RecoveryVault(context, keystore, BootClock(context.contentResolver), parentCodes)

    private val debugStore = DebugStore(context)

    private val debugGate = DebugGate(debugStore, System::currentTimeMillis)

    private val installs = Installs(context)

    private val outside = OutsideApps(installs::usable)

    private val policy =
        PhonePolicy(context, lockDebugging = !BuildConfig.DEBUG, debugWindow = debugGate, outside = outside)

    private val debugging = Debugging(
        debugStore, debugGate, policy, WakeAlarm(context, DebugReceiver::class.java), System::currentTimeMillis,
        { schedule.reportAtOnce() },
    )

    private val tunnel = PhoneTunnel(GoBackend(context), tunnelKeys::privateKey, outside)

    // Not at once: a bypass restarts the tunnel, and at home a check-in sent
    // in that moment leaves over Wi-Fi, which the box refuses (unknown_phone).
    private val bypass = EmergencyBypass(
        BypassStore(context), policy, tunnel, WakeAlarm(context, BypassReceiver::class.java), System::currentTimeMillis,
        { schedule.reportSoon() },
    )

    /** A found box gets a check-in, not at once for the reason above. */
    private val endpointSearch = EndpointSearch(
        BoxEndpoints(store, policy, tunnel, bypass, System::currentTimeMillis),
        SystemClock::elapsedRealtime,
        { delayMs, task -> work.schedule(Runnable { logFailure(task) }, delayMs, TimeUnit.MILLISECONDS) },
        { schedule.reportSoon() },
        { failure -> Log.w(TAG, "the tunnel didn't start", failure) },
    )

    private val tunnelWatch = TunnelWatch(tunnel::received, SystemClock::uptimeMillis, endpointSearch::stuck)

    private val reach = BoxReach()

    private val link = BoxLink(
        signingKey, RequestClock(System::currentTimeMillis, store.lastRequestMs()), store::saveLastRequestMs, reach,
    )

    /** The held connection's own request order (internal #532). */
    private val channelLink = BoxLink(
        signingKey, RequestClock(System::currentTimeMillis, store.lastWaitMs()), store::saveLastWaitMs, reach,
    )

    private val channelStarter = ChannelStarter(context)

    private val phoneCa = PhoneCa(policy, log)

    private val protection = Protection(policy, bypass, phoneCa)

    private val results = ResultSender(context)

    private val approvalStore = ApprovalStore(context)

    private val gate = AppGate(context, results)

    private val pauses: PauseLedger = PauseLedger(PauseStore(context), gate, installs) { singleApp.pausesChanged() }

    private val inventory = AppInventory(context, approvalStore, pauses)

    private val approvals = InstallApprovals(approvalStore, inventory, gate, pauses, ChildNotices(context), link)

    private val times = TimeStore(context)

    private val overrides = PhoneOverrides(OverrideStore(context), link)

    private val allowed = AlwaysAllowed(context)

    private val lockTask = LockTask(context)

    private val singleApp: SingleAppMode = SingleAppMode(
        SingleAppStore(context), lockTask, allowed::whilePinned, pauses::paused,
        System::currentTimeMillis,
        { schedule.reportSoon() },
    )

    private val reminderStore = ReminderStore(context)

    private val reminderNotices = ReminderNotices(context)

    private val screenTime = ScreenTime(
        times, inventory, allowed, pauses, ScreenTimeNotices(context), ScreenTimeAlarm(context), link, overrides,
        ChangeReminders(reminderStore, reminderNotices),
    )

    private val limitStore = LimitStore(context)

    private val limits = Limits(
        limitStore, times, inventory, allowed, UsageCounter(context), pauses, LimitNotices(context), link,
        overrides, LimitReminders(limitStore, reminderStore, reminderNotices),
    )

    private val parentHold = ParentHold(
        HoldStore(context), times, inventory, allowed, pauses, HoldNotices(context), overrides,
    )

    private val locationControl = LocationControl(context)

    private val location = LocationSharing(context, LocationStore(context), locationControl, System::currentTimeMillis)

    private val messages = Messages(MessageStore(context), MessageNotices(context), link)

    /** The media and the ledger are readable only once the phone was unlocked. */
    private val mediaIndex = MediaIndex(context)

    private val hiddenMedia = HiddenMedia()

    private val ledger = SafetyLedger(lockedUntilUnlock, System::currentTimeMillis)

    private val queueKey = QueueKey(keystore)

    private val wifi = WifiNetwork(context)

    private val photoQueue = PhotoQueue(
        ledger,
        PhotoVault(File(lockedUntilUnlock.noBackupFilesDir, QUEUE_FOLDER), queueKey::get, queueKey::forget),
        System::currentTimeMillis,
        wifi::connected,
    )

    private val mediaFinder = MediaFinder(
        mediaIndex, hiddenMedia, ledger, GoneHold(), photoQueue, System::currentTimeMillis, lockedUntilUnlock.noBackupFilesDir::getUsableSpace,
    )

    private val powerSource = PowerSource(context)

    /** Photos are checked in memory (internal #534 slice 2d). */
    /** The 60-day setup scan runs only while the phone is plugged in (slice 3e). */
    private val setupGate = SetupGate(powerSource::plugged, mediaFinder::room)

    /** New videos are checked while it's plugged in or on Wi-Fi (step 4b). */
    private val videoGate = VideoGate(powerSource::plugged, wifi::connected)

    /** A flagged video is stripped and sealed to send on Wi-Fi (step 4c). */
    private val videoSender = VideoSender(VideoFiles(context, mediaIndex, hiddenMedia), ContentHash(keystore), photoQueue)

    private val backlogScan = BacklogScan(
        mediaFinder,
        { safetyScanner() },
        { models.ready(SafetyScanner.MODELS) },
        SetupSlice(setupGate, System::currentTimeMillis, SETUP_SLICE_MS),
        videoGate,
        videoSender,
        System::currentTimeMillis,
        SETUP_SLICE_MS,
        { text -> Log.i(TAG, text) },
    )

    /** A new alert is sent at once: the next check-in carries it. */
    private val mediaWatch = MediaWatch(
        context, mediaFinder, backlogScan, setupGate, videoGate, DeviceStorage(context)::unlocked, { schedule.reportAtOnce() },
    )

    private val mediaAccess = MediaAccess(context)

    private val modelStore = ModelStore(File(context.noBackupFilesDir, MODELS_FOLDER))

    private val modelAssets = ModelAssets(context.assets)

    private val models: SafetyModels = SafetyModels(
        modelAssets::manifest,
        { manifest, model -> ModelCheck(manifest, modelAssets, modelStore).check(model) },
        modelStore,
        BoxModels(store, link)::range,
        { delayMs, task -> work.schedule(Runnable(task), delayMs, TimeUnit.MILLISECONDS) },
        { text, failure -> Log.w(TAG, text, failure) },
        {
            mediaWatch.modelReady()
            textWatch.look()
        },
    )

    private val safetyStore = SafetyStore(context)

    private val wordList = WordListAsset(context.assets) { text, failure -> Log.w(TAG, text, failure) }

    private val photoUploader = PhotoUploader(
        WaitingPhotos(mediaWatch),
        BoxPhotos(store, link),
        { delayMs, task -> work.schedule(Runnable(task), delayMs, TimeUnit.MILLISECONDS) },
        { text, failure -> Log.i(TAG, text, failure) },
    )

    private val textAccess = TextAccess(context)

    private val reads = ReadCountStore(context, System::currentTimeMillis)

    /** Texts are checked in memory (internal #535); a flagged one's alert joins the photos' outbox. */
    private val textWatch = TextWatch(
        context,
        SmsStore(context),
        TextLedger(lockedUntilUnlock),
        ledger::queueText,
        { messageJudge() },
        { models.ready(setOf(ToxicTextScorer.NAME)) },
        { identity -> ContentHash(keystore).of(identity.toByteArray()) },
        DeviceStorage(context)::unlocked,
        { schedule.reportAtOnce() },
        System::currentTimeMillis,
        reads::heard,
    )

    private val safety = SafetyScan(
        safetyStore, mediaAccess, mediaWatch, textAccess, textWatch, reads, models, photoUploader,
        { wordList.list != null },
        { schedule.reportAtOnce() },
        DeviceStorage(context)::unlocked,
    )

    private val removal = Removal(
        store, log, link, signingKey, tunnelKeys, recovery, policy, tunnel, approvals, screenTime, limits, parentHold,
        pauses, overrides, location, debugging, bypass, singleApp, messages, safety,
        GrantRelease(context, locationControl, mediaAccess, textAccess, ReportAlarm(context)), RemovalStore(context),
        changes,
    )

    private val enroller = Enroller(
        store, link, signingKey, tunnelKeys, recovery, parentCodes, policy, protection, BuildConfig.VERSION_NAME,
    )

    private val updater = AppUpdater(
        log,
        { enrolment -> link.to(enrolment).get(BoxLink.APP) },
        { enrolment, range -> link.to(enrolment).downloadRange(BoxLink.APP_FILE, range) },
        UpdateCheck(context)::check,
        AppInstaller(context, results)::install,
        File(context.noBackupFilesDir, UPDATE_FILE),
        BuildConfig.VERSION_CODE.toLong(),
        { task -> work.execute(Runnable(task)) },
    )

    private val phoneStatus = PhoneStatus(context)

    private val reporter: Reporter = Reporter(
        store, log, link, policy, phoneStatus, CaKeeper(store, log, link, policy, phoneCa), approvals, screenTime,
        limits, parentHold, updater, removal, overrides, location, debugging, bypass, singleApp, messages, safety,
        endpointSearch, wifi, BuildConfig.VERSION_NAME, System::currentTimeMillis,
    )

    private val schedule: ReportSchedule = ReportSchedule(
        context, work, reporter, ReportAlarm(context), endpointSearch::networkChanged,
    )

    private val packageChanges = PackageChanges(
        context, enforcement, approvals, screenTime, limits, parentHold, schedule, changes,
    )

    private val limitSchedule = LimitSchedule(context, enforcement, Runnable { changes.holding { applyLimits() } })

    private val parent = ParentUnlock(SystemClock::elapsedRealtime)

    private val checkIns = CheckInGate(SystemClock::elapsedRealtime)

    private val setup = SetupEnrolment { RecoveryCode.random(SecureRandom()) }

    /** On every start of the app's process. */
    fun start() {
        run({ restoreProtection() }, {})
        schedule.start()
        packageChanges.start()
        limitSchedule.start()
    }

    /** Always-on started the VPN service without the app: the phone is offline until the tunnel is up. */
    fun tunnelWanted() {
        enforce({ store.load()?.let { bypass.tunnelUp(it) } }, {})
    }

    /** The report alarm went off; `done` runs on the main thread after. */
    fun reportDue(done: () -> Unit) {
        run(
            {
                schedule.reportDue()
                startChannel()
            },
            { done() },
        )
    }

    /** A USB debugging window ends now (internal #549); `done` runs on the main thread after. */
    fun debuggingDue(done: () -> Unit) {
        enforce(
            {
                if (policy.isOwner()) {
                    debugging.apply()
                }
            },
            { done() },
        )
    }

    /** An emergency bypass's time is up; `done` runs on the main thread after. */
    fun bypassDue(done: () -> Unit) {
        enforce(
            {
                val enrolment = store.load()

                if (enrolment != null && policy.isOwner()) {
                    bypass.apply(enrolment)
                }
            },
            { done() },
        )
    }

    /** The photo or video index changed (internal #534); `done` runs once the look finished. */
    fun mediaChanged(done: () -> Unit) {
        safetyLook(done) { safety.mediaChanged(done) }
    }

    /** Safety scanning's 15-minute sweep; `done` runs once it finished. */
    fun mediaSweep(done: () -> Unit) {
        safetyLook(done) { safety.sweep(done) }
    }

    /** Texts the screen reader heard on Google Messages' screen or in its notifications (internal #535). */
    fun textsHeard(texts: List<HeardText>) {
        safety.heard(texts)
    }

    /** An SMS arrived (internal #535). */
    fun textArrived() {
        safety.arrived()
    }

    /** The phone was unlocked for the first time since it started. */
    fun unlocked() {
        run({ safety.unlocked() }, {})
    }

    /** The held connection should be open: the phone reports to a box. */
    fun channelWanted(): Boolean = reporter.isActive()

    /** A new held connection loop, for ChannelService's thread; the box asking means a check-in at once. */
    fun channelLoop(): ChannelLoop =
        ChannelLoop(
            BoxChannel(store, channelLink),
            { channelWanted() },
            { schedule.reportAtOnce() },
            { work.execute { logFailure(tunnelWatch::requestFailed) } },
        )

    /** The location service has a fresh position for a Locate now. */
    fun located() {
        schedule.reportAtOnce()
    }

    /** A parent's recent messages for the Messages card (internal #532), newest first. */
    fun messages(): List<PhoneMessage> = messages.recent()

    /** The child opened or dismissed these messages; `done` runs on the main thread after. */
    fun messagesRead(ids: Collection<Long>, done: () -> Unit) {
        run({ messages.read(ids) }, { done() })
    }

    /** The screen time alarm went off; `done` runs on the main thread after. */
    fun screenTimeDue(done: () -> Unit) {
        enforce({ applyScreenTime() }, { done() })
    }

    /** The child tapped "Ask for more time"; `done` gets the failure, or null, on the main thread. */
    fun askForTime(packageName: String?, done: (Throwable?) -> Unit) {
        run(
            {
                val enrolment = checkNotNull(store.load()) { NOT_ENROLLED }
                limits.ask(enrolment, packageName, System.currentTimeMillis())
            },
            done,
        )
    }

    /**
     * "Check in now": one full report right away, fetching everything fresh
     * and checking for an app update; the schedule's timing stays as it
     * was. False when it's ignored
     * (one is running or just ran); otherwise `done` runs on the main
     * thread after, and the status shows how it went.
     */
    fun checkIn(done: () -> Unit): Boolean {
        if (!checkIns.tryStart()) {
            return false
        }

        run(
            {
                try {
                    schedule.reportFullyNow()
                } finally {
                    checkIns.finish()
                }
            },
            { done() },
        )
        return true
    }

    /** The child's apps by approval, from the list last received (internal #455). */
    fun appStatuses(): AppStatuses = AppStatuses.of(approvalStore.list(), inventory.apps())

    /** The child's reminder choices (internal #717). */
    fun reminders(): Reminders = reminderStore.reminders()

    /** The phone's settings keep the reminders from showing or making a sound. */
    fun remindersSilenced(): Boolean = reminderNotices.silenced()

    /** The child turned a reminder on or off; the alarm for the next one follows. */
    fun remind(lead: ReminderLead, on: Boolean) {
        enforce(
            {
                reminderStore.save(reminderStore.reminders().with(lead, on))
                applyScreenTime()
            },
            {},
        )
    }

    fun timeToday(): TimeToday = limits.today(System.currentTimeMillis())

    fun status(): PhoneView =
        PhoneView(
            owner = policy.isOwner(),
            enrolment = store.load(),
            protectionOn = policy.lockdown() && tunnel.isUp(),
            lastReportAtMs = log.lastSentAtMs(),
            lastError = log.lastError(),
            updateError = log.updateError(BuildConfig.VERSION_CODE.toLong()),
            recoveryLockedForMs = recovery.lockedForMs(),
            parentUnlocked = parent.isOpen(),
            dozeExempt = phoneStatus.dozeExempt(),
            locationShared = location.sharing(),
            bypass = bypass.current(),
        )

    /** The recovery code the setup page shows, the same until an enrolment succeeds. */
    fun setupCode(): RecoveryCode = setup.code()

    /** The parent typed the setup page's code back; true when it matches. */
    fun confirmSetupCode(typed: String): Boolean = setup.confirm(typed)

    fun enrolling(): Boolean = setup.running()

    /** What the last enrolment failed with, once. */
    fun takeEnrolFailure(): Throwable? = setup.takeFailure()

    /** With the confirmed setup code; `done` runs on the main thread after, and only when it started. */
    fun enrol(code: EnrolmentCode, done: () -> Unit): SetupEnrolment.Start =
        setup.start { recoveryCode ->
            run(
                {
                    enroller.enrol(code, recoveryCode)
                    schedule.reportSoon()
                    startChannel()
                },
                { failure ->
                    setup.finish(failure)
                    done()
                },
            )
        }

    fun finishSetup(done: (Throwable?) -> Unit) {
        run({ setSetupFinished(true) }, done)
    }

    /** A code is being checked: another tap meanwhile isn't a try. */
    fun checkingCode(): Boolean = parent.isChecking()

    fun checkRecoveryCode(code: RecoveryCode, done: (RecoveryVault.Outcome) -> Unit) {
        checkUnlock(UnlockCode.RECOVERY_CODE, { recovery.check(code) }, done)
    }

    fun checkParentCode(code: ParentCode, done: (RecoveryVault.Outcome) -> Unit) {
        val tappedAtMs = System.currentTimeMillis()

        checkUnlock(UnlockCode.PARENT_CODE, { recovery.check(code, tappedAtMs) }, done)
    }

    /** Opens Parent options for the right code, unless the parent left meanwhile. */
    private fun checkUnlock(
        kind: UnlockCode,
        check: () -> RecoveryVault.Outcome,
        done: (RecoveryVault.Outcome) -> Unit,
    ) {
        val visit = parent.startCheck() ?: return

        codeChecks.execute {
            var outcome: RecoveryVault.Outcome = RecoveryVault.Outcome.Unchecked

            logFailure {
                if (parent.isCurrent(visit)) {
                    outcome = check()
                }
            }

            parent.finishCheck(visit, kind.takeIf { outcome is RecoveryVault.Outcome.Accepted })
            main.post { done(outcome) }
        }
    }

    /** Also when the app is left: a code still being checked, or a change still waiting, then does nothing. */
    fun closeParentOptions() {
        parent.close()
    }

    /** What a parent can change here right now; only meaningful while Parent options are open. */
    fun rightNow(): RightNow {
        val nowMs = System.currentTimeMillis()
        val offUntil = overrides.screenTimeOffUntil(nowMs)
        val period = screenTime.periodAt(nowMs)?.takeIf { offUntil == null }

        return RightNow(
            hold = parentHold.hold(),
            period = period?.let { RightNow.Period(it.bedtime, it.endMs) },
            screenTimeOffUntilMs = offUntil,
            time = limits.today(nowMs),
            singleApp = singleApp.current()?.packageName,
        )
    }

    /** A parent adds time on the phone (`packageName` null: the whole phone), for today. */
    fun addTimeOnPhone(packageName: String?, minutes: Int, done: (Throwable?) -> Unit) {
        parentChange(done) { nowMs ->
            overrides.addTime(limits.dayAt(nowMs), packageName, minutes, nowMs)
            limits.apply(nowMs)
        }
    }

    /** A parent ends the pause or lock on the phone. */
    fun endHoldOnPhone(done: (Throwable?) -> Unit) {
        parentChange(done) { nowMs -> parentHold.end(nowMs) }
    }

    /** A parent turns bedtime and downtime off on the phone until `untilMs`. */
    fun screenTimeOffOnPhone(untilMs: Long, done: (Throwable?) -> Unit) {
        parentChange(done) { nowMs -> screenTime.turnOff(untilMs, nowMs) }
    }

    /** Behind the parent code; acts at once, then tells the box as soon as it can. */
    private fun parentChange(done: (Throwable?) -> Unit, change: (Long) -> Unit) {
        enforce(
            asParent {
                change(System.currentTimeMillis())
                schedule.reportSoon()
            },
            done,
        )
    }

    /** `task` for the parent who tapped now: it fails once they left, however long it waited. */
    private fun asParent(task: () -> Unit): () -> Unit {
        val visit = parent.visit()

        return {
            parent.require(visit)
            task()
        }
    }

    /** The newest emergency bypasses, for Parent options. */
    fun bypasses(): List<Bypass> = bypass.recent()

    /** A parent turns on the emergency bypass for `forMs` from now (null: until the box answers again). */
    fun startBypass(forMs: Long?, done: (Throwable?) -> Unit) {
        enforce(
            asParent {
                val code = parent.code()
                val enrolment = checkNotNull(store.load()) { NOT_ENROLLED }
                bypass.start(enrolment, forMs, code)
            },
            done,
        )
    }

    /** A parent turns OptiGate's filtering back on before the bypass ends by itself. */
    fun endBypassOnPhone(done: (Throwable?) -> Unit) {
        enforce(
            asParent {
                val enrolment = checkNotNull(store.load()) { NOT_ENROLLED }
                bypass.end(enrolment, Bypass.Ending.ON_PHONE)
            },
            done,
        )
    }

    /** Single-app mode while it is on (internal #716), or null. */
    fun singleApp(): SingleApp? = singleApp.current()

    /** The apps the phone can be pinned to: on the launcher, not paused, and not this app or the dialer. */
    fun singleAppChoices(): List<InstalledApp> {
        val launchable = inventory.launchable()
        val left = pauses.paused() + allowed.calls()

        return inventory.apps()
            .filter { it.packageName in launchable && it.packageName !in left }
            .sortedBy { it.label.lowercase() }
    }

    /** A PIN, pattern or password is set; single-app mode needs one. */
    fun screenLockSet(): Boolean = lockTask.screenLockSet()

    /** The phone's owner starts single-app mode; SingleAppActivity then pins it. */
    fun startSingleApp(packageName: String, done: (Throwable?) -> Unit) {
        enforce({ singleApp.start(packageName) }, done)
    }

    /** The pinned screen didn't open: the mode ends at once. */
    fun singleAppNotPinned() {
        enforce({ singleApp.end(SingleApp.Ending.STOPPED) }, {})
    }

    /** The owner ended it with the phone's own PIN or fingerprint. */
    fun endSingleAppOnPhone(done: (Throwable?) -> Unit) {
        enforce({ singleApp.end(SingleApp.Ending.ON_PHONE) }, done)
    }

    /** A parent ends it in Parent options. */
    fun endSingleAppByParent(done: (Throwable?) -> Unit) {
        parentChange(done) { singleApp.end(SingleApp.Ending.PARENT) }
    }

    fun allowAccountChanges(done: (Throwable?) -> Unit) {
        run(asParent { setSetupFinished(false) }, done)
    }

    fun removeManagement(done: (Throwable?) -> Unit) {
        run(
            asParent {
                removal.onPhone()
                parent.close()
            },
            done,
        )
    }

    private fun restoreProtection() {
        if (removal.resume()) {
            return
        }

        val enrolment = store.load() ?: return

        if (policy.isOwner()) {
            protection.apply(enrolment)

            // Alarms don't survive a restart, and a period may have started meanwhile.
            screenTime.apply(System.currentTimeMillis())
            limits.apply(System.currentTimeMillis())
            parentHold.apply()
            singleApp.restarted()
            location.apply()
            debugging.apply()
            safety.apply()
            startChannel()
        }
    }

    private fun startChannel() {
        if (reporter.isActive()) {
            channelStarter.start()
        }
    }

    private fun applyScreenTime() {
        if (store.load() != null && policy.isOwner()) {
            screenTime.apply(System.currentTimeMillis())
        }
    }

    private fun applyLimits() {
        if (store.load() != null && policy.isOwner()) {
            limits.apply(System.currentTimeMillis())
        }
    }

    private fun setSetupFinished(finished: Boolean) {
        val enrolment = store.load() ?: return
        store.save(enrolment.withSetupFinished(finished))

        if (finished) {
            policy.lockAccounts()
        } else {
            policy.allowAccountChanges()
        }
    }

    /** Starts a look for new media on the work thread; a failure before it starts still ends the job. */
    private fun safetyLook(done: () -> Unit, look: () -> Unit) {
        work.execute {
            try {
                look()
            } catch (e: RuntimeException) {
                Log.w(TAG, "safety scanning: look failed to start", e)
                done()
            }
        }
    }

    /** A judge for one round of texts, or null without the word list. */
    private fun messageJudge(): MessageJudge? =
        wordList.list?.let { MessageJudge(modelCheck(), it, safetyStore.off()) }

    /** Null while the app's model manifest can't be read. */
    private fun modelCheck(): ModelCheck? =
        try {
            ModelCheck(modelAssets.manifest(), modelAssets, modelStore)
        } catch (e: RuntimeException) {
            Log.w(TAG, "safety scanning: the app's model manifest can't be read", e)
            null
        } catch (e: java.io.IOException) {
            Log.w(TAG, "safety scanning: the app's model manifest is missing", e)
            null
        }

    /** A scanner for one run, or null while the app's model manifest can't be read. */
    private fun safetyScanner(): SafetyScanner? {
        val check = modelCheck() ?: return null
        val rule = VerdictRule(CautionLevel.DEFAULT, VerdictRule.SCENE_THRESHOLD, safetyStore::off)

        return SafetyScanner(
            appContext, mediaIndex, hiddenMedia, check, ContentHash(keystore), PhotoDecoder(),
            rule, UploadCheck(),
            wordList.list?.let { PictureReader(check, it, safetyStore::off) },
            CloserLook(rule, CautionLevel.DEFAULT),
            mediaFinder::known,
        )
    }

    /** Runs `task` on the work thread and hands its failure, or null, to `done` on the main thread. */
    private fun run(task: () -> Unit, done: (Throwable?) -> Unit) {
        work.execute { runAndReport(task, done) }
    }

    /** Like run, on the enforcement thread under PhoneChanges: `task` must not talk to the box. */
    private fun enforce(task: () -> Unit, done: (Throwable?) -> Unit) {
        enforcement.execute { runAndReport({ changes.holding(task) }, done) }
    }

    private fun runAndReport(task: () -> Unit, done: (Throwable?) -> Unit) {
        val failure = logFailure(task)

        main.post { done(failure) }
    }

    private fun logFailure(task: () -> Unit): Throwable? =
        try {
            task()
            null
        } catch (e: Exception) {
            Log.w(TAG, "task failed", e)
            e
        }

    private companion object {
        const val TAG = "OptiGate"
        const val UPDATE_FILE = "update.apk"
        const val MODELS_FOLDER = "models"
        const val QUEUE_FOLDER = "safety-queue"
        const val NOT_ENROLLED = "This phone isn't enrolled."

        /** About 20 photos of the setup scan: a new photo waits no longer than this. */
        const val SETUP_SLICE_MS = 30_000L
    }
}
