# OptiGate app (Android)

The app that protects a child's phone away from home as its Android device
owner (the internal design notes).
It keeps a tunnel to the box always on with lockdown, reports to the box
every few minutes, installs the box's CA certificate, and blocks removing
itself, other VPNs, factory reset from Settings, safe mode, extra users and
profiles, installing apps from outside the phone's own stores, and USB
debugging. A parent removes it from the dashboard
(Remove management) or, without the box, with the phone's parent code
(6 digits, from the dashboard or an authenticator app) or its recovery code.

Package: `org.optigate.app`. Android 11 (API 30) or later.

## Layout

| Path | What it is |
|---|---|
| `app/src/main/java/org/optigate/app/core/` | Plain Kotlin, unit-tested on the JVM: the enrolment QR code, request signing, the request clock, the recovery code, the parent code and their lockout, the heartbeat, the tunnel settings, the CA pin |
| `app/src/main/java/org/optigate/app/device/` | Android: Keystore keys, the device-owner policy, the tunnel, the box connection, enrolment, reports, removal, safety scanning's media watch and models (`SafetyModels`, `ModelCheck`) |
| `app/src/main/java/org/optigate/app/ui/` | The screen's building blocks in Material 3: cards, banners, collapsible app groups with the apps' icons and Play Store links, Today's time with Ask for more time (`ui/TimeCard.kt`, from `core/TimeToday.kt`), themed with the Kids Dashboard's colors (`res/values/colors.xml`, `values-night/` for dark mode) |
| `app/src/main/java/org/optigate/app/` | The application (`OptiGateApp`), the screen (`MainActivity`, laid out by `Page`), the receivers (boot, reports, limits, screen time, messages, texts, install and uninstall results, debugging, device admin), the services (`ChannelService`, the held connection to the box; `LocationService`; `TextScreenService`, the accessibility service that reads a conversation) and safety scanning's jobs (`SafetySetupJob`, `SafetyTriggerJob`, `SafetySweepJob`) |
| `app/src/main/assets/safety/` | The word list safety scanning's filter uses, with its licenses. The models are not in the repository: the build fetches them into `app/build/safety-models/models` and checks each against `safety-models/shipped.json` (`app/build.gradle.kts`) |
| `app/src/test/` | The JVM unit tests (`core/`, and `device/` for the safety-scanning storage and models) and two throwaway test certificates in `resources/` |
| `app/src/debug/`, `app/src/testDebug/` | The #534 spike (`spike/`), in debug builds only, and its tests; how to run it is in the internal experiment notes |
| `build.gradle.kts`, `settings.gradle.kts`, `gradle/` | The build, with every dependency's checksum verified (`gradle/verification-metadata.xml`) |

The box's side is `dashboard/managed_api.py`; the protocol is in
`docs/dashboard/api.md` ("Managed phones").

## Security choices

- **Keys stay on the phone.** The request-signing key is a P-256 key made in
  the Keystore (StrongBox when there is one) and can't be exported. The
  Keystore has no Curve25519 the tunnel library can use, so the tunnel key
  is made in the app and kept encrypted under an AES key that stays in the
  Keystore. Only public keys are sent at enrolment.
- **The box is pinned.** The QR code carries the CA certificate's SHA-256.
  At enrolment the app fetches the public `/ca-cert` over an unchecked
  connection, uses it only if its fingerprint matches and the server's own
  certificate is signed by it, and from then on trusts that CA and no
  other, the phone's own CAs included (`device/CaBootstrap.kt`,
  `device/PinnedTrust.kt`).
- **The recovery code** is made on the phone and shown once, with
  screenshots blocked. The app keeps only an HMAC of it under a Keystore
  key. Ten wrong codes lock it for an hour, each lockout after that twice
  as long, counted in time since boot, which a child can't set
  (`core/CodeTries.kt`).
