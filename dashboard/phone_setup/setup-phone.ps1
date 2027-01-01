# OptiGate phone setup for Windows (docs/features/phone-setup.md).
# Puts the OptiGate app on an Android phone as its device owner, or, on a
# phone OptiGate already manages, gives the app back the permissions only a
# computer can give. Each step checks the phone first, so it is safe to run
# again. Started by "Set up the phone (Windows).cmd" in the same folder.

Set-StrictMode -Version 3
$ErrorActionPreference = 'Stop'

# The app, the files beside this script and the phone's answers this script reads.
class Kit {
    static [string] $Package = 'org.optigate.app'
    static [string] $Admin = 'org.optigate.app/.AdminReceiver'
    static [string] $Apk = 'optigate.apk'
    static [string] $VersionFile = 'app-version.txt'
    static [string] $LogFile = 'setup-log.txt'
    static [string] $ToolsFolder = 'platform-tools'
    static [string] $ToolsUrl = 'https://dl.google.com/android/repository/platform-tools-latest-windows.zip'
    static [int] $PhoneWaitSeconds = 300
    static [int] $PollSeconds = 3
}

# What the parent reads, with a copy of every line and every phone answer in the log.
class Screen {
    hidden [string] $Log
    hidden [int] $Steps
    hidden [int] $Step = 0

    Screen([string] $log, [int] $steps) {
        $this.Log = $log
        $this.Steps = $steps
        Set-Content -Path $log -Value ("OptiGate phone setup, " + (Get-Date).ToString('yyyy-MM-dd HH:mm')) -Encoding UTF8
    }

    [void] Title([string] $text) {
        $this.Say('')
        $this.Say($text)
        $this.Say(('=' * $text.Length))
    }

    [void] Next([string] $text) {
        $this.Step++
        $this.Say('')
        $this.Say("Step $($this.Step) of $($this.Steps): $text")
    }

    [void] Say([string] $text) {
        Write-Host $text
        $this.Note($text)
    }

    [void] Good([string] $text) {
        Write-Host "  OK  $text" -ForegroundColor Green
        $this.Note("  OK  $text")
    }

    [void] Bad([string] $text) {
        Write-Host "  !!  $text" -ForegroundColor Yellow
        $this.Note("  !!  $text")
    }

    [bool] Agree([string] $question) {
        $answer = Read-Host "$question (Y = yes, N = no)"
        $this.Note("$question -> $answer")

        return $answer -match '^\s*(y|yes)?\s*$'
    }

    [void] Note([string] $text) {
        Add-Content -Path $this.Log -Value $text -Encoding UTF8
    }
}

# The parent can't fix this from here; the message says what to do on the phone.
class StopSetup : System.Exception {
    StopSetup([string] $message) : base($message) {}
}

# Google's adb: the copy beside this script, one already installed, or a fresh download.
class AdbTools {
    hidden [string] $Folder
    hidden [Screen] $Screen

    AdbTools([string] $folder, [Screen] $screen) {
        $this.Folder = $folder
        $this.Screen = $screen
    }

    [string] Find() {
        $beside = Join-Path $this.Folder (Join-Path ([Kit]::ToolsFolder) 'adb.exe')
        if (Test-Path $beside) {
            return $beside
        }

        $installed = Get-Command adb.exe -ErrorAction SilentlyContinue
        if ($null -ne $installed) {
            return $installed.Source
        }

        return $this.Download($beside)
    }

    hidden [string] Download([string] $target) {
        $this.Screen.Say('This computer needs Google''s Android platform tools to talk to the phone.')
        $this.Screen.Say('They are a small download from Google (dl.google.com) into this folder.')
        if (-not $this.Screen.Agree('Download them now?')) {
            throw [StopSetup]::new('The setup needs Google''s platform tools. Run it again when you are ready to download them.')
        }

        $zip = Join-Path $this.Folder 'platform-tools.zip'
        $this.Screen.Say('Downloading. This takes about a minute.')
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        # Windows PowerShell's progress bar slows the download many times over.
        $global:ProgressPreference = 'SilentlyContinue'
        Invoke-WebRequest -Uri ([Kit]::ToolsUrl) -OutFile $zip -UseBasicParsing
        Expand-Archive -Path $zip -DestinationPath $this.Folder -Force
        Remove-Item $zip

        if (-not (Test-Path $target)) {
            throw [StopSetup]::new('The platform tools downloaded, but adb.exe is not in them. Run the setup again.')
        }

        $this.Screen.Good('Downloaded Google''s platform tools.')

        return $target
    }
}

