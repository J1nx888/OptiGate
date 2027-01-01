# Phone setup guide

How a parent puts the OptiGate app on a child's Android phone, and how to fix a phone the app already manages, with nothing but a computer, a USB cable and the dashboard. It is written for a parent, not a developer: no command is typed by hand. The dashboard shows the same steps at **Integrations > Away from home > Set up a phone**; keep the two in step.

**Source:** `spa/src/pages/devices/away/PhoneSetupGuidePage.tsx` (and its `guide.*` and `kit.*` strings in `spa/src/i18n/locales/en/away.json`), `dashboard/phone_setup/` (the kit's scripts), `dashboard/services/phone_setup_kit.py` (the zip), `GET /api/v1/away-from-home/app/setup-kit` in `dashboard/webapi/away_from_home.py`, `spa/src/pages/devices/ManagedPhone.tsx` (the device page's dialog), `spa/src/pages/devices/away/SetupKit.tsx`

**Related:** [Away from home](away-from-home.md) · [Safety scanning](safety-scanning.md) · `android/README.md` ("Putting it on a phone", the developer's version with each adb command)

## At a glance

- **The setup kit** is one zip from the dashboard (Integrations > Away from home > OptiGate app > **Download setup kit**, or the device page's setup dialog). It holds the app the box offers (`optigate.apk`), `app-version.txt`, the Windows script (`setup-phone.ps1`, started by double-clicking `Set up the phone (Windows).cmd`), the Mac and Linux script (`setup-phone.sh`) and `READ ME FIRST.txt`. There is no kit until an app has been uploaded (`managed.no_app`, 404).
- **The scripts do every computer step**: find or download Google's platform tools (adb, from `dl.google.com`, after asking), wait for the phone and explain each USB state, check the phone (no other manager, no accounts: only the account list counts, not the sign-in log under it, which still names removed accounts), install or update the app, make it the device owner, and give it the four things only a computer can: usage access, no battery optimization, all-files access and `WRITE_SECURE_SETTINGS`. Each is checked after it is set, and every phone answer goes to `setup-log.txt` beside the scripts.
- **Safe to run again.** On a phone OptiGate already manages, the same kit skips the device-owner step, installs the app only if the kit's version is newer, and gives the permissions back. That is the fix for the device page's "turn it on again from a computer" notices (usage access, all-files access, the screen reader, the notification reader), during an hour of USB debugging opened from the device page.
- **The parent still does on the phone what Android keeps for a person**: removing accounts, turning on USB debugging, tapping Allow, saving the recovery code, scanning the QR code, adding the account back.
- The QR code is made only when the parent reaches the scanning step (**Show the QR code** in the dialog), so the 15 minutes it lasts aren't spent on the earlier parts.
- While the QR code is shown, the dialog reads the device every 5 seconds (`ENROLMENT_CHECK_MS` in `spa/src/pages/devices/ManagedPhone.tsx`) and says when the phone is set up; closing it reads the device page again, so it shows the phone as it is.
- The app keeps the recovery code as typed back on its setup screen while the screen turns off and on (`ui/KeptText.kt`). The Parent options code field is never kept: on a protected phone a child could find a parent's code already typed in.

## The guide

What the dashboard page says, part by part. The scripts point at these part numbers ("guide part 3"), so renumbering means changing both scripts too.

**You need**

- Away from home turned on, with its public address and port set and that port forwarded by your router to the box (Integrations > Away from home).
- The OptiGate app uploaded on the Away from home page (OptiGate app), signed with your household's own key. The [app signing guide](app-signing.md) shows how; it is done once per release, not once per phone.
- The child's Android phone (Android 11 or newer), charged to at least half.
- A computer: Windows 10 or 11, a Mac, or Linux.
- A USB cable that carries data. The cable that came with the phone does; some cheap charging cables don't.
- The passwords for the accounts on the phone (the child's Google account, and a Samsung account on a Samsung), to sign back in at the end.
- About 45 minutes, at home, on the home Wi-Fi.

Nothing is deleted from the phone: apps, photos and files stay. Accounts are signed out and signed back in. Anything an app keeps only on its own account, like chat history in some messaging apps, should be backed up in that app first.

**Part 1. Stop Family Link supervision (only if the child's account uses it).** A phone has only one manager. Once OptiGate manages it, an account that Family Link supervises can't be added back: the phone keeps asking to allow supervision. So before you start, stop supervision in the Family Link app on the parent's phone (the child's profile > Account info > Stop supervision). Google allows that once the child is old enough (13 in the US). For a younger child, the supervised account can't go on the phone; in part 6, add a Google account that Family Link doesn't supervise instead, to get apps from the Play Store.

**Part 2. Remove every account from the phone.** Android lets an app manage a phone only when no account is signed in.

1. Open **Settings > Accounts and backup > Manage accounts** on a Samsung, or **Settings > Passwords & accounts** (on newer phones, **Passwords, passkeys & accounts**). If you can't find it, type "accounts" in the search box at the top of Settings.
2. Tap each account, then **Remove account**. Remove all of them: Google, Samsung, email and any others.
3. Also remove Secure Folder (Samsung), a private space, and any other user on the phone, if there are any. Search Settings for "Secure Folder", "private space" or "users".

**Part 3. Turn on USB debugging.**

1. Open **Settings > About phone**. On a Samsung, tap **Software information** too.
2. Tap **Build number** seven times. Enter the phone's PIN if it asks. The phone says developer mode is on.
3. Go back to Settings. **Developer options** is now at the bottom (on a Pixel, in **Settings > System**).
4. Open it, turn on **USB debugging**, and tap **OK**.
5. Plug the phone into the computer with the USB cable.

**Part 4. Run the setup kit on the computer.**

1. On the computer, open the dashboard: **Integrations > Away from home**, and in **OptiGate app** click **Download setup kit**.
2. Unpack it. Windows: right-click the downloaded zip file, choose **Extract All**, then **Extract**. Mac: double-click the zip file.
3. Start it.
   - Windows: double-click **Set up the phone (Windows)**. If Windows asks whether to run the file, click **Run**. If a blue box says "Windows protected your PC", click **More info**, then **Run anyway**.
   - Mac or Linux: open **Terminal** (on a Mac, press Command and Space, type Terminal, press Return). Type `bash` and a space, drag **setup-phone.sh** from the folder into the Terminal window, and press Return.
4. The first time, it asks to download Google's Android platform tools. Type **Y** and press Enter.
5. When the phone asks **Allow USB debugging?**, tick **Always allow from this computer** and tap **Allow**.
6. Follow the window. If it stops, it says what to change on the phone; do that and start it again. It is safe to run as many times as needed. When it says **All done on the computer**, the OptiGate app is open on the phone. Leave the cable in.

**Part 5. Connect the phone to OptiGate.**

1. Make sure the phone is on the home Wi-Fi.
2. The app shows a **recovery code**. Save it in your password manager and write it on paper. It frees the phone if OptiGate is ever gone. Type it back into the app from the saved copy. Stay on this screen in the app until you have scanned: leaving it makes a new code.
3. Then go to the dashboard on the computer: open **Devices** in the menu, then the phone. In its **Protect away from home** box click **Turn on** (or **Manage this phone**), then **Show the QR code**. The code works once, for 15 minutes; if it runs out, close the box and show a new one.
4. In the app, tap **Scan the code on the dashboard** and point the phone at the QR code. The app sets the phone up and turns USB debugging off by itself. The box on the dashboard checks every few seconds and says when the phone is set up; **Done** shows the phone's page as it is now.

If the recovery code on the phone changes before you scan (the app restarted), save the new one: only the code shown when you scan works.

**Part 6. Add the account back.**

1. In the app, tap **Add account** and sign in with the child's Google account (and the Samsung account on a Samsung).
2. Tap **Finish setup**. Accounts are locked from now on.
3. If the app shows **Let OptiGate run in the background**, tap it and choose **Allow**.

**Part 7. Finish.**

- Unplug the phone.
- Remove any other parental-control app from the phone the same day.
- Check the phone's page in the dashboard: protected, a recent report, and the app version.

**Fixing a phone that's already set up.** When the phone's page says something must be turned on again from a computer, or the phone can't take an app update by itself:

1. On the phone's page, in **USB debugging**, click **Turn on for 1 hour** (at home only).
2. Plug the phone into the computer and run the setup kit again (download a new one to get the newest app). It sees that OptiGate already manages the phone, skips what is done, and puts the permissions back. If the phone asks **Allow USB debugging?**, tap **Allow**.
3. The phone's page catches up within 15 minutes. USB debugging locks again by itself at the end of the hour.

**Problems**

| What you see | What to do |
|---|---|
| The setup kit doesn't download | Click **Download setup kit** again, or use another browser. Installing the OptiGate certificate on the computer (**System > Settings**, **Certificate**, **Download**) also stops it, but that computer then trusts every certificate the box makes, for any site. |
| The window keeps waiting for the phone, and the phone shows nothing | Try another cable (it must carry data) or another USB port. Check USB debugging is still on (part 3). On Windows with a Samsung, install Samsung's Android USB driver from developer.samsung.com, then plug the phone in again. |
| The phone never asks "Allow USB debugging?" | Unplug and plug in again with the phone unlocked. In Developer options, tap **Revoke USB debugging authorizations**, then plug in again. |
| "These accounts are still on the phone" | Remove each one it lists (part 2), then run the kit again. |
| "The phone has another user or a private space" | Remove Secure Folder, the private space or the other user (part 2, step 3), then run the kit again. |
| "Another app already manages this phone" | Stop Family Link (part 1). A phone from school or work, managed by its organization, can't be used. |
| Adding the account keeps asking to allow supervision | Family Link still supervises the account. Back out, remove the half-added account in Settings > Accounts if there is one, stop supervision (part 1), then tap **Add account** again. |
| "The phone is too full for the app" | Free some space (photos to a computer, unused apps), then run the kit again. |
| Linux: the phone shows as having no permissions | Install your distribution's Android udev rules (on Debian or Ubuntu, the `android-sdk-platform-tools-common` package), then plug the phone in again. |
| Windows: "running scripts is disabled on this system" | The computer is managed by an organization (a work or school laptop) that blocks scripts. Use another computer. |
| Anything else | `setup-log.txt` in the kit's folder has every answer the phone gave. |

## How it works

| Piece | What it does |
|---|---|
| `PhoneSetupKit` (`dashboard/services/phone_setup_kit.py`) | Built for the release `AppReleases.offer()` names; refuses with `managed.no_app` when there is none. Writes the zip with no top folder (Extract All names the folder after the zip), the scripts from `dashboard/phone_setup/` as they are, `app-version.txt` (`version_code=`, `version_name=`, CRLF), and the APK stored (it is compressed already). The `.sh` and `.cmd` entries carry Unix mode 755 so a Mac or Linux unzip keeps them runnable. |
| `GET /away-from-home/app/setup-kit` | Signed-in admin; a read, so allowed from away. Spools the zip to a temporary file and sends it as `optigate-phone-setup-<version>.zip`. |
| `setup-phone.ps1` / `setup-phone.sh` | The same six steps. Windows runs the PowerShell script through the `.cmd`, with `-ExecutionPolicy Bypass` for that one run, so no setting on the computer changes. The Mac and Linux script keeps to macOS's bash 3.2. Neither needs administrator rights: Google's tools go into the kit's folder. |
| Line endings | `.gitattributes` keeps `*.cmd` and `*.ps1` CRLF (cmd.exe misreads a batch file with bare newlines) and `*.sh` LF. |

What each permission is for, and the adb command behind each step, is in `android/README.md`. The scripts check each grant with Android's own answer (`appops get`, `dumpsys deviceidle whitelist`, `dumpsys package`) rather than trusting the command's output.

## Tested

On Windows 11 with a Galaxy S23 Ultra: the fix-a-phone run, and a full setup by a parent following only this guide, after the phone's earlier management was removed. The Mac and Linux script hasn't been run on a real phone yet.

## Not done

- The kit doesn't install a Windows USB driver; the Problems table names Samsung's.
- The scripts aren't signed, so Windows SmartScreen and macOS may warn the first time; the guide says which button to press.
- Phones older than Android 11 can't run the app (`minSdk` 30).
