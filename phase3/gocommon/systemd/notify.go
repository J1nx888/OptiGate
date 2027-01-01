// Package systemd tells systemd a service has started and keeps its
// watchdog fed. Under Docker there is no systemd; that is logged once and
// the service carries on.
package systemd

import (
	"log"
	"time"

	"github.com/coreos/go-systemd/v22/daemon"
)

// pingsPerTimeout is how many watchdog pings fit in one WatchdogSec, the
// usual sd_notify practice, so one late ping never trips it.
const pingsPerTimeout = 3

// AnnounceReady sends READY=1 and, when the unit sets WatchdogSec, pings
// the watchdog in the background for the rest of the process's life.
func AnnounceReady() {
	ok, err := daemon.SdNotify(false, daemon.SdNotifyReady)
	if err != nil {
		log.Printf("sd_notify READY failed (non-fatal, likely not running under systemd): %v", err)
		return
	}
	if !ok {
		log.Print("sd_notify not supported here (not running under systemd) -- continuing without watchdog pings")
		return
	}
	go feedWatchdog()
}

func feedWatchdog() {
	timeout, err := daemon.SdWatchdogEnabled(false)
	if err != nil || timeout == 0 {
		return // WatchdogSec not set in the unit file
	}
	ticker := time.NewTicker(timeout / pingsPerTimeout)
	defer ticker.Stop()
	for range ticker.C {
		_, _ = daemon.SdNotify(false, daemon.SdNotifyWatchdog)
	}
}