# The one phone on the cable, through adb.
class Phone {
    hidden [string] $Adb
    hidden [Screen] $Screen

    Phone([string] $adb, [Screen] $screen) {
        $this.Adb = $adb
        $this.Screen = $screen
    }

    [string] Run([string[]] $arguments) {
        $info = New-Object System.Diagnostics.ProcessStartInfo
        $info.FileName = $this.Adb
        $info.Arguments = ($arguments | ForEach-Object { [Phone]::Quote($_) }) -join ' '
        $info.UseShellExecute = $false
        $info.RedirectStandardOutput = $true
        $info.RedirectStandardError = $true
        $info.CreateNoWindow = $true

        $process = [System.Diagnostics.Process]::Start($info)
        $output = $process.StandardOutput.ReadToEndAsync()
        $errors = $process.StandardError.ReadToEnd()
        $process.WaitForExit()

        $answer = ($output.Result + $errors) -replace "`r", ''
        $this.Screen.Note("> adb $($info.Arguments)")
        $this.Screen.Note($answer.TrimEnd())

        return $answer
    }

    [string] Shell([string] $command) {
        return $this.Run(@('shell') + ($command -split ' '))
    }

    hidden static [string] Quote([string] $argument) {
        if ($argument -notmatch '[\s"]') {
            return $argument
        }

        return '"' + ($argument -replace '"', '\"') + '"'
    }

    # "device", "unauthorized", "offline", "none" or "several".
    [string] State() {
        $lines = @($this.Run(@('devices')) -split "`n" | Where-Object { $_ -match "^\S+\t\S+" })
        if ($lines.Count -eq 0) {
            return 'none'
        }

        if ($lines.Count -gt 1) {
            return 'several'
        }

        return ($lines[0] -split "`t")[1].Trim()
    }

    [string] Model() {
        return $this.Shell('getprop ro.product.model').Trim()
    }

    [string] Owners() {
        return $this.Shell('dpm list-owners')
    }

    # Each signed-in account as "name (kind)". Only lines that start with
    # an account count: the report's event dump names removed ones too.
    [string[]] Accounts() {
        $found = [regex]::Matches($this.Shell('dumpsys account'), '(?m)^\s+Account \{name=([^,]+), type=([^}]+)\}')
        $accounts = New-Object System.Collections.Generic.List[string]

        foreach ($match in $found) {
            $account = "$($match.Groups[1].Value) ($([Phone]::AccountKind($match.Groups[2].Value)))"
            if (-not $accounts.Contains($account)) {
                $accounts.Add($account)
            }
        }

        return $accounts.ToArray()
    }

    hidden static [string] AccountKind([string] $type) {
        switch ($type) {
            'com.google' { return 'Google account' }
            'com.osp.app.signin' { return 'Samsung account' }
            'com.google.android.apps.tachyon' { return 'Google Meet' }
        }

        return $type
    }

    # The app's version number on the phone, 0 when it isn't installed.
    [int] AppVersion() {
        $found = [regex]::Match($this.Shell("dumpsys package $([Kit]::Package)"), 'versionCode=(\d+)')
        if (-not $found.Success) {
            return 0
        }

        return [int] $found.Groups[1].Value
    }
}

# The steps, in the order Android needs them.
class PhoneSetup {
    hidden [string] $Folder
    hidden [Screen] $Screen
    hidden [Phone] $Phone
    hidden [int] $KitVersion
    hidden [string] $KitVersionName

    PhoneSetup([string] $folder, [Screen] $screen) {
        $this.Folder = $folder
        $this.Screen = $screen

        $apk = Join-Path $folder ([Kit]::Apk)
        $versions = Join-Path $folder ([Kit]::VersionFile)
        if (-not (Test-Path $apk) -or -not (Test-Path $versions)) {
            throw [StopSetup]::new('This folder is missing the OptiGate app. Download the setup kit again from the dashboard and extract the whole zip file.')
        }

        $values = ConvertFrom-StringData (Get-Content $versions -Raw)
        $this.KitVersion = [int] $values.version_code
        $this.KitVersionName = $values.version_name
    }