- **The parent code** is RFC 6238 (HMAC-SHA1, six digits, 30
  seconds). The box sends its secret at enrolment and the app imports it
  into the Keystore as an HMAC key (`device/ParentCodeKey.kt`). A code
  works once; wrong ones count against the recovery code's lockout.
- **It checks in seconds after Wi-Fi or mobile data comes back**, and
  tells the box how many check-ins failed in between, and why (`device/ReportSchedule.kt`, `core/MissedReports.kt`).
- **A parent can change things on the phone itself** behind the parent
  code, with no signal: add time, end a pause or lock, turn bedtime or
  downtime off for a while (Parent options, Right now;
  `device/PhoneOverrides.kt`). The box hears at the next report.
- **Android Auto skips the tunnel** (`core/OutsideApps.kt`), or it refuses to
  start. See docs/features/away-from-home.md, "Apps outside the tunnel".
- **An emergency bypass, behind the parent code** (`device/EmergencyBypass.kt`):
  when the box is down, a parent can lift lockdown from Parent options until
  the box is back or for 1, 4 or 12 hours. The tunnel then routes only the
  box's home and tunnel addresses and DNS goes to Cloudflare for Families; a timed bypass
  ends on its own alarm even with the box still down. Every start and end is
  in the phone's log and, from the heartbeat, in the box's Events. See
  docs/features/away-from-home.md, "Emergency bypass".
- **It starts before the first unlock**: the boot receiver,
  the alarms and the VPN service are Direct Boot aware and every setting
  is in device-protected storage (`device/DeviceStorage.kt`), so a phone
  that restarts by itself is protected and online again without anyone
  unlocking it.
- **Debug builds don't block USB debugging**, so a test phone can take a new
  build over USB. Release builds do, except for the hour a parent opens it
  from the device page (`device/Debugging.kt`): the phone pins the
  end at most an hour after it hears of it, doesn't reopen it while the box
  repeats the same end, and locks again on its own alarm, without the box. See docs/features/away-from-home.md, "USB
  debugging for an hour".

## Build

GitHub builds it: `.github/workflows/android.yml` runs the unit tests and
lint on every pull request and merge that touches the app. Only a run
started by hand uploads the unsigned release APK, named
`optigate-unsigned-<run number>`, and GitHub keeps it for 1 day:

```bash
gh workflow run "Android app" --repo <private repository> --ref <branch>
```

Each APK is about 100 MB and the account's artifact storage is 0.5 GB, so
an APK from every push filled it. The run number is the
version code, so every build is newer than the last.

A run started by hand always uses GitHub's own runner, never the
self-hosted one: that one is kept between jobs, so a bad test package
could change the APK you sign. It costs a few billed minutes,
and with the artifact storage full its APK is lost.

On a machine with JDK 17, the Android SDK (platform 35) and Gradle 8.14:

```bash
python -I safety-models/fetch.py --where apk --out android/app/build/safety-models/models
cd android
gradle testDebugUnitTest assembleDebug
```

The first line puts safety scanning's models where the build takes them
([safety-models/README.md](../safety-models/README.md)); it needs
a GitHub token that can read this repository (`gh auth login`), and CI
does the same. The build refuses to run without them, or with a file that
isn't the one `safety-models/shipped.json` pins.

### Versions

A build is `0.1.<run number>`, unless it is given a release version: `-Poptigate.version=2.0.0` numbers the app like the release,
version code major × 10000 + minor × 100 + patch (20000), far above any
0.1.N build (`ReleaseVersion` in `app/build.gradle.kts`). A release tag
`vX.Y.Z` pushed to the public repository builds that APK on GitHub's
hosted runners and puts it, with its SHA-256, on a **draft** release of
that tag; the owner adds the notes and publishes it
(publishing). Households sign it with their
own key ([app signing guide](../docs/features/app-signing.md)). A tag in
the private repository builds nothing.

