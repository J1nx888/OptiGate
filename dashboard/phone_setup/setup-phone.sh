#!/bin/bash
# OptiGate phone setup for Mac and Linux (docs/features/phone-setup.md); the
# same steps as setup-phone.ps1, which Windows runs. Puts the OptiGate app on
# an Android phone as its device owner, or, on a phone OptiGate already
# manages, gives the app back the permissions only a computer can give. Each
# step checks the phone first, so it is safe to run again.
#
# Run it from a terminal: type "bash " and drag this file into the window.
# Works with macOS's bash 3.2: no arrays of maps, no mapfile.

set -u

readonly PACKAGE="org.optigate.app"
readonly ADMIN="org.optigate.app/.AdminReceiver"
readonly STEPS=6
readonly PHONE_WAIT_SECONDS=300
readonly POLL_SECONDS=3

FOLDER="$(cd "$(dirname "$0")" && pwd)"
readonly FOLDER
readonly APK="$FOLDER/optigate.apk"
readonly VERSION_FILE="$FOLDER/app-version.txt"
readonly LOG="$FOLDER/setup-log.txt"
readonly TOOLS="$FOLDER/platform-tools"

ADB=""
STEP=0

# ---- What the parent reads, with a copy in the log -------------------------

screen_note() {
    printf '%s\n' "$1" >> "$LOG"
}

screen_say() {
    printf '%s\n' "$1"
    screen_note "$1"
}

screen_next() {
    STEP=$((STEP + 1))
    screen_say ""
    screen_say "Step $STEP of $STEPS: $1"
}

screen_good() {
    printf '  \033[32mOK\033[0m  %s\n' "$1"
    screen_note "  OK  $1"
}

screen_bad() {
    printf '  \033[33m!!\033[0m  %s\n' "$1"
    screen_note "  !!  $1"
}

screen_agree() {
    local answer
    printf '%s (Y = yes, N = no) ' "$1"
    read -r answer
    screen_note "$1 -> $answer"

    case "$answer" in
        ""|y|Y|yes|YES|Yes) return 0 ;;
    esac

    return 1
}

# Stops the setup: the message says what to change on the phone first.
screen_stop() {
    screen_say ""
    screen_bad "The setup stopped before it finished."
    screen_say "$1"
    exit 1
}

# ---- Google's adb: beside this script, already installed, or downloaded ----

tools_url() {
    case "$(uname -s)" in
        Darwin) printf '%s' "https://dl.google.com/android/repository/platform-tools-latest-darwin.zip" ;;
        *) printf '%s' "https://dl.google.com/android/repository/platform-tools-latest-linux.zip" ;;
    esac
}

tools_find() {
    if [ -x "$TOOLS/adb" ]; then
        ADB="$TOOLS/adb"
        return
    fi

    if command -v adb > /dev/null 2>&1; then
        ADB="$(command -v adb)"
        return
    fi

    tools_download
}

tools_download() {
    local zip="$FOLDER/platform-tools.zip"

    screen_say "This computer needs Google's Android platform tools to talk to the phone."
    screen_say "They are a small download from Google (dl.google.com) into this folder."
    if ! screen_agree "Download them now?"; then
        screen_stop "The setup needs Google's platform tools. Run it again when you are ready to download them."
    fi

    if ! curl --fail --location --silent --show-error --output "$zip" "$(tools_url)" >> "$LOG" 2>&1; then
        screen_stop "The download from Google failed. Check this computer is online, then run the setup again."
    fi

    if ! unzip -q -o "$zip" -d "$FOLDER" >> "$LOG" 2>&1; then
        screen_stop "The platform tools downloaded but would not unpack. Run the setup again."
    fi

    rm -f "$zip"
    ADB="$TOOLS/adb"
    screen_good "Downloaded Google's platform tools."
}

# ---- The one phone on the cable --------------------------------------------

phone_run() {
    local answer
    answer="$("$ADB" "$@" 2>&1 | tr -d '\r')"
    screen_note "> adb $*"
    screen_note "$answer"
    printf '%s' "$answer"
}

phone_shell() {
    # Word splitting on purpose: each command is a fixed string of plain words.
    # shellcheck disable=SC2086
    phone_run shell $1
}

# "device", "unauthorized", "offline", "none" or "several".
phone_state() {
    local lines count
    lines="$(phone_run devices | grep -E "^[^[:space:]]+	[^[:space:]]+")"
    count="$(printf '%s' "$lines" | grep -c .)"

    if [ "$count" -eq 0 ]; then
        printf 'none'
    elif [ "$count" -gt 1 ]; then
        printf 'several'
    else
        # The state's first word: Linux says "no permissions (...)".
        printf '%s' "$lines" | cut -f 2 | cut -d ' ' -f 1
    fi
}

