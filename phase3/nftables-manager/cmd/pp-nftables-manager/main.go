// Command pp-nftables-manager is a small, CAP_NET_ADMIN-scoped daemon
// that maintains the dedicated "optigate" nftables table and reconciles
// its four named policy sets against the DesiredPolicy blob
// controller/policy_state.py (Python) computes and writes into the
// shared SQLite database's interception_runtime table. EnsureBaseline
// is safe to call against an already-populated table (idempotent, see
// its own doc comment).
package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"log"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/coreos/go-systemd/v22/daemon"

	"github.com/J1nx888/parental_proxy/phase3/nftables-manager/internal/dbsource"
	"github.com/J1nx888/parental_proxy/phase3/nftables-manager/internal/dnspin"
	"github.com/J1nx888/parental_proxy/phase3/nftables-manager/internal/nft"
	"github.com/J1nx888/parental_proxy/phase3/nftables-manager/internal/policy"
)

func main() {
	dbPath := flag.String(
		"db-path", "",
		"Path to the shared SQLite database. Required unless -bootstrap-only is set.",
	)
	pollInterval := flag.Duration(
		"poll-interval", 5*time.Second,
		"How often to re-read desired policy from the DB and reconcile it against nftables.",
	)
	bootstrapOnly := flag.Bool(
		"bootstrap-only", false,
		"Create the baseline table/sets/chain and exit, without a reconciliation loop.",
	)
	dnsRedirectPort := flag.Int(
		"dns-redirect-port", nft.DefaultDNSRedirectPort,
		"Local port the baseline ruleset redirects DNS/DoT traffic to (AdGuard's own DNS listener, "+
			"docker-compose.yml's ADGUARD_DNS_PORT). Configurable because a hardcoded 5353 can conflict "+
			"with avahi-daemon (mDNS), a common default service on many Linux distributions -- keep this "+
			"in sync with ADGUARD_DNS_PORT, whatever it's set to.",
	)
	dashboardURL := flag.String(
		"dashboard-url", "",
		"This project's own DASHBOARD_URL setting (e.g. http://192.168.1.200:8787), reused here purely "+
			"to learn the box's own LAN IP -- see nft.SelfIPFromDashboardURL, so bump_v4's Squid redirect "+
			"can exclude traffic addressed to the box itself. Left unset means no self-IP exception is "+
			"installed -- not a fatal error, since not every install runs the interception profile at all.",
	)
	gatewayIP := flag.String(
		"gateway-ip", "",
		"The LAN gateway's IPv4 address (the controller's own --gateway-ip). Only used to leave the "+
			"router out of unseen-sender detection (internal #131); unset or invalid just means it isn't excluded.",
	)
	flag.Parse()

	mgr, err := nft.New(*dnsRedirectPort, nft.SelfIPFromDashboardURL(*dashboardURL))
	if err != nil {
		log.Fatalf("open nftables interface (needs CAP_NET_ADMIN): %v", err)
	}
	if *gatewayIP != "" && nft.ValidGatewayIP(*gatewayIP) == "" {
		log.Printf("ignoring -gateway-ip %q: not a plain IPv4 address", *gatewayIP)
	}
	mgr.SetGatewayIP(*gatewayIP)

	ctx := context.Background()
	if err := mgr.EnsureBaseline(ctx); err != nil {
		log.Fatalf("create baseline table/sets/chain: %v", err)
	}
	log.Print("baseline table/sets/chain created (or already present)")

	if *bootstrapOnly {
		return
	}
	if *dbPath == "" {
		log.Fatal("-db-path is required unless -bootstrap-only is set")
	}

	if ok, notifyErr := daemon.SdNotify(false, daemon.SdNotifyReady); notifyErr != nil {
		log.Printf("sd_notify READY failed (non-fatal, likely not running under systemd): %v", notifyErr)
	} else if !ok {
		log.Print("sd_notify not supported here (not running under systemd) -- continuing without watchdog pings")
	} else {
		go watchdogLoop()
	}

	sig := make(chan os.Signal, 1)
	signal.Notify(sig, syscall.SIGTERM, syscall.SIGINT)

	ticker := time.NewTicker(*pollInterval)
	defer ticker.Stop()
	nudger := nft.NewUnseenNudger()

	// DNS-pinned connections (internal #134): the reader runs for the process's
	// lifetime; whether anything is queued to it is the dashboard's mode,
	// applied every cycle by applyPinning.
	learner := &dnspin.Learner{QueueNum: nft.PinQueueNum, Pin: mgr.PinAddresses}
	go learner.Run(ctx)
	var lastPinSnapshot time.Time

	for {
		select {
		case <-sig:
			log.Print("shutting down: removing the optigate table and its rules")
			// Without this, every baseline redirect rule (DNS/HTTP/HTTPS
			// DNAT, the DOCKER-USER exception) would stay active in the
			// kernel after this process exits, requiring a manual `sudo
			// nft delete table inet optigate` to return the box to normal
			// pass-through. Teardown is idempotent/best-effort the same
			// way EnsureBaseline is -- logged, not fatal, since the
			// process is exiting either way and a half-torn-down table is
			// still strictly better than a fully-intact one.
			if err := mgr.Teardown(ctx); err != nil {
				log.Printf("teardown failed (a future EnsureBaseline call, e.g. this process "+
					"restarting, will reconverge the table itself, but a manual `sudo nft delete "+
					"table inet optigate` may be needed until then): %v", err)
			}
			return
		case <-ticker.C:
			// First, so a table something else wiped is rebuilt before the
			// set diff and SNAT below run against it (internal #48). A failure
			// here surfaces through reconcileOnce's own error below.
			if repaired, err := mgr.RepairBaseline(ctx); err != nil {
				log.Printf("baseline repair failed (will retry next cycle): %v", err)
			} else if repaired {
				log.Print("baseline table/sets/chains/rules were missing or incomplete -- re-created them")
			}
			// Independent of the policy sets: a dashboard toggle flip is
			// applied within one poll interval, and a failure here must
			// not stop the policy reconcile below (or vice versa).
			snatErr := reconcileSNAT(ctx, mgr, *dbPath)
			if snatErr != nil {
				log.Printf("snat reconcile failed (will retry next cycle): %v", snatErr)
			}
			nudgeUnseen(ctx, mgr, nudger)
			applyPinning(ctx, mgr, *dbPath, learner, &lastPinSnapshot)
			if err := reconcileOnce(ctx, mgr, *dbPath); err != nil {
				// dbsource.ErrNoDesiredPolicy means the controller hasn't
				// computed a policy yet (or the row/column has gone
				// missing) -- NOT the same as a real, controller-computed
				// empty policy. Reported as healthy ("running"), not
				// fail_open: this process itself isn't broken, it's
				// correctly holding whatever the kernel already has
				// rather than wiping every set based on data that was
				// never actually there.
				if errors.Is(err, dbsource.ErrNoDesiredPolicy) {
					log.Print("no desired policy yet from the DB (interception_runtime row/column missing) -- " +
						"holding current kernel state, applying nothing this cycle")
					writeCycleHealth(*dbPath, snatErr)
					continue
				}
				log.Printf("reconcile cycle failed (will retry next cycle against fresh actual state): %v", err)
				if werr := dbsource.WriteHealth(*dbPath, "fail_open", err); werr != nil {
					log.Printf("also failed to write fail_open health: %v", werr)
				}
				continue
			}
			writeCycleHealth(*dbPath, snatErr)
		}
	}
}