    [void] Run() {
        $this.Screen.Title('OptiGate phone setup')
        $this.Screen.Say("This kit has OptiGate app version $($this.KitVersionName).")

        $this.Screen.Next('Getting the computer ready')
        $adb = [AdbTools]::new($this.Folder, $this.Screen).Find()
        $this.Phone = [Phone]::new($adb, $this.Screen)
        $this.Screen.Good('The computer can talk to Android phones.')

        $this.Screen.Next('Finding the phone')
        $this.WaitForPhone()

        $this.Screen.Next('Checking the phone')
        $managed = $this.CheckPhone()

        $this.Screen.Next('Installing the OptiGate app')
        $this.Install()

        $this.Screen.Next('Making OptiGate the phone''s manager')
        if ($managed) {
            $this.Screen.Good('OptiGate already manages this phone.')
        }
        else {
            $this.MakeOwner()
        }

        $this.Screen.Next('Giving OptiGate its permissions')
        $this.Grant()

        $this.Finish($managed)
    }

    hidden [void] WaitForPhone() {
        $deadline = (Get-Date).AddSeconds([Kit]::PhoneWaitSeconds)
        $told = ''

        while ((Get-Date) -lt $deadline) {
            $state = $this.Phone.State()
            if ($state -eq 'device') {
                $this.Screen.Good("Found the phone: $($this.Phone.Model())")
                return
            }

            if ($state -ne $told) {
                $this.Screen.Say([PhoneSetup]::Hint($state))
                $told = $state
            }

            Start-Sleep -Seconds ([Kit]::PollSeconds)
        }

        throw [StopSetup]::new('The phone did not answer in 5 minutes. Check the cable and USB debugging (guide part 3), then run the setup again.')
    }

    hidden static [string] Hint([string] $state) {
        switch ($state) {
            'unauthorized' { return 'Unlock the phone. It asks "Allow USB debugging?": tick "Always allow from this computer" and tap Allow.' }
            'several' { return 'More than one phone or tablet is plugged in. Unplug all but the one you are setting up.' }
            'offline' { return 'The phone is not answering. Unplug the cable and plug it in again.' }
        }

        return 'Waiting for the phone. Plug it into this computer with a USB cable, unlock it, and check USB debugging is on (guide part 3).'
    }

    # True when OptiGate already manages the phone; stops when something must change on the phone first.
    hidden [bool] CheckPhone() {
        $owners = $this.Phone.Owners()
        if ($owners -match "admin=$([regex]::Escape([Kit]::Package))/") {
            $this.Screen.Good('OptiGate already manages this phone. This run fixes its permissions and updates the app if needed.')
            return $true
        }

        $other = [regex]::Match($owners, 'admin=([^/\s]+)/')
        if ($other.Success) {
            throw [StopSetup]::new("Another app already manages this phone ($($other.Groups[1].Value)). If it is Family Link, stop supervision first (guide part 1). Then run the setup again.")
        }

        $this.Screen.Good('No other app manages this phone.')

        $accounts = $this.Phone.Accounts()
        if ($accounts.Count -gt 0) {
            $this.Screen.Bad('These accounts are still on the phone:')
            $accounts | ForEach-Object { $this.Screen.Say("        $_") }
            throw [StopSetup]::new('Android only lets OptiGate manage a phone with no accounts on it. Remove every account in the phone''s Settings > Accounts (guide part 2), then run the setup again.')
        }

        $this.Screen.Good('No accounts are on the phone.')

        return $false
    }

    hidden [void] Install() {
        $onPhone = $this.Phone.AppVersion()
        if ($onPhone -ge $this.KitVersion) {
            $this.Screen.Good('The phone already has this version of the app or a newer one.')
            return
        }

        $this.Screen.Say('Copying the app to the phone. This can take a minute or two.')
        $answer = $this.Phone.Run(@('install', '-r', (Join-Path $this.Folder ([Kit]::Apk))))
        if ($answer -match 'Success') {
            $this.Screen.Good("Installed OptiGate $($this.KitVersionName).")
            return
        }

        throw [StopSetup]::new([PhoneSetup]::InstallProblem($answer))
    }

    hidden static [string] InstallProblem([string] $answer) {
        if ($answer -match 'INSUFFICIENT_STORAGE') {
            return 'The phone is too full for the app. Free some space on the phone, then run the setup again.'
        }

        if ($answer -match 'UPDATE_INCOMPATIBLE') {
            return 'A different copy of the OptiGate app is on the phone. Uninstall it in the phone''s Settings > Apps, then run the setup again.'
        }

        return 'The phone refused the app. setup-log.txt in this folder has Android''s answer.'
    }