A run started by hand with a version builds the same APK to try it
(`gh workflow run "Android app" -f version=2.0.0`). Never upload such a
build to a box that takes 0.1.N builds: the box only takes a higher
version, so every 0.1.N build after it would be refused until the app is
removed from the box.

### Dependency checksums

`gradle/verification-metadata.xml` holds the SHA-256 of every library and
plugin the build downloads; Gradle refuses any file that doesn't match.
The checksums were taken from Maven Central and Google's Maven over HTTPS
on first download, so they catch a file changed later, not one that was
already bad then. Some entries are for Linux only (aapt2), as CI runs on
Linux.

After changing a dependency or a plugin, regenerate it from an empty
Gradle cache (a warm cache misses parent and BOM files), then build again
from an empty cache to check:

```bash
gradle --write-verification-metadata sha256 --rerun-tasks testDebugUnitTest lintRelease assembleRelease
```

Read the diff before committing: every new or changed entry is a library
the app will trust.

## Signing (the owner's PC)

A household that installs a public release follows the
[app signing guide](../docs/features/app-signing.md) instead: the same
steps, for Windows and for a Mac or Linux, starting from the release's APK.

The release key never goes on the box, in the repository or on GitHub.
Android refuses an update signed with a different key, so a lost key means
setting every phone up again, and a stolen one is the top risk in the
design's threat model. Keep a backup offline.

Once, with the JDK's `keytool`:

```bash
keytool -genkeypair -keystore optigate-release.jks -alias optigate -keyalg RSA -keysize 4096 -validity 10000 -dname "CN=OptiGate"
```

For each build, with the Android build tools (`zipalign`, `apksigner`):

```bash
gh run download <run id> --repo <private repository> -n optigate-unsigned-<run number>
```

```bash
zipalign -p -f 4 app-release-unsigned.apk optigate-aligned.apk
```

```bash
apksigner sign --ks optigate-release.jks --ks-key-alias optigate --out optigate.apk optigate-aligned.apk
```

```bash
apksigner verify --print-certs optigate.apk
```

## Putting it on a phone

