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

	"github.com/J1nx888/parental_proxy/phase3/gocommon/sqlitedb"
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

	// DNS-pinned connections' blocking (internal #134 phase 2): the devices that
	// block, and the allow-listed destinations (IPv4 CIDRs). Absent from a
	// policy an older controller wrote, so empty: nothing blocks.
	PinEnforce  []string `json:"pin_enforce"`
	PinExpected []string `json:"pin_expected"`

	// The tunnel addresses checked like authenticated devices (internal #214).
	// Absent from an older controller's policy, so empty.
	TunnelPin []string `json:"tunnel_pin"`

	// Set while interception is turned off from the dashboard (internal #142).
	InterceptionOff bool `json:"interception_off"`
}

// Store is this process's connection to the shared database for one poll
// cycle: every read and write in the cycle shares it, and the next cycle
// opens a new one, so a database file put back by hand is picked up within
// one poll interval. It used to open a handle per call, about 7 a cycle
// (internal #463).
type Store struct {
	db *sql.DB
}

// Open returns a Store on dbPath. Nothing is read until a method runs.
func Open(dbPath string) (*Store, error) {
	db, err := sqlitedb.Open(dbPath, sqlitedb.ReadWriteCreate)
	if err != nil {
		return nil, err
	}

	db.SetMaxOpenConns(1)
	return &Store{db: db}, nil
}

// Close releases the connection.
func (s *Store) Close() error {
	return s.db.Close()
}

// Policy is one read of desired_policy_json: the sets to enforce and
// whether interception is turned off from the dashboard (internal #142).
type Policy struct {
	Sets            policy.DesiredPolicy
	InterceptionOff bool
}

// ReadPolicy reads and parses desired_policy_json once. Returns
// ErrNoDesiredPolicy (see its own doc comment) if the row or column
// doesn't exist/isn't set yet -- callers must NOT treat that the same as
// a real, controller-computed empty policy, and must treat it as
// interception on.
func (s *Store) ReadPolicy() (Policy, error) {
	raw, err := s.readDesiredPolicyJSON()
	if err != nil {
		return Policy{}, err
	}

	var wire desiredPolicyWire
	if err := json.Unmarshal([]byte(raw), &wire); err != nil {
		return Policy{}, fmt.Errorf("parse desired_policy_json: %w", err)
	}

	sets := policy.DesiredPolicy{
		Authenticated:   validIPv4s("authenticated", wire.Authenticated),
		Unauthenticated: validIPv4s("unauthenticated", wire.Unauthenticated),
		Bypass:          validIPv4s("bypass", wire.Bypass),
		Quarantine:      validIPv4s("quarantine", wire.Quarantine),
		Bump:            validIPv4s("bump", wire.Bump),
		PinEnforce:      validIPv4s("pin_enforce", wire.PinEnforce),
		PinExpected:     validIPv4Nets("pin_expected", wire.PinExpected),
		TunnelPin:       validIPv4s("tunnel_pin", wire.TunnelPin),
	}
	return Policy{Sets: sets, InterceptionOff: wire.InterceptionOff}, nil
}

// readDesiredPolicyJSON returns the desired_policy_json column, or
// ErrNoDesiredPolicy when the row or the value is missing.
func (s *Store) readDesiredPolicyJSON() (string, error) {
	var raw sql.NullString
	err := s.db.QueryRow(
		"SELECT desired_policy_json FROM interception_runtime WHERE singleton_id = 1",
	).Scan(&raw)
	if err == sql.ErrNoRows {
		return "", ErrNoDesiredPolicy
	}
	if err != nil {
		return "", fmt.Errorf("query interception_runtime: %w", err)
	}
	if !raw.Valid {
		return "", ErrNoDesiredPolicy
	}
	return raw.String, nil
}

// validIPv4s drops any entry that isn't a well-formed IPv4 address,
// logging each one dropped, so a single malformed entry (a Python-side
// bug, encoding issue, or a future non-IPv4 device record) can't fail
// policy.Reconcile's downstream atomic knftables transaction and block
// every OTHER legitimate change computed that cycle. Each kept entry is
// written in dotted form: an IPv4-mapped `::ffff:192.168.1.10` passes the
// check but nft refuses it in an IPv4 set (internal #463).
func validIPv4s(setName string, ips []string) []string {
	out := make([]string, 0, len(ips))
	for _, value := range ips {
		ip := net.ParseIP(value).To4()
		if ip == nil {
			log.Printf("dropping malformed IPv4 entry %q from desired %s set", value, setName)
			continue
		}
		out = append(out, ip.String())
	}
	return out
}

