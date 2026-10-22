// Package dbsource reads the DesiredPolicy JSON blob that
// controller/policy_state.py (Python) computes and writes into the
// shared SQLite database's interception_runtime table, and writes this
// process's own health back into the same table -- following this
// project's own established "one shared database, live reads, no
// separate sync" pattern (see docs/project.md's Key technical
// decisions) instead of a new controller<->nftables-manager IPC
// protocol.
//
// Uses modernc.org/sqlite (pure Go, no cgo) since this project's
// sandboxed test accounts have no C compiler available, and the real
// production deployment target shouldn't need one installed either.
package dbsource

import (
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"net"
	"sort"
	"strings"
	"time"

	_ "modernc.org/sqlite"

	"github.com/J1nx888/parental_proxy/phase3/nftables-manager/internal/policy"
)

// ErrNoDesiredPolicy is returned by ReadDesiredPolicy when
// interception_runtime's singleton row doesn't exist yet, or its
// desired_policy_json column is NULL -- deliberately distinguished
// from a REAL, controller-computed policy that happens to have every
// list empty (e.g. every device was deleted, a legitimate desired
// state). Collapsing the two would mean this process treats a missing
// row/column exactly like "the policy is: nobody is authenticated,
// bypassed, or quarantined," diffs that against whatever the kernel
// currently enforces, and wipes every nftables set -- with no error
// anywhere -- the moment this row/column goes missing while real
// devices are still enforced (e.g. a mishandled DB restore/reset).
// Callers (reconcileOnce in cmd/pp-nftables-manager/main.go) must treat
// this error specially -- hold current kernel state and retry next
// cycle, rather than applying an empty diff.
var ErrNoDesiredPolicy = errors.New("no desired policy computed yet (interception_runtime row or desired_policy_json column is missing)")

type desiredPolicyWire struct {
	Authenticated   []string `json:"authenticated"`
	Unauthenticated []string `json:"unauthenticated"`
	Bypass          []string `json:"bypass"`
	Quarantine      []string `json:"quarantine"`

	// Bump must stay present and correctly tagged: this struct's fields
	// are what actually get populated from the JSON, and a missing or
	// mistagged field here means ReadDesiredPolicy silently returns an
	// empty Bump list every cycle regardless of what
	// controller/policy_state.py wrote, so pp-nftables-manager would
	// never redirect any device to Squid no matter how many devices had
	// bump_enabled set.
	Bump []string `json:"bump"`
}

// ReadDesiredPolicy opens dbPath read-only and reads the current
// desired_policy_json column from interception_runtime's singleton
// row. Returns ErrNoDesiredPolicy (see its own doc comment) if the row
// or column doesn't exist/isn't set yet -- callers must NOT treat that
// the same as a real, controller-computed empty policy.
func ReadDesiredPolicy(dbPath string) (policy.DesiredPolicy, error) {
	// _busy_timeout=5000 matches common/db.py's own PRAGMA
	// busy_timeout=5000 on the Python side (this driver, modernc.org/
	// sqlite, accepts a bare _busy_timeout DSN query param, applied as
	// `pragma busy_timeout = <ms>`). Without this, a SQLITE_BUSY here
	// fails immediately instead of waiting for whichever other process
	// (dashboard, proxy, controller's own Python connection, which
	// already sets this) briefly holds the write lock.
	db, err := sql.Open("sqlite", "file:"+dbPath+"?mode=ro&_busy_timeout=5000")
	if err != nil {
		return policy.DesiredPolicy{}, fmt.Errorf("open %s: %w", dbPath, err)
	}
	defer db.Close()

	var raw sql.NullString
	err = db.QueryRow(
		"SELECT desired_policy_json FROM interception_runtime WHERE singleton_id = 1",
	).Scan(&raw)
	if err == sql.ErrNoRows {
		return policy.DesiredPolicy{}, ErrNoDesiredPolicy
	}
	if err != nil {
		return policy.DesiredPolicy{}, fmt.Errorf("query interception_runtime: %w", err)
	}
	if !raw.Valid {
		return policy.DesiredPolicy{}, ErrNoDesiredPolicy
	}

	var wire desiredPolicyWire
	if err := json.Unmarshal([]byte(raw.String), &wire); err != nil {
		return policy.DesiredPolicy{}, fmt.Errorf("parse desired_policy_json: %w", err)
	}

	return policy.DesiredPolicy{
		Authenticated:   validIPv4s("authenticated", wire.Authenticated),
		Unauthenticated: validIPv4s("unauthenticated", wire.Unauthenticated),
		Bypass:          validIPv4s("bypass", wire.Bypass),
		Quarantine:      validIPv4s("quarantine", wire.Quarantine),
		Bump:            validIPv4s("bump", wire.Bump),
	}, nil
}