phone_hint() {
    case "$1" in
        unauthorized) printf '%s' 'Unlock the phone. It asks "Allow USB debugging?": tick "Always allow from this computer" and tap Allow.' ;;
        several) printf '%s' 'More than one phone or tablet is plugged in. Unplug all but the one you are setting up.' ;;
        offline) printf '%s' 'The phone is not answering. Unplug the cable and plug it in again.' ;;
        no) printf '%s' 'This computer may not use the phone over USB yet (Linux). Install the Android udev rules the guide names under Problems, then plug the phone in again.' ;;
        *) printf '%s' 'Waiting for the phone. Plug it into this computer with a USB cable, unlock it, and check USB debugging is on (guide part 3).' ;;
    esac
}

# Each signed-in account as "name (kind)", one per line. Only lines that
# start with an account count: the report's event dump names removed ones too.
phone_accounts() {
    phone_shell "dumpsys account" \
        | grep -E '^[[:space:]]+Account \{name=' \
        | grep -oE 'Account \{name=[^,]+, type=[^}]+\}' \
        | sed -e 's/^Account {name=\(.*\), type=\(.*\)}$/\1 (\2)/' \
              -e 's/(com\.google)$/(Google account)/' \
              -e 's/(com\.osp\.app\.signin)$/(Samsung account)/' \
              -e 's/(com\.google\.android\.apps\.tachyon)$/(Google Meet)/' \
        | awk '!seen[$0]++'
}

# The app's version number on the phone, 0 when it isn't installed.
phone_app_version() {
    local version
    version="$(phone_shell "dumpsys package $PACKAGE" | grep -oE 'versionCode=[0-9]+' | head -n 1 | cut -d = -f 2)"
    printf '%s' "${version:-0}"
}

# ---- The steps, in the order Android needs them ----------------------------

setup_wait_for_phone() {
    local waited=0 told="" state

    while [ "$waited" -lt "$PHONE_WAIT_SECONDS" ]; do
        state="$(phone_state)"
        if [ "$state" = "device" ]; then
            screen_good "Found the phone: $(phone_shell "getprop ro.product.model")"
            return
        fi

        if [ "$state" != "$told" ]; then
            screen_say "$(phone_hint "$state")"
            told="$state"
        fi

        sleep "$POLL_SECONDS"
        waited=$((waited + POLL_SECONDS))
    done

    screen_stop "The phone did not answer in 5 minutes. Check the cable and USB debugging (guide part 3), then run the setup again."
}

# Sets MANAGED to 1 when OptiGate already manages the phone; stops when something must change on the phone first.
setup_check_phone() {
    local owners other accounts
    owners="$(phone_shell "dpm list-owners")"

    if printf '%s' "$owners" | grep -q "admin=$PACKAGE/"; then
        screen_good "OptiGate already manages this phone. This run fixes its permissions and updates the app if needed."
        MANAGED=1
        return
    fi

    other="$(printf '%s' "$owners" | grep -oE 'admin=[^/[:space:]]+/' | head -n 1 | sed -e 's/^admin=//' -e 's/\/$//')"
    if [ -n "$other" ]; then
        screen_stop "Another app already manages this phone ($other). If it is Family Link, stop supervision first (guide part 1). Then run the setup again."
    fi

    screen_good "No other app manages this phone."

    accounts="$(phone_accounts)"
    if [ -n "$accounts" ]; then
        screen_bad "These accounts are still on the phone:"
        printf '%s\n' "$accounts" | while IFS= read -r account; do
            screen_say "        $account"
        done
        screen_stop "Android only lets OptiGate manage a phone with no accounts on it. Remove every account in the phone's Settings > Accounts (guide part 2), then run the setup again."
    fi

    screen_good "No accounts are on the phone."
    MANAGED=0
}

setup_install() {
    local answer

    if [ "$(phone_app_version)" -ge "$KIT_VERSION" ]; then
        screen_good "The phone already has this version of the app or a newer one."
        return
    fi

    screen_say "Copying the app to the phone. This can take a minute or two."
    answer="$(phone_run install -r "$APK")"
    case "$answer" in
        *Success*)
            screen_good "Installed OptiGate $KIT_VERSION_NAME."
            return
            ;;
        *INSUFFICIENT_STORAGE*)
            screen_stop "The phone is too full for the app. Free some space on the phone, then run the setup again."
            ;;
        *UPDATE_INCOMPATIBLE*)
            screen_stop "A different copy of the OptiGate app is on the phone. Uninstall it in the phone's Settings > Apps, then run the setup again."
            ;;
    esac

    screen_stop "The phone refused the app. setup-log.txt in this folder has Android's answer."
}