On a spare phone first, never a child's. A parent follows the phone setup
guide (Integrations > Away from home > Set up a phone,
docs/features/phone-setup.md): the setup kit it downloads runs every adb step
below for them, checks each one, and fixes an already managed phone's
permissions when run again. The steps by hand, for a developer (the device
page's Turn on, or "Manage this phone" on a device that already has the VPN):

1. If the child's account is supervised, stop supervision. `adb shell dpm
   list-owners` must show no owner.
2. Remove every account from the phone (Android refuses a device owner
   while accounts are signed in).
3. Turn on developer options and USB debugging.
4. `adb install optigate.apk`, then
   `adb shell dpm set-device-owner org.optigate.app/.AdminReceiver`, then
   `adb shell appops set org.optigate.app GET_USAGE_STATS allow` (usage
   access, for daily limits), then
   `adb shell dumpsys deviceidle whitelist +org.optigate.app` and
   `adb shell cmd appops set org.optigate.app RUN_ANY_IN_BACKGROUND allow`
   (no battery optimization, so deep sleep doesn't hold its reports back),
   then `adb shell appops set --uid org.optigate.app MANAGE_EXTERNAL_STORAGE allow`
   (all-files access, for safety scanning's hidden folders; see Safety
   scanning below), then
   `adb shell pm grant org.optigate.app android.permission.WRITE_SECURE_SETTINGS`
   (so the app keeps its Google Messages readers on for checking texts;
   see Safety scanning below).
5. Open the app. Save the recovery code it shows in the password manager
   and on paper, type it back from the saved copy (the app refuses to scan
   until it matches), and scan the code from Turn on on the device page, with the
   phone on the home Wi-Fi. If the code on screen changes (the app
   restarted), save the new one: only the code shown at the scan works.
6. The app sets the policy, turns USB debugging off, starts the tunnel with
   always-on and lockdown, installs the CA and reports to the box.
7. Add the child's account back (Add account opens Android's screen for
   it), then tap Finish setup: accounts are locked from then on.
8. If the app shows Let OptiGate run in the background, tap it and Allow.
   That's the phone's battery optimization for OptiGate, if step 4 missed it.

Parent options in the app allow account changes again or remove
management without the box. They open with the parent code: on the
device page, Show parent code (admin password, at home), or Add to an
authenticator app there once. The recovery code works too.

## Updates

Sign each new build as above and upload it on Integrations > Away from
home > OptiGate app, at home. CI numbers every build, so its version is
always higher. Each check-in's policy names the version on offer, so a
phone downloads it at its next check-in (Check in now does it at once),
4 MB at a time, and installs it silently; the device page shows each
phone's version. From 0.1.200 the box must be updated first: an older box
can't serve the file in pieces.
The first upload sets the signing key the box accepts, so upload only
builds signed with the release key.

The phone takes an update its free storage has room for (`core/UpdateRoom`). One it can't take is on the app's screen, and the next
check-in tells the box which and why: it's in Events and on the device
page. A phone on 0.1.92 or older refuses anything over 60 MB, and one
before #599 anything over 200 MB, without telling the box: install a newer
app over USB there once (`adb install -r`).

## Install approvals

When the phone's person has install approvals on (the device page's
Manage card), the app reports the phone's launchable apps after each
change and once a day, and keeps a copy of the child's list for when it
is offline. An app the list doesn't decide is paused until a parent
approves it; one a parent turned down is paused, then uninstalled, or
hidden when it came with the phone, and removed again if it comes back. The child gets a
notification either way. Apps Android won't pause (the launcher, the
dialer, the installer, this app) are reported as always allowed, until
that app is installed again. Turning
approvals off, or removing management, brings every paused or hidden app
back.

## Bedtime and downtime

The heartbeat's policy carries the screen time plan's version; when it
changes, the app fetches the next two weeks of bedtime and downtime
periods and keeps them, with an exact alarm for each start and end, so a
period begins on time with no signal. At bedtime every launchable app is
paused except the default dialer and texting app, a clock that came with
the phone, this app, apps Android won't pause, and the person's bedtime
apps; in downtime, the schedule's apps are paused. A schedule set to
"Only these apps work" sends its period an `only` list: every
app but those and calls (the default dialer and this app; no texting or
clock) is paused, apps installed later too, as a parent's Lock does. An
ongoing notification says until when, and names what still works when
only some apps do. Install approvals and screen time share
pausing: an app comes back only when neither wants it paused. The date,
time and time zone are set to automatic and locked, so moving the clock
gains nothing.

## Daily limits

The heartbeat's policy carries the limits' version; when it changes, the
app fetches the person's minutes a day for the next two weeks and per-app
minutes, and keeps them. It counts the time each launchable app is open
from Android's usage events since midnight in the household time zone
(the always-allowed apps never count, nor apps Android won't let it
pause, such as Settings and the Play Store), recounts every minute while the
screen is on, and after each heartbeat sends its minutes to the box,
which answers with the person's other phones' minutes, extra time and
requests. When the day's time is used up the phone pauses like bedtime
until midnight; an app at its own limit is paused alone. The child is
reminded before it runs out (Reminders, below), and the limit notice has
Ask for more time, which
reaches the parents while the phone has signal; it shows the answer.
Usage access is granted over USB at setup; if someone turns it off in
Settings, the phone can't count, so it pauses as if the time were used
up, and the device page shows it.

## Reminders

The child is reminded, with a sound, 15, 5 and 1 minute before bedtime or
downtime starts, before downtime ends, and before the day's time or an
app's runs out. Nothing comes before bedtime ends, when the
child may be asleep, nor for downtime that pauses
nothing on this phone. The Reminders card turns each of the three off;
the choices stay on the phone (`ReminderStore`) and change nothing else.

- **Bedtime and downtime:** `TimePlan.changeAhead` names the next change
  each time screen time is applied, and the screen time alarm is set for
  the next reminder as well as the next start or end: one alarm, no
  signal needed. A change a parent moves is another change, so its
  reminders start over; one that no longer comes takes its notice along.
- **Daily limits:** checked at the minute's count, so only with the screen
  on. A limit gets only the reminders shorter than it (a 10-minute limit:
  5 and 1), and time a parent adds brings back the ones ahead again.
- **Once each:** what was given is kept (`RemindersTold`), also over a
  restart. Each reminder replaces the last one of its kind.
- **Their own notification channel,** which pops up and sounds. Android
  locks it on for a managed phone (seen on Android 15), but its sound can
  be set to None in Android's settings; the card then says so.
- Schedules that only block categories are not in the phone's plan, so
  they have no reminders.

## Pause and lock

A parent can pause or lock a phone from its device page, from anywhere. The heartbeat's policy carries `hold`: `pause` pauses
every app bedtime pauses (calls, texts, the clock and the person's
bedtime apps keep working), `lock` pauses everything but the default
dialer, and null ends it. The phone keeps the last one it heard
(`ParentHold`, `HoldStore`) through restarts and with no signal, holds a
new install back at once, and shows an ongoing notice. It takes effect at
the next check-in, within five minutes, or at once if the child taps
Check in now. Emergency calls always work.

## Single-app mode

The phone's owner pins the phone to one app before handing it to a
younger child, from the app's "Hand over one app" card. It needs
a screen lock, and isn't a parent control: no parent turns it on.

- **While it's on** (`SingleAppMode`, `LockTask`): Android's lock task
  mode allows only that app, the default dialer, this app and the system
  apps a call passes through (`AlwaysAllowed.whilePinned`: the one that
  places a dialled call, such as Android's Telecom, and the in-call
  screen, such as Samsung's), with no notifications, recent apps, power
  menu or lock screen. Samsung's forced restart (Volume Down and the side
  key for about 10 seconds) still works. This app's
  single-app screen (`SingleAppActivity`) is the phone's home screen
  meanwhile (a HOME alias, enabled only then), so Back out of the app and
  Home land on it: open the app again, Call, or End. Calls always work.
  Protection, approvals, limits, scanning and location carry on as usual.
- **It has no timer.** It ends with the owner's PIN or fingerprint
  (Android's own prompt, on the single-app screen), a parent's code
  (Parent options, "Right now", reached from the single-app screen), the
  device page's End (the policy's `single_app_end`: the start of the one
  to end, so an old ask never ends a newer one), a restart, or when
  the app is paused: a parent's pause or lock, bedtime, downtime or a
  limit. Ended from the dashboard or by a pause, the screen locks, so the
  younger child is left at the phone's lock screen.
- **The heartbeat** carries `single_app`: the one on, or the last that
  ended, with how (`phone`, `parent`, `dashboard`, `paused`, `stopped`,
  `removed`).
- **Checked on the emulator** (no mobile service there): calls connecting
  and Samsung's own buttons are left for a real phone.

## Safety scanning

Turned on per phone on its device page, at home only (design, section 13 for each slice as
built). The heartbeat's policy carries
`safety_scan`; the box wakes the phone over its held connection, so it
hears within seconds. While it's on, the app as device owner grants
itself the media permissions (`MediaAccess`), locked so the child can't
revoke them or narrow them to selected photos; while it's off it denies
them. Every start and check-in applies the switch again (`SafetyScan`),
and every heartbeat says how it stands (`safety_state`): `waiting`
(a model isn't ready yet), `scanning`, `no_permission` (a grant, or an actual
read of the media index, failed), `degraded` with `no_all_files` or
`model_failed`, or `off`. The child is never told.

**Finding new photos and videos** (metadata only, nothing is
opened here). While scanning is on, `MediaWatch` wakes `MediaFinder`
from an observer on the media index (while the process lives), a
content-trigger job (`SafetyTriggerJob`), watchers on the hidden folders,
a 15-minute sweep (`SafetySweepJob`) and the first unlock after a restart
(`BootReceiver`). Each look compares the index's rows changed since the
ledger's generation (`IndexReconciliation`) and, with all-files access,
the files in hidden folders (`.nomedia`, or a name starting with a dot:
`HiddenMedia`, `HiddenReconciliation`). A row counts once it's finished
(not pending, size above 0), a hidden file once it's unchanged in two
looks. A found item that leaves the index is held a minute (`GoneHold`):
Samsung's Gallery moves a deleted photo to its Recycle bin, a dot folder,
where it's found again and stays to check; otherwise it was deleted before
it could be checked. The ledger (`SafetyLedger`, SQLite in
credential-encrypted storage, so only after the first unlock) is deleted
when scanning is turned off, before the media access goes: Android ends
the app's process the moment that access is taken away. What was on the phone before scanning was
turned on isn't new. The heartbeat adds counts only: `safety_waiting`,
`safety_oldest_found_ms` and `safety_vanished`.

**The flagged photos that are sent**. `SafetyScanner` hands a
photo flagged for weapons or drugs, and only those, from the bytes it
checked to `UploadCheck`: it must be one plain JPEG or PNG
(`JpegStripper`, `PngStripper`, the same list as the box's
`dashboard/services/plain_photo.py`), its metadata is left out, and what
is left is scored again, turned upright. Both nudity models calling it
sexual there takes the sexual path; one of them doubting it, or no longer
flagged, it isn't sent. `MediaFinder` seals it
(`PhotoVault`: its own key, wrapped by one in the Keystore) before its
alert is kept, and `PhotoUploader` sends it once the box holds the alert,
in parts of 256 KB, one request at a time. The sealed copy goes once the
box has it or refuses it for good, when scanning is turned off, or after
72 hours, which is an alert of its own. A sexual verdict has no photo to
hand on: the types don't allow it.

**All-files access** can't be granted or locked by a device owner, and
the child could turn it off under Settings > Apps > Special app access >
All files access. The heartbeat then says `degraded`, `no_all_files`.
To give it again, open USB debugging for an hour on the device page, connect the phone and run:

```
adb shell appops set --uid org.optigate.app MANAGE_EXTERNAL_STORAGE allow
```

`--uid` matters: switching it off in Settings sets the app's uid mode,
which the package mode (the same command without `--uid`) doesn't undo.

**Texts** come with the same switch. The device owner grants
and locks the SMS and contacts permissions while it's on. Texts in the SMS
database (plain SMS and MMS, both ways) are read from it; RCS texts aren't
there, so the app reads Google Messages' open conversation and its
conversation notifications through an accessibility service limited to
that app (never the typing box). A device owner can't turn it on; with
`WRITE_SECURE_SETTINGS` (setup step 4) the app turns it on itself and
puts it back within 15 minutes if the child switches it off. Without it
the heartbeat says `degraded` and `no_screen`; to give it, open USB
debugging for an hour on the device page, connect the phone and run:

```
adb shell pm grant org.optigate.app android.permission.WRITE_SECURE_SETTINGS
```

## Not yet

- **Reset protection tied to a parent's account**
  (`setFactoryResetProtectionPolicy`): to test at the first child's
  switchover.
- **A replaced CA** (a new key, not a renewal): the app's pin no longer
  matches, so it can't reach the box until it is enrolled again. A renewed
  certificate with the same key keeps working and the app installs it.
- **Before the first unlock after a reboot** the app doesn't run (it isn't
  direct-boot aware), so the phone has no internet until it is unlocked.
- **App cloning** (Android 14's clone profile) has no public restriction
  to block it. To check on the spare phone whether the tunnel covers a
  cloned app.