// validIPv4s drops any entry that isn't a well-formed IPv4 address,
// logging each one dropped, so a single malformed entry (a Python-side
// bug, encoding issue, or a future non-IPv4 device record) can't fail
// policy.Reconcile's downstream atomic knftables transaction and block
// every OTHER legitimate change computed that cycle.
func validIPv4s(setName string, ips []string) []string {
	out := make([]string, 0, len(ips))
	for _, ip := range ips {
		if net.ParseIP(ip).To4() == nil {
			log.Printf("dropping malformed IPv4 entry %q from desired %s set", ip, setName)
			continue
		}
		out = append(out, ip)
	}
	return out
}

// SNATSettings is the dashboard-controlled source-NAT feature, read
// from the shared `settings` table (keys `snat_enabled` and
// `local_network`) -- see (*nft.Manager).ApplySNAT for what it drives.
type SNATSettings struct {
	// Enabled mirrors settings.snat_enabled ("1" means on). Anything
	// else, including the key being absent, is off: masquerading every
	// intercepted connection changes what the upstream router sees, so it
	// is strictly opt-in from the dashboard.
	Enabled bool
	// Subnets are the IPv4 CIDRs from settings.local_network, normalized
	// to network form ("192.168.1.5/24" -> "192.168.1.0/24"). Entries
	// that aren't valid IPv4 CIDRs (IPv6, hostnames, typos) are dropped,
	// the same per-entry tolerance common/matching.py's
	// ip_in_configured_lan gives the same setting.
	Subnets []string
}

// ReadSNATSettings reads the SNAT feature's two settings. A missing
// settings row is not an error (Enabled=false, no subnets) -- only a
// failure to open or query the database is.
func ReadSNATSettings(dbPath string) (SNATSettings, error) {
	db, err := sql.Open("sqlite", "file:"+dbPath+"?mode=ro&_busy_timeout=5000")
	if err != nil {
		return SNATSettings{}, fmt.Errorf("open %s: %w", dbPath, err)
	}
	defer db.Close()

	get := func(key string) (string, error) {
		var v sql.NullString
		err := db.QueryRow("SELECT value FROM settings WHERE key = ?", key).Scan(&v)
		if err == sql.ErrNoRows {
			return "", nil
		}
		if err != nil {
			return "", fmt.Errorf("read setting %q: %w", key, err)
		}
		return v.String, nil
	}

	enabled, err := get("snat_enabled")
	if err != nil {
		return SNATSettings{}, err
	}
	network, err := get("local_network")
	if err != nil {
		return SNATSettings{}, err
	}
	return SNATSettings{
		Enabled: strings.TrimSpace(enabled) == "1",
		Subnets: ParseIPv4CIDRs(network),
	}, nil
}

// ParseIPv4CIDRs splits a space-separated CIDR list (the format the
// dashboard's local_network setting is saved in) and returns the valid
// IPv4 entries in network form, sorted and de-duplicated so an unchanged
// setting always produces an identical slice.
// lastIgnoredLocalNetwork is the local_network value whose invalid entries
// were last logged, so the warning appears once per change rather than
// every poll (internal #91).
var lastIgnoredLocalNetwork string