    hidden [void] MakeOwner() {
        $answer = $this.Phone.Shell("dpm set-device-owner $([Kit]::Admin)")
        if ($answer -match 'Success') {
            $this.Screen.Good('OptiGate now manages this phone.')
            return
        }

        throw [StopSetup]::new([PhoneSetup]::OwnerProblem($answer))
    }

    hidden static [string] OwnerProblem([string] $answer) {
        if ($answer -match 'accounts') {
            return 'An account is still on the phone. Remove every account in the phone''s Settings > Accounts (guide part 2), then run the setup again.'
        }

        if ($answer -match 'users') {
            return 'The phone has another user or a private space (on a Samsung, Secure Folder counts). Remove it in the phone''s Settings, then run the setup again.'
        }

        if ($answer -match 'already set|already provisioned') {
            return 'Another app already manages this phone. If it is Family Link, stop supervision first (guide part 1), then run the setup again.'
        }

        return 'Android refused to let OptiGate manage the phone. setup-log.txt in this folder has Android''s answer.'
    }

    hidden [void] Grant() {
        $package = [Kit]::Package
        $failed = 0

        $this.Phone.Shell("appops set $package GET_USAGE_STATS allow") | Out-Null
        $failed += $this.Check('Usage access, for daily limits', "appops get $package GET_USAGE_STATS", 'GET_USAGE_STATS: allow')

        $this.Phone.Shell("dumpsys deviceidle whitelist +$package") | Out-Null
        $this.Phone.Shell("cmd appops set $package RUN_ANY_IN_BACKGROUND allow") | Out-Null
        $failed += $this.Check('No battery saving, so reports aren''t held back', 'dumpsys deviceidle whitelist', $package)

        $this.Phone.Shell("appops set --uid $package MANAGE_EXTERNAL_STORAGE allow") | Out-Null
        $failed += $this.Check('All-files access, for checking photos', "appops get --uid $package MANAGE_EXTERNAL_STORAGE", 'MANAGE_EXTERNAL_STORAGE: allow')

        $this.Phone.Shell("pm grant $package android.permission.WRITE_SECURE_SETTINGS") | Out-Null
        $failed += $this.Check('Keeping its text readers on', "dumpsys package $package", 'android.permission.WRITE_SECURE_SETTINGS: granted=true')

        if ($failed -gt 0) {
            throw [StopSetup]::new('The phone refused a permission. Run the setup again; if it fails twice, setup-log.txt in this folder has Android''s answers.')
        }
    }

    # 0 when the phone's answer to `command` shows `expected`, 1 otherwise.
    hidden [int] Check([string] $label, [string] $command, [string] $expected) {
        if ($this.Phone.Shell($command).Contains($expected)) {
            $this.Screen.Good($label)
            return 0
        }

        $this.Screen.Bad("$label - the phone refused")

        return 1
    }

    hidden [void] Finish([bool] $managed) {
        $this.Screen.Say('')
        if ($managed) {
            $this.Screen.Say('All done. The phone''s page on the dashboard catches up within 15 minutes.')
            $this.Screen.Say('You can unplug the phone.')
            return
        }

        $this.Phone.Shell("monkey -p $([Kit]::Package) -c android.intent.category.LAUNCHER 1") | Out-Null
        $this.Screen.Say('All done on the computer. The OptiGate app is now open on the phone.')
        $this.Screen.Say('Carry on with guide part 5: save the recovery code the phone shows, then on the dashboard open Devices, the phone, and Show the QR code in Protect away from home, and scan it with the app.')
    }
}

$folder = $PSScriptRoot
$screen = [Screen]::new((Join-Path $folder ([Kit]::LogFile)), 6)

try {
    [PhoneSetup]::new($folder, $screen).Run()
}
catch {
    # A class method's exception can arrive wrapped, so look inside for the setup's own.
    $problem = $_.Exception
    while ($null -ne $problem -and $problem -isnot [StopSetup]) {
        $problem = $problem.InnerException
    }

    $screen.Say('')
    $screen.Bad('The setup stopped before it finished.')
    if ($null -ne $problem) {
        $screen.Say($problem.Message)
    }
    else {
        $screen.Say('Something unexpected went wrong. setup-log.txt in this folder has the details.')
        $screen.Note($_.ToString())
    }

    exit 1
}