// writeCycleHealth reports the end of a cycle whose policy reconcile
// succeeded (or was legitimately skipped): healthy unless the SNAT
// reconcile failed, which is surfaced as fail_open so it's visible on the
// Health page instead of only in the log.
func writeCycleHealth(dbPath string, snatErr error) {
	// An SNAT-only failure no longer marks the whole component fail_open
	// (internal #91): the Health page then said the policy sets weren't being
	// kept in sync, which was false. The error is still recorded, with an
	// "snat:" prefix, and the dashboard shows it as a warning on a
	// running card.
	var reason error
	if snatErr != nil {
		reason = fmt.Errorf("snat: %w", snatErr)
	}
	if werr := dbsource.WriteHealth(dbPath, "running", reason); werr != nil {
		log.Printf("failed to write running status: %v", werr)
	}
}

// lastConflicts is the conflict set logConflictsOnChange last logged;
// starts as "none", so a clean start logs nothing.
var lastConflicts = fmt.Sprint([]policy.Conflict(nil))

// logConflictsOnChange logs policy conflicts only when the set of them
// changes. The same duplicate binding used to be logged every 5 s for
// hours (internal #46); the conflict itself is still visible from the first
// line, and a resolved conflict is logged once too.
func logConflictsOnChange(conflicts []policy.Conflict) {
	key := fmt.Sprint(conflicts)
	if key == lastConflicts {
		return
	}
	lastConflicts = key
	if len(conflicts) == 0 {
		log.Print("policy conflicts resolved: every IP is in at most one set again")
		return
	}
	for _, c := range conflicts {
		log.Printf("policy conflict: ip=%s requested in %v, kept in %s", c.IP, c.Sets, c.Resolved)
	}
}

// reconcileSNAT reads the dashboard's SNAT settings and converges the
// postrouting chain on them (a no-op when nothing changed -- see
// (*nft.Manager).ApplySNAT). The same local_network value also keeps the
// unseen-sender detection's LAN set current (internal #131); a failure there is
// logged, not returned, since it isn't an SNAT problem.
func reconcileSNAT(ctx context.Context, mgr *nft.Manager, dbPath string) error {
	s, err := dbsource.ReadSNATSettings(dbPath)
	if err != nil {
		return err
	}
	if err := mgr.ApplyLANNets(ctx, s.Subnets); err != nil {
		log.Printf("unseen: LAN set update failed (will retry next cycle): %v", err)
	}
	return mgr.ApplySNAT(ctx, nft.SNATConfig{Enabled: s.Enabled, Subnets: s.Subnets})
}