func ParseIPv4CIDRs(raw string) []string {
	seen := map[string]bool{}
	var out []string
	logIgnored := raw != lastIgnoredLocalNetwork
	for _, field := range strings.Fields(raw) {
		_, ipnet, err := net.ParseCIDR(field)
		if err != nil || ipnet.IP.To4() == nil {
			if logIgnored {
				log.Printf("ignoring local_network entry %q for SNAT scoping (not a valid IPv4 CIDR)", field)
				lastIgnoredLocalNetwork = raw
			}
			continue
		}
		cidr := ipnet.String()
		if !seen[cidr] {
			seen[cidr] = true
			out = append(out, cidr)
		}
	}
	sort.Strings(out)
	return out
}

// WriteHealth updates nftables-manager's own health columns
// (nft_mode/nft_last_healthy_at/nft_fail_reason) in interception_runtime
// -- deliberately separate from the ARP-worker-pipeline's mode/
// last_healthy_at/fail_open_reason columns (see common/db.py's schema
// comment) so the two subsystems never clobber each other's status in
// the shared singleton row. Pass a nil failReason to report success.
//
// nft_last_healthy_at is only ever advanced on a successful ("running")
// report -- mirroring controller/health.py's own
// report_healthy()/report_fail_open() split, where report_fail_open()
// leaves it untouched. Advancing it unconditionally (including on
// fail-open reports) would let a continuously failing-but-still-polling
// nftables-manager keep refreshing its own "last healthy" timestamp
// forever, defeating the dashboard's staleness check
// (dashboard/dashboard.py's _is_stale).
func WriteHealth(dbPath, mode string, failReason error) error {
	// _busy_timeout=5000: see ReadDesiredPolicy's own comment above --
	// this write path races dashboard/proxy/controller's own writes to
	// the same file, so it needs the same wait-for-the-lock behavior.
	db, err := sql.Open("sqlite", dbPath+"?_busy_timeout=5000")
	if err != nil {
		return fmt.Errorf("open %s: %w", dbPath, err)
	}
	defer db.Close()

	var reason sql.NullString
	if failReason != nil {
		reason = sql.NullString{String: failReason.Error(), Valid: true}
	}

	var healthyAt sql.NullString
	if mode != "fail_open" {
		healthyAt = sql.NullString{String: nowISO(), Valid: true}
	}

	_, err = db.Exec(
		"INSERT INTO interception_runtime (singleton_id, nft_mode, nft_last_healthy_at, nft_fail_reason, nft_last_reported_at) "+
			"VALUES (1, ?, ?, ?, ?) "+
			"ON CONFLICT(singleton_id) DO UPDATE SET nft_mode = excluded.nft_mode, "+
			// COALESCE, not a plain assignment: on a fail_open report
			// healthyAt is NULL, and this keeps whatever nft_last_healthy_at
			// already held rather than wiping it to NULL.
			"nft_last_healthy_at = COALESCE(excluded.nft_last_healthy_at, nft_last_healthy_at), "+
			"nft_fail_reason = excluded.nft_fail_reason, "+
			// Stamped on every report, healthy or not (internal #119).
			"nft_last_reported_at = excluded.nft_last_reported_at",
		mode, healthyAt, reason, nowISO(),
	)
	if err != nil {
		return fmt.Errorf("write health: %w", err)
	}
	return nil
}

// nowISO matches common/db.py's now_iso() format exactly
// ("%Y-%m-%dT%H:%M:%SZ") -- other code in this project relies on that
// format being lexicographically comparable (see db.py's
// iso_secs_ago() docstring), so writing SQLite's own datetime('now')
// format here instead would quietly break that assumption for anything
// that later compares nft_last_healthy_at against a Python-written
// timestamp.
func nowISO() string {
	return time.Now().UTC().Format("2006-01-02T15:04:05") + "Z"
}
