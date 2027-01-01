# Signing the OptiGate app

How a household gets the OptiGate Android app onto its box: download the unsigned app from a release, sign it with the household's own key, and upload it on the dashboard. The phones then install it themselves. It takes about 30 minutes the first time and 5 minutes for each later release.

**Source:** `.github/workflows/android.yml` (the release build), `android/app/build.gradle.kts` (`ReleaseVersion`), `dashboard/services/managed_app.py` (what the box accepts)

**Related:** [Phone setup guide](phone-setup.md) · [Away from home](away-from-home.md) · `android/README.md` (the developer's version)

## Why you sign it yourself

Each OptiGate release has one app, `optigate-<version>-unsigned.apk`, built by GitHub from the released code, with its SHA-256 in `optigate-<version>-unsigned.apk.sha256`. Android only installs a signed app, and it only takes an update signed with the same key as the app already on the phone. So the key belongs to your household, not to OptiGate: nobody else can push an app to your children's phones.

> **Never lose the key.** Without it, no update can reach the phones: every phone has to be set up again from the start (the [phone setup guide](phone-setup.md)). Keep two copies offline, for example on two USB drives kept in different places, and its password in a password manager.
>
> **Never share the key.** Whoever has the key and its password can make an app your phones accept as an update. It never goes on the box, on GitHub, in email or in an unencrypted cloud folder.

## What you need

- A computer: Windows 10 or 11, a Mac, or Linux.
- **Java 17** (the JDK, which has `keytool`): [Eclipse Temurin 17](https://adoptium.net/temurin/releases/?version=17). On Windows, keep **Add to PATH** ticked in the installer.
- **Two Android build tools**, `zipalign` and `apksigner`, from Google's [command-line tools](https://developer.android.com/studio#command-line-tools-only) ("Command line tools only", near the end of the page). Once, after downloading the zip:

```powershell
$Sdk = "$env:USERPROFILE\Android\Sdk"
New-Item -ItemType Directory -Force "$Sdk\cmdline-tools" | Out-Null
Expand-Archive "$env:USERPROFILE\Downloads\commandlinetools-win-*_latest.zip" "$Sdk\cmdline-tools"
Rename-Item "$Sdk\cmdline-tools\cmdline-tools" latest
& "$Sdk\cmdline-tools\latest\bin\sdkmanager.bat" "build-tools;35.0.0"
```

```bash
SDK="$HOME/Android/Sdk"
mkdir -p "$SDK/cmdline-tools"
unzip ~/Downloads/commandlinetools-*_latest.zip -d "$SDK/cmdline-tools"
mv "$SDK/cmdline-tools/cmdline-tools" "$SDK/cmdline-tools/latest"
"$SDK/cmdline-tools/latest/bin/sdkmanager" "build-tools;35.0.0"
```

`sdkmanager` asks you to accept Google's licence: type `y`. On Debian or Ubuntu, `sudo apt install apksigner zipalign` works instead; then drop the `$BT/` in front of the commands below.

## Once: make your key

```powershell
New-Item -ItemType Directory -Force "$HOME\OptiGate-signing" | Out-Null
Set-Location "$HOME\OptiGate-signing"
keytool -genkeypair -keystore optigate-release.jks -alias optigate -keyalg RSA -keysize 4096 -validity 10000 -dname "CN=OptiGate"
```

```bash
mkdir -p ~/OptiGate-signing && cd ~/OptiGate-signing
keytool -genkeypair -keystore optigate-release.jks -alias optigate -keyalg RSA -keysize 4096 -validity 10000 -dname "CN=OptiGate"
```

It asks for a password twice: use a long one and save it in your password manager. Then copy `optigate-release.jks` to your two offline backups.

## Each release: sign and upload

1. On the release's GitHub page ([Releases](https://github.com/J1nx888/OptiGate/releases)), download `optigate-<version>-unsigned.apk` and `optigate-<version>-unsigned.apk.sha256` into the `OptiGate-signing` folder. The commands below use 2.0.0; use the release's own version.

2. Check the download, sign it and check the signature. Each command answers in a line or two; the first must say `True` (PowerShell) or `OK` (bash).

```powershell
Set-Location "$HOME\OptiGate-signing"
$BT = "$env:USERPROFILE\Android\Sdk\build-tools\35.0.0"
$V = "2.0.0"
(Get-FileHash "optigate-$V-unsigned.apk" -Algorithm SHA256).Hash.ToLower() -eq (Get-Content "optigate-$V-unsigned.apk.sha256").Split(" ")[0]
& "$BT\zipalign.exe" -p -f 4 "optigate-$V-unsigned.apk" optigate-aligned.apk
& "$BT\apksigner.bat" sign --ks optigate-release.jks --ks-key-alias optigate --out "optigate-$V.apk" optigate-aligned.apk
& "$BT\apksigner.bat" verify --print-certs "optigate-$V.apk"
```

```bash
cd ~/OptiGate-signing
BT="$HOME/Android/Sdk/build-tools/35.0.0"
V=2.0.0
sha256sum -c "optigate-$V-unsigned.apk.sha256"   # a Mac: shasum -a 256 -c
"$BT/zipalign" -p -f 4 "optigate-$V-unsigned.apk" optigate-aligned.apk
"$BT/apksigner" sign --ks optigate-release.jks --ks-key-alias optigate --out "optigate-$V.apk" optigate-aligned.apk
"$BT/apksigner" verify --print-certs "optigate-$V.apk"
```

   `apksigner sign` asks for the key's password. If the check says `False` or `FAILED`, delete the download and fetch it again; never sign an app whose checksum doesn't match.

3. At home, on the dashboard: **Integrations > Away from home > OptiGate app**, upload `optigate-<version>.apk`.

The first upload sets the key the box accepts; after that it refuses an app signed with any other key, and one that isn't newer than the app it has. Delete `optigate-aligned.apk` afterwards; keep the key and the signed app.

## Updates

When you upgrade OptiGate to a release with a new app, the dashboard says so after the upgrade. Sign and upload it as above, with the same key. Each phone downloads it at its next check-in (within a few minutes while it is on; **Check in now** on the phone does it at once), 4 MB at a time, and installs it without asking; the device page shows each phone's version.

- **Room on the phone.** The app is about 100 MB. A phone without enough free storage keeps its version, says why on its own screen, and the device page and Events show it. Free some space; the next check-in tries again.
- **Very old test apps.** Apps numbered 0.1.92 or older, from before OptiGate's public releases, refused any update over 60 MB without telling the box. Install a newer app over USB once (`adb install -r optigate-<version>.apk`, or run the [setup kit](phone-setup.md) again). Every public app, from 2.0.0 on, takes the full update.

## Versions

The app is numbered like the release: OptiGate 2.0.0 has app 2.0.0, version code 20000 (major × 10000 + minor × 100 + patch), so every later release is higher and the box takes it. A box never takes a lower version than the one it has, so if you build the app yourself, number it above the last release you uploaded (`-Poptigate.version=` in `android/README.md`).