setup_make_owner() {
    local answer
    answer="$(phone_shell "dpm set-device-owner $ADMIN")"

    case "$answer" in
        *Success*)
            screen_good "OptiGate now manages this phone."
            return
            ;;
        *accounts*)
            screen_stop "An account is still on the phone. Remove every account in the phone's Settings > Accounts (guide part 2), then run the setup again."
            ;;
        *users*)
            screen_stop "The phone has another user or a private space (on a Samsung, Secure Folder counts). Remove it in the phone's Settings, then run the setup again."
            ;;
        *"already set"*|*"already provisioned"*)
            screen_stop "Another app already manages this phone. If it is Family Link, stop supervision first (guide part 1), then run the setup again."
            ;;
    esac

    screen_stop "Android refused to let OptiGate manage the phone. setup-log.txt in this folder has Android's answer."
}

# Counts a failure in FAILED unless the phone's answer to $2 shows $3.
setup_check() {
    if phone_shell "$2" | grep -qF "$3"; then
        screen_good "$1"
        return
    fi

    screen_bad "$1 - the phone refused"
    FAILED=$((FAILED + 1))
}

setup_grant() {
    FAILED=0

    phone_shell "appops set $PACKAGE GET_USAGE_STATS allow" > /dev/null
    setup_check "Usage access, for daily limits" "appops get $PACKAGE GET_USAGE_STATS" "GET_USAGE_STATS: allow"

    phone_shell "dumpsys deviceidle whitelist +$PACKAGE" > /dev/null
    phone_shell "cmd appops set $PACKAGE RUN_ANY_IN_BACKGROUND allow" > /dev/null
    setup_check "No battery saving, so reports aren't held back" "dumpsys deviceidle whitelist" "$PACKAGE"

    phone_shell "appops set --uid $PACKAGE MANAGE_EXTERNAL_STORAGE allow" > /dev/null
    setup_check "All-files access, for checking photos" "appops get --uid $PACKAGE MANAGE_EXTERNAL_STORAGE" "MANAGE_EXTERNAL_STORAGE: allow"

    phone_shell "pm grant $PACKAGE android.permission.WRITE_SECURE_SETTINGS" > /dev/null
    setup_check "Keeping its text readers on" "dumpsys package $PACKAGE" "android.permission.WRITE_SECURE_SETTINGS: granted=true"

    if [ "$FAILED" -gt 0 ]; then
        screen_stop "The phone refused a permission. Run the setup again; if it fails twice, setup-log.txt in this folder has Android's answers."
    fi
}

setup_finish() {
    screen_say ""
    if [ "$MANAGED" -eq 1 ]; then
        screen_say "All done. The phone's page on the dashboard catches up within 15 minutes."
        screen_say "You can unplug the phone."
        return
    fi

    phone_shell "monkey -p $PACKAGE -c android.intent.category.LAUNCHER 1" > /dev/null
    screen_say "All done on the computer. The OptiGate app is now open on the phone."
    screen_say "Carry on with guide part 5: save the recovery code the phone shows, then on the dashboard open Devices, the phone, and Show the QR code in Protect away from home, and scan it with the app."
}

# ---- Start ------------------------------------------------------------------

printf 'OptiGate phone setup, %s\n' "$(date '+%Y-%m-%d %H:%M')" > "$LOG"

if [ ! -f "$APK" ] || [ ! -f "$VERSION_FILE" ]; then
    screen_stop "This folder is missing the OptiGate app. Download the setup kit again from the dashboard and unpack the whole zip file."
fi

KIT_VERSION="$(sed -n 's/^version_code=\([0-9]*\).*/\1/p' "$VERSION_FILE")"
KIT_VERSION_NAME="$(sed -n 's/^version_name=\(.*\)$/\1/p' "$VERSION_FILE" | tr -d '\r')"
MANAGED=0
FAILED=0

screen_say ""
screen_say "OptiGate phone setup"
screen_say "===================="
screen_say "This kit has OptiGate app version $KIT_VERSION_NAME."

screen_next "Getting the computer ready"
tools_find
screen_good "The computer can talk to Android phones."

screen_next "Finding the phone"
setup_wait_for_phone

screen_next "Checking the phone"
setup_check_phone

screen_next "Installing the OptiGate app"
setup_install

screen_next "Making OptiGate the phone's manager"
if [ "$MANAGED" -eq 1 ]; then
    screen_good "OptiGate already manages this phone."
else
    setup_make_owner
fi

screen_next "Giving OptiGate its permissions"
setup_grant

setup_finish