// nudgeUnseen nudges addresses that are sending traffic through this box
// while in no policy set -- typically a device that just changed IP
// (internal #131, see internal/nft/unseen.go). Best effort: a failure only
// delays that device's recovery to the next network sweep.
func nudgeUnseen(ctx context.Context, mgr *nft.Manager, nudger *nft.UnseenNudger) {
	ips, err := mgr.ReadUnseen(ctx)
	if err != nil {
		log.Printf("unseen: read failed (will retry next cycle): %v", err)
		return
	}
	nudger.Nudge(ips, time.Now())
}

// pinSnapshotInterval is how often applyPinning copies the kernel's
// unpinned-connections set to the database for the Health page.
const pinSnapshotInterval = time.Minute

// applyPinning applies the dashboard's DNS-pinning mode (internal #134) and,
// once a minute, copies what the check recorded to the database. Best
// effort throughout: a failure here never affects the policy reconcile,
// and an unreadable mode counts as "off" (nothing is checked).
func applyPinning(ctx context.Context, mgr *nft.Manager, dbPath string, learner *dnspin.Learner, lastSnapshot *time.Time) {
	mode, err := dbsource.ReadPinningMode(dbPath)
	if err != nil {
		log.Printf("dns pinning: reading the mode failed, treating it as off: %v", err)
	}
	if err := mgr.ApplyPinning(ctx, mode, learner.Alive()); err != nil {
		log.Printf("dns pinning: %v (will retry next cycle)", err)
	}
	if time.Since(*lastSnapshot) < pinSnapshotInterval {
		return
	}
	*lastSnapshot = time.Now()
	stats := learner.Stats()
	status := dbsource.PinningStatus{
		Mode: mode, LearnerAlive: stats.Alive,
		Replies: stats.Replies, Addresses: stats.Addresses, Failures: stats.Failures,
	}
	var rows []dbsource.UnpinnedRow
	unpinned, err := mgr.ReadUnpinned(ctx)
	if err != nil {
		status.SnapshotError = err.Error()
	} else {
		rows = make([]dbsource.UnpinnedRow, 0, len(unpinned))
		for _, u := range unpinned {
			rows = append(rows, dbsource.UnpinnedRow{
				Device: u.Device, Destination: u.Destination, Proto: u.Proto,
				Port: u.Port, Attempts: u.Attempts, ExpiresIn: u.ExpiresIn,
			})
		}
	}
	if err := dbsource.WritePinningReport(dbPath, rows, status); err != nil {
		log.Printf("dns pinning: writing the report failed: %v", err)
	}
}

// reconcileOnce is one full read-resolve-diff-apply cycle. Every step
// re-reads its own fresh state (desired from the DB, actual from the
// kernel) rather than trusting anything cached from a previous cycle
// -- if this process crashed or errored mid-cycle last time, the next
// call to reconcileOnce recovers on its own with no special-cased
// resume logic: knftables' Run() is atomic (all-or-nothing) so the
// kernel itself can't be left half-updated, and this loop's own
// read-fresh-every-time structure means a mid-cycle process failure
// just gets corrected on the very next tick.
func reconcileOnce(ctx context.Context, mgr *nft.Manager, dbPath string) error {
	desired, err := dbsource.ReadDesiredPolicy(dbPath)
	if err != nil {
		return err
	}

	resolved, conflicts := policy.ResolveConflicts(desired)
	logConflictsOnChange(conflicts)

	actual, err := mgr.ReadActual(ctx)
	if err != nil {
		return err
	}

	diffs := policy.Reconcile(resolved, actual)
	if len(diffs) == 0 {
		return nil
	}
	if err := mgr.ApplyDiffs(ctx, diffs); err != nil {
		return err
	}
	log.Printf("applied %d set diffs", len(diffs))

	// The set diffs above only affect a device's NEW connections -- they
	// don't revoke an already-open one (see
	// (*nft.Manager).FlushConntrackForReclassifiedDevices's own doc
	// comment for why). Best-effort and deliberately non-fatal: a flush
	// failure here is strictly less severe than an ApplyDiffs failure
	// above (the firewall rules already correctly deny this device's new
	// traffic either way), so it's logged and the loop keeps going, the
	// same posture already used for policy conflicts above.
	for _, err := range mgr.FlushConntrackForReclassifiedDevices(ctx, diffs) {
		log.Printf("warning: %v", err)
	}
	return nil
}

func watchdogLoop() {
	interval, err := daemon.SdWatchdogEnabled(false)
	if err != nil || interval == 0 {
		return // WatchdogSec not set in the unit file -- nothing to do
	}
	ticker := time.NewTicker(interval / 3) // notify at ~3x the required rate, standard sd_notify practice
	defer ticker.Stop()
	for range ticker.C {
		_, _ = daemon.SdNotify(false, daemon.SdNotifyWatchdog)
	}
}