// validIPv4Nets keeps the IPv4 networks of `nets` in their canonical form
// (the network address and prefix, or a bare address for a /32: how nft
// lists an interval set's elements, so ReadActual's diff matches) and logs
// and drops anything else.
//
// A network that overlaps one kept earlier is dropped too: nft refuses
// overlapping intervals, and ApplyDiffs runs every set's changes in one
// transaction, so one overlap would stop every set from updating. The
// dashboard refuses overlaps when they are entered.
func validIPv4Nets(setName string, nets []string) []string {
	out := make([]string, 0, len(nets))
	var kept []*net.IPNet
	for _, value := range nets {
		network := parseIPv4Net(value)
		if network == nil {
			log.Printf("dropping malformed IPv4 network %q from desired %s set", value, setName)
			continue
		}
		if overlapsAny(network, kept) {
			log.Printf("dropping IPv4 network %q from desired %s set: it overlaps another", value, setName)
			continue
		}
		kept = append(kept, network)
		if ones, _ := network.Mask.Size(); ones == 32 {
			out = append(out, network.IP.String())
		} else {
			out = append(out, network.String())
		}
	}
	return out
}

// parseIPv4Net is `value` (a CIDR, or a bare address meaning /32) as its
// network, or nil.
func parseIPv4Net(value string) *net.IPNet {
	if ip := net.ParseIP(value).To4(); ip != nil {
		return &net.IPNet{IP: ip, Mask: net.CIDRMask(32, 32)}
	}
	_, network, err := net.ParseCIDR(value)
	if err != nil || network.IP.To4() == nil {
		return nil
	}
	return &net.IPNet{IP: network.IP.To4(), Mask: network.Mask}
}

func overlapsAny(network *net.IPNet, others []*net.IPNet) bool {
	for _, other := range others {
		if other.Contains(network.IP) || network.Contains(other.IP) {
			return true
		}
	}
	return false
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
func (s *Store) ReadSNATSettings() (SNATSettings, error) {
	enabled, err := s.readSetting("snat_enabled")
	if err != nil {
		return SNATSettings{}, err
	}
	network, err := s.readSetting("local_network")
	if err != nil {
		return SNATSettings{}, err
	}
	return SNATSettings{
		Enabled: strings.TrimSpace(enabled) == "1",
		Subnets: ParseIPv4CIDRs(network),
	}, nil
}

// lastIgnoredLocalNetwork is the local_network value whose invalid entries
// were last logged, so the warning appears once per change rather than
// every poll (internal #91).
var lastIgnoredLocalNetwork string

// ParseIPv4CIDRs splits a space-separated CIDR list (the format the
// dashboard's local_network setting is saved in) and returns the valid
// IPv4 entries in network form, sorted and de-duplicated so an unchanged
// setting always produces an identical slice. A network inside another is
// left out: it adds nothing, and nft refuses overlapping elements in an
// interval set, so lan_v4 would never load (internal #463).
func ParseIPv4CIDRs(raw string) []string {
	var networks []*net.IPNet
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
		networks = append(networks, ipnet)
	}

	// Widest first: two IPv4 networks that overlap are nested, so each one
	// that overlaps a kept network lies inside it (or repeats it).
	sort.SliceStable(networks, func(i, j int) bool {
		iOnes, _ := networks[i].Mask.Size()
		jOnes, _ := networks[j].Mask.Size()
		return iOnes < jOnes
	})
	var kept []*net.IPNet
	var out []string
	for _, network := range networks {
		if overlapsAny(network, kept) {
			continue
		}
		kept = append(kept, network)
		out = append(out, network.String())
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
func (s *Store) WriteHealth(mode string, failReason error) error {
	var reason sql.NullString
	if failReason != nil {
		reason = sql.NullString{String: failReason.Error(), Valid: true}
	}

	var healthyAt sql.NullString
	if mode != "fail_open" {
		healthyAt = sql.NullString{String: nowISO(), Valid: true}
	}

	_, err := s.db.Exec(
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

// readSetting returns a setting's value, or "" when there is no row.
func (s *Store) readSetting(key string) (string, error) {
	var v sql.NullString
	err := s.db.QueryRow("SELECT value FROM settings WHERE key = ?", key).Scan(&v)
	if err == sql.ErrNoRows {
		return "", nil
	}
	if err != nil {
		return "", fmt.Errorf("read setting %q: %w", key, err)
	}
	return v.String, nil
}

// nowISO matches common/db.py's now_iso() format exactly
// ("%Y-%m-%dT%H:%M:%SZ") -- other code in this project relies on that
// format being lexicographically comparable (see db.py's
// iso_secs_ago() docstring), so writing SQLite's own datetime('now')
// format here instead would quietly break that assumption for anything
// that later compares nft_last_healthy_at against a Python-written
// timestamp.
func nowISO() string {
	return isoAt(time.Now())
}

// isoAt is nowISO's format for any instant.
func isoAt(t time.Time) string {
	return t.UTC().Format("2006-01-02T15:04:05") + "Z"
}
