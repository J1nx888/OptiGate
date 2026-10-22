//go:build linux

// Package nft adapts sigs.k8s.io/knftables to the pure
// policy.Reconcile/ResolveConflicts logic in ../policy. This is the one
// piece of nftables-manager that actually needs CAP_NET_ADMIN.
package nft

import (
	"context"
	"fmt"
	"log"
	"net"
	"net/url"
	"strings"

	"sigs.k8s.io/knftables"

	"github.com/J1nx888/parental_proxy/phase3/nftables-manager/internal/policy"
)

// Manager wraps a knftables.Interface scoped to the dedicated
// "optigate" table for everything except one deliberate,
// narrow exception: dockerUserNft, used only to fix the FORWARD-chain
// black hole documented on ensureDockerUserException below. Every
// other method on this type only ever touches "optigate".
type Manager struct {
	nft knftables.Interface

	// dockerUserNft is scoped to the "ip filter" table Docker itself
	// creates and manages -- see ensureDockerUserException's own doc
	// comment for why this single, narrow exception exists.
	dockerUserNft knftables.Interface

	// legacyNfts holds one interface per legacyTableNames entry, used
	// only by pruneLegacyTables to delete tables a pre-rename version of
	// this binary left behind. New() populates it; a directly-built
	// Manager{} leaves it nil and pruneLegacyTables is then a no-op,
	// same treatment ensureDockerUserException gives a nil
	// dockerUserNft.
	legacyNfts map[string]knftables.Interface

	// dnsRedirectPort is the local port baselineRules() redirects
	// port-53/853 traffic to -- AdGuard's own DNS listener. Zero value
	// (every existing test's plain Manager{...} struct literal, and any
	// caller that doesn't care) falls back to DefaultDNSRedirectPort in
	// baselineRules() below, so this field is optional in practice, not
	// just in name. Configurable because avahi-daemon (mDNS), a common
	// default package on Debian/Ubuntu, already squats the previous
	// hardcoded :5353 default on many boxes -- see docker-compose.yml's
	// ADGUARD_DNS_PORT and this binary's own -dns-redirect-port flag.
	dnsRedirectPort int

	// selfIP is this box's own LAN IP (e.g. "192.168.1.200"), used by
	// baselineRules() below to exclude traffic addressed to the box
	// itself from bump_v4's Squid redirect. Empty string (every existing
	// test's plain Manager{...} struct literal, and any caller that
	// doesn't know its own LAN IP) means baselineRules() just omits the
	// exception rules entirely -- same "not configured, not an error"
	// treatment common/optigate_rewrite.py's parse_block_page_ip()
	// already gives the identical fact on the Python side.
	selfIP string

	// snatApplied is the masquerade rule text ApplySNAT last wrote
	// successfully ("" = chain confirmed empty), so an unchanged config
	// costs no kernel transaction. nil means "unknown" -- the state after
	// New(), and again after every EnsureBaseline, which empties the
	// chain.
	snatApplied *string

	// lanApplied is the lanSet content ApplyLANNets last wrote (internal #131),
	// nil when unknown; same role as snatApplied.
	lanApplied *string

	// gatewayIP is the LAN gateway (validated IPv4, or ""), left out of
	// unseen-sender detection -- see unseenRule.
	gatewayIP string

	// nftJSON runs `nft <args>` and returns its output; nil means the real
	// binary. Only ReadUnpinned uses it (internal #134), for per-element counters
	// knftables doesn't return; tests substitute canned output.
	nftJSON func(ctx context.Context, args ...string) ([]byte, error)
}

// dnsPort is AdGuard's DNS listener port: dnsRedirectPort, or
// DefaultDNSRedirectPort when unset.
func (m *Manager) dnsPort() int {
	if m.dnsRedirectPort == 0 {
		return DefaultDNSRedirectPort
	}
	return m.dnsRedirectPort
}

// SetGatewayIP sets the gateway address unseen-sender detection ignores.
// Call before EnsureBaseline; anything but a plain IPv4 address is
// treated as unset.
func (m *Manager) SetGatewayIP(ip string) {
	m.gatewayIP = ValidGatewayIP(ip)
}

// DefaultDNSRedirectPort is used whenever a Manager's dnsRedirectPort is
// left at its zero value -- see that field's own comment. 5354, not
// 5353: the latter is IANA-registered for mDNS and a common default
// package (avahi-daemon) on many Linux distributions already binds it,
// so picking a merely-different-by-convention neighbor keeps this
// project from being the second thing fighting over the same
// well-known port on someone else's box.
const DefaultDNSRedirectPort = 5354

// allManagedSets is every nftables set this package creates and reads
// -- policy.AllSetNames' four mutually-exclusive classes plus the
// orthogonal policy.SetBump. Deliberately not the same slice as
// policy.AllSetNames: that list's contract is "priority-ordered,
// mutually exclusive" (see its doc comment), which bump_v4 doesn't
// satisfy, but EnsureBaseline/ReadActual just need "every set this
// process manages," so they get their own list instead of overloading
// AllSetNames' meaning.
var allManagedSets = append(append([]policy.SetName{}, policy.AllSetNames...), policy.SetBump)

// New opens a knftables interface for the `inet` family's
// "optigate" table, plus a second interface scoped to Docker's
// own "ip filter" table (see ensureDockerUserException). Requires
// CAP_NET_ADMIN. dnsRedirectPort of 0 means DefaultDNSRedirectPort --
// see that field's own comment. selfIP of "" means baselineRules()
// installs no self-IP exception -- see that field's own comment; use
// SelfIPFromDashboardURL to derive it from this project's existing
// DASHBOARD_URL setting rather than inventing a second one.
func New(dnsRedirectPort int, selfIP string) (*Manager, error) {
	nft, err := knftables.New(knftables.InetFamily, "optigate")
	if err != nil {
		return nil, fmt.Errorf("open knftables interface: %w", err)
	}
	dockerUserNft, err := knftables.New(knftables.IPv4Family, "filter")
	if err != nil {
		return nil, fmt.Errorf("open knftables interface for docker's ip filter table: %w", err)
	}
	legacyNfts := make(map[string]knftables.Interface, len(legacyTableNames))
	for _, name := range legacyTableNames {
		legacy, err := knftables.New(knftables.InetFamily, name)
		if err != nil {
			return nil, fmt.Errorf("open knftables interface for legacy table %q: %w", name, err)
		}
		legacyNfts[name] = legacy
	}
	return &Manager{
		nft:             nft,
		dockerUserNft:   dockerUserNft,
		legacyNfts:      legacyNfts,
		dnsRedirectPort: dnsRedirectPort,
		selfIP:          selfIP,
	}, nil
}

// SelfIPFromDashboardURL extracts a literal IPv4 host from a
// DASHBOARD_URL-shaped value (e.g. "http://192.168.1.200:8787" ->
// "192.168.1.200") -- the Go-side equivalent of
// common/optigate_rewrite.py's parse_block_page_ip(), which already
// does this identical extraction for the Python side. DASHBOARD_URL is
// this project's one existing source of truth for "this box's own LAN
// IP" (docker-compose.yml's controller service already requires it) --
// deliberately reused here rather than introducing a second,
// separately-configured self-IP setting that could silently drift from
// it if only one were ever updated. Returns "" for anything that isn't
// a plain IPv4 host (a real hostname, an unset/malformed URL, or an
// IPv6 literal) -- same "not configured, not an error" treatment the
// Python original gives it: baselineRules() just skips the self-IP
// exception rules entirely rather than failing.
func SelfIPFromDashboardURL(dashboardURL string) string {
	if dashboardURL == "" {
		return ""
	}
	u, err := url.Parse(dashboardURL)
	if err != nil {
		return ""
	}
	ip := net.ParseIP(u.Hostname())
	if ip == nil || ip.To4() == nil {
		return ""
	}
	return ip.String()
}

// EnsureBaseline creates the table, the five named sets (allManagedSets), and the
// prerouting redirect chain if they don't already exist, and
// (re-)establishes the redirect rules -- fully idempotent, safe to
// call on every startup regardless of whether the table already has
// the baseline from a previous run (e.g. this process restarting under
// systemd's Restart=on-failure). Matches
// the internal design notes section 5's skeleton exactly;
// keep the two in sync if either changes.
//
// The table/set/chain Add() calls are natively idempotent (knftables'
// Add is "ensure it exists," matching `nft add table` etc.) -- the one
// piece that ISN'T is rules, which Add() always appends rather than
// deduplicating by content (rules have no name/identity the way
// tables/sets/chains do). Flushing the chain before re-adding the
// rules is what makes a second EnsureBaseline call converge back to
// exactly the baseline rule set instead of appending a duplicate copy
// every restart -- verified by TestEnsureBaseline_IsIdempotentAcrossRepeatedCalls.
func (m *Manager) EnsureBaseline(ctx context.Context) error {
	if err := m.pruneLegacyTables(ctx); err != nil {
		return err
	}

	tx := m.nft.NewTransaction()

	tx.Add(&knftables.Table{
		Comment: knftables.PtrTo("optigate interception policy -- see the internal development log"),
	})

	for _, name := range allManagedSets {
		tx.Add(&knftables.Set{
			Name:  string(name),
			Type:  "ipv4_addr",
			Flags: []knftables.SetFlag{knftables.IntervalFlag},
		})
	}
	for _, set := range unseenSets() {
		tx.Add(set)
	}
	// Before containChain's rules below, which refer to its guard map.
	addPinningBaseline(tx)

	tx.Add(&knftables.Chain{
		Name:     "prerouting",
		Type:     knftables.PtrTo(knftables.NATType),
		Hook:     knftables.PtrTo(knftables.PreroutingHook),
		Priority: knftables.PtrTo(knftables.DNATPriority),
	})

	// Clear any rules a previous EnsureBaseline call left in this chain
	// before re-adding the baseline below -- a no-op the very first time
	// (empty chain), and what makes a restart not duplicate rules.
	tx.Flush(&knftables.Chain{Name: "prerouting"})

	for _, rule := range m.baselineRules() {
		tx.Add(&knftables.Rule{Chain: "prerouting", Rule: rule})
	}

	// The postrouting chain is always created, but left EMPTY here: its
	// only rule is the opt-in masquerade ApplySNAT installs (see there).
	// Flushing it makes a restart converge on "feature off" until the
	// next reconcile tick re-applies whatever the dashboard says.
	tx.Add(&knftables.Chain{
		Name:     snatChain,
		Type:     knftables.PtrTo(knftables.NATType),
		Hook:     knftables.PtrTo(knftables.PostroutingHook),
		Priority: knftables.PtrTo(knftables.SNATPriority),
	})
	tx.Flush(&knftables.Chain{Name: snatChain})

	// Forward containment (internal #59): unauthenticated (captive-portal) and
	// quarantined devices must not get anything forwarded. Their DNS and
	// portal redirects happen in prerouting, before this hook, so those
	// still work. This used to rely entirely on Docker's own FORWARD
	// policy being DROP, which Docker only sets when it is the one enabling
	// ip_forward -- on a host that enabled forwarding first, every
	// PREAUTH device got full internet around the portal.
	tx.Add(&knftables.Chain{
		Name:     containChain,
		Type:     knftables.PtrTo(knftables.FilterType),
		Hook:     knftables.PtrTo(knftables.ForwardHook),
		Priority: knftables.PtrTo(knftables.FilterPriority),
	})
	tx.Flush(&knftables.Chain{Name: containChain})
	for _, rule := range containRules {
		tx.Add(&knftables.Rule{Chain: containChain, Rule: rule})
	}

	if err := m.nft.Run(ctx, tx); err != nil {
		return err
	}
	m.snatApplied = nil // the chain was just emptied; forget what ApplySNAT last wrote
	m.lanApplied = nil  // lanSet may have just been (re)created empty

	return m.ensureDockerUserException(ctx)
}

// RepairBaseline re-runs EnsureBaseline when the kernel no longer holds
// the complete baseline -- the table, every managed set, both chains, the
// prerouting rule count, and the DOCKER-USER exception -- and reports
// whether it had to. Meant for every reconcile tick (internal #48): EnsureBaseline
// used to run only at startup, so anything that removed the table or a
// rule (`systemctl restart nftables` with the stock `flush ruleset`, a
// firewall tool reloading) left intercepted devices forwarded with no DNS
// redirect, quarantine drop or Squid redirect until the container
// restarted, while the loop sat in fail_open. It does nothing when the
// baseline is intact, because EnsureBaseline empties the SNAT chain and a
// flush-and-reapply every tick would leave new connections un-NATed for
// a moment each time.
func (m *Manager) RepairBaseline(ctx context.Context) (bool, error) {
	if m.baselineIntact(ctx) {
		return false, nil
	}
	return true, m.EnsureBaseline(ctx)
}

func (m *Manager) baselineIntact(ctx context.Context) bool {
	rules, err := m.nft.ListRules(ctx, "prerouting")
	if err != nil || len(rules) != len(m.baselineRules()) {
		return false
	}
	if _, err := m.nft.ListRules(ctx, snatChain); err != nil {
		return false
	}
	if contain, err := m.nft.ListRules(ctx, containChain); err != nil || len(contain) != len(containRules) {
		return false
	}
	for _, name := range allManagedSets {
		if _, err := m.nft.ListElements(ctx, "set", string(name)); err != nil {
			return false
		}
	}
	for _, set := range unseenSets() {
		if _, err := m.nft.ListElements(ctx, "set", set.Name); err != nil {
			return false
		}
	}
	if !m.pinningIntact(ctx) {
		return false
	}
	return m.dockerUserExceptionPresent(ctx)
}

// dockerUserExceptionPresent reports whether the DOCKER-USER accept rule
// is in place. A missing DOCKER-USER chain counts as present: that is the
// case ensureDockerUserException deliberately skips, and treating it as
// broken would re-run EnsureBaseline every tick.
func (m *Manager) dockerUserExceptionPresent(ctx context.Context) bool {
	if m.dockerUserNft == nil {
		return true
	}
	rules, err := m.dockerUserNft.ListRules(ctx, "DOCKER-USER")
	if err != nil {
		return true
	}
	for _, rule := range rules {
		if rule.Comment != nil && *rule.Comment == dockerUserComment {
			return true
		}
	}
	return false
}

// containChain is the forward-hook filter chain holding containRules.
const containChain = "forward_contain"

// containRules drop forwarded traffic from devices that must not reach
// anything beyond the box's own redirects (see EnsureBaseline, internal #59).
var containRules = []string{
	"ip saddr @unauthenticated_v4 counter drop",
	"ip saddr @quarantine_v4 counter drop",
	// DNS-pinned connections (internal #134): into the check only while the
	// guard map says so -- see pinned.go.
	pinGuardRule,
}

// snatChain is the postrouting NAT chain in the "optigate" table that
// holds the opt-in masquerade rule (see ApplySNAT).
const snatChain = "postrouting"

// snatComment tags the masquerade rule so it's recognizable in `nft list
// ruleset` output.
const snatComment = "optigate: masquerade intercepted LAN->WAN so replies return via this box"

// SNATConfig is the desired state of the source-NAT feature.
type SNATConfig struct {
	// Enabled turns the masquerade rule on. Off means the postrouting
	// chain stays empty and nothing is NATed.
	Enabled bool
	// Subnets are the IPv4 CIDRs the rule is scoped to: only connections
	// whose source is inside one of them AND whose destination is outside
	// all of them are masqueraded, so LAN-to-LAN traffic keeps its real
	// source address. Enabled with no Subnets installs nothing -- an
	// unscoped masquerade would be strictly broader than what the operator
	// asked for.
	Subnets []string
}

// snatRule builds the single postrouting rule for cfg, or "" if cfg
// describes no rule (disabled, or enabled without any subnet).
//
// `ct mark 0x1` limits it to connections the prerouting chain already
// classified as forwardable (bypass_v4/authenticated_v4 -- see
// baselineRules), so quarantined/unauthenticated devices' traffic is never
// NATed on its way to being dropped. `ip saddr`/`ip daddr` make it
// IPv4-only, and the destination exclusion keeps LAN-internal flows
// unmodified.
func snatRule(cfg SNATConfig) string {
	if !cfg.Enabled || len(cfg.Subnets) == 0 {
		return ""
	}
	set := "{ " + strings.Join(cfg.Subnets, ", ") + " }"
	return fmt.Sprintf("ct mark 0x1 ip saddr %s ip daddr != %s counter masquerade", set, set)
}

// ApplySNAT converges the postrouting chain on cfg. It is cheap to call
// every reconcile tick: nothing is sent to the kernel unless cfg differs
// from what this Manager last successfully applied, so the rule's counter
// isn't reset every few seconds. Flush-and-re-add happen in one atomic
// transaction, so there is never a moment with the chain half-built.
//
// Note: NAT only applies to connections that START while the rule is
// present. Turning the feature on does not fix flows already open, and
// turning it off leaves already-NATed flows translated until they end
// (conntrack keeps their binding).
func (m *Manager) ApplySNAT(ctx context.Context, cfg SNATConfig) error {
	rule := snatRule(cfg)
	if m.snatApplied != nil && *m.snatApplied == rule {
		return nil
	}
	if cfg.Enabled && rule == "" {
		log.Printf("snat_enabled is on but local_network has no valid IPv4 CIDR -- installing no masquerade rule")
	}

	tx := m.nft.NewTransaction()
	tx.Add(&knftables.Chain{
		Name:     snatChain,
		Type:     knftables.PtrTo(knftables.NATType),
		Hook:     knftables.PtrTo(knftables.PostroutingHook),
		Priority: knftables.PtrTo(knftables.SNATPriority),
	})
	tx.Flush(&knftables.Chain{Name: snatChain})
	if rule != "" {
		tx.Add(&knftables.Rule{
			Chain:   snatChain,
			Rule:    rule,
			Comment: knftables.PtrTo(snatComment),
		})
	}
	if err := m.nft.Run(ctx, tx); err != nil {
		return fmt.Errorf("apply snat rule: %w", err)
	}
	m.snatApplied = &rule
	if rule == "" {
		log.Print("snat: masquerade rule removed")
	} else {
		log.Printf("snat: masquerade rule installed for %v", cfg.Subnets)
	}
	return nil
}

// legacyTableNames are `inet` tables an EARLIER version of this
// project's nftables-manager created and owned, before a rename. They
// are NOT this version's `optigate` table and nothing here writes to
// them any more -- but a table left in the kernel keeps enforcing its
// last-written rules forever, and because it is registered at the same
// prerouting/dstnat hook as the current table, its stale device-set
// membership silently shadows the live policy (a device still sitting
// in an abandoned legacy table's set can be force-redirected regardless
// of its correct classification in the current table). pruneLegacyTables
// deletes them on every startup.
var legacyTableNames = []string{"parental_proxy"}

// pruneLegacyTables deletes every table in legacyNfts if present,
// tolerating "already gone" (knftables.IsNotFound) so it is a no-op on
// every box that never ran the pre-rename version and on every restart
// after the first cleanup. Runs before EnsureBaseline builds the
// current table so there is never a moment where both a legacy table
// and the current one are live at the same hook. A directly-built
// Manager{} (legacyNfts nil -- every existing test, and any caller that
// only needs the current table) is a no-op, same as
// ensureDockerUserException with a nil dockerUserNft.
func (m *Manager) pruneLegacyTables(ctx context.Context) error {
	for name, legacy := range m.legacyNfts {
		tx := legacy.NewTransaction()
		tx.Delete(&knftables.Table{})
		if err := legacy.Run(ctx, tx); err != nil && !knftables.IsNotFound(err) {
			return fmt.Errorf("delete legacy table inet %q: %w", name, err)
		}
	}
	return nil
}

// Teardown removes the "optigate" table entirely (the Go equivalent of
// `nft delete table inet optigate`) and the one rule this project adds
// outside it (see ensureDockerUserException). Without this, SIGTERM
// would leave every baseline redirect rule active in the kernel with
// the managing process gone, requiring a manual `sudo nft delete table
// inet optigate` on the host to return the box to normal pass-through.
// Tolerates the table already being gone (knftables' IsNotFound), so
// this is safe to call even if EnsureBaseline was never reached (e.g.
// this process crashed during its own startup) -- same "call it
// unconditionally, let idempotency do the work" style as EnsureBaseline
// itself.
func (m *Manager) Teardown(ctx context.Context) error {
	tx := m.nft.NewTransaction()
	tx.Delete(&knftables.Table{})
	if err := m.nft.Run(ctx, tx); err != nil && !knftables.IsNotFound(err) {
		return fmt.Errorf("delete optigate table: %w", err)
	}

	return m.removeDockerUserException(ctx)
}

// removeDockerUserException undoes ensureDockerUserException's own
// insert, by the same comment-match that function already uses to
// avoid duplicating it on every EnsureBaseline call -- see that
// function's doc comment for the full reasoning. Never touches
// DOCKER-USER itself (deleting or flushing the whole chain isn't this
// project's business, only removing the one rule it added).
func (m *Manager) removeDockerUserException(ctx context.Context) error {
	if m.dockerUserNft == nil {
		// Same "nothing to do" case EnsureBaseline's own
		// ensureDockerUserException documents for a Manager built
		// directly rather than via New().
		return nil
	}
	existing, err := m.dockerUserNft.ListRules(ctx, "DOCKER-USER")
	if err != nil {
		log.Printf("DOCKER-USER chain not found (%v) -- nothing to remove", err)
		return nil
	}

	tx := m.dockerUserNft.NewTransaction()
	found := false
	for _, rule := range existing {
		if rule.Comment != nil && *rule.Comment == dockerUserComment {
			tx.Delete(&knftables.Rule{Chain: "DOCKER-USER", Handle: rule.Handle})
			found = true
		}
	}
	if !found {
		return nil
	}
	return m.dockerUserNft.Run(ctx, tx)
}

// dockerUserComment tags the one rule this project ever adds outside
// its own table, so ensureDockerUserException can find and replace
// exactly that rule (and nothing else a human or another tool put in
// DOCKER-USER) on every restart, instead of accumulating a duplicate
// copy each time -- the same idempotency goal EnsureBaseline's own
// Flush-then-readd achieves within "optigate" itself, just done
// by comment-matching here since flushing the whole chain would be
// unsafe (DOCKER-USER isn't ours to clear).
const dockerUserComment = "optigate: allow marked connections (see knftables_adapter.go)"

// ensureDockerUserException works around a host-networking gap: every
// container in this project runs with network_mode: host, so Docker's
// own bridge-network NAT/isolation rules (the "ip filter" table's
// DOCKER*/DOCKER-USER chains, auto-created the moment the Docker daemon
// starts, independent of whether any bridge container ever runs)
// provide this project literally nothing -- but its FORWARD base
// chain's policy is still `drop` by default (Docker 20.10+), and
// nothing else here tells it otherwise. A base chain's own `accept`
// policy or an early same-hook chain's `accept` verdict does NOT
// override a *different* base chain's later `drop` policy at the same
// hook (an `accept` verdict only means "this particular chain is done
// with the packet," or a *jumped-to* sub-chain -- netfilter still runs
// every other base chain registered at that hook afterward, and any one
// of them returning `drop` is immediately final). The one chain Docker
// guarantees it creates once and never overwrites the contents of --
// specifically so operators can add exactly this kind of exception --
// is DOCKER-USER, jumped to from the very first line of Docker's own
// FORWARD chain, before its policy=drop fallback ever applies.
//
// Sets are table-scoped in nftables, so a rule living in "ip filter"
// can't reference "optigate"'s own @bypass_v4/@authenticated_v4
// sets directly -- conntrack marks bridge the two tables instead:
// baselineRules (in "optigate", evaluated first, at the
// prerouting/dstnat hook) tags every bypass_v4/authenticated_v4
// connection with `ct mark set 0x1`, a kernel-wide, table-independent
// property; this function's one rule in DOCKER-USER then just checks
// that mark. `ct mark` (not `meta mark`) specifically because it
// persists for the connection's whole lifetime once set on its first
// packet, not just the packet that set it -- exactly what's needed
// since the mark is set in prerouting but read again later at the
// forward hook.
//
// Deliberately does NOT touch DOCKER-USER at all if it doesn't exist
// (ListRules returns an error) -- most likely explanation is Docker's
// own iptables/nftables management is disabled entirely (e.g.
// "iptables": false in daemon.json), in which case there's no
// Docker-installed drop policy to work around in the first place, and
// forcing the chain into existence here would be reaching further
// into Docker's own management than this project has any business
// doing. Logged, not fatal -- EnsureBaseline's caller decides whether
// that's acceptable for its environment.
func (m *Manager) ensureDockerUserException(ctx context.Context) error {
	if m.dockerUserNft == nil {
		// A Manager built directly (every existing test, and any future
		// caller that only needs the "optigate" side) rather than
		// via New() -- same "nothing to do" outcome as the chain not
		// existing below, just without a real interface to even try.
		return nil
	}
	existing, err := m.dockerUserNft.ListRules(ctx, "DOCKER-USER")
	if err != nil {
		log.Printf("DOCKER-USER chain not found (%v) -- skipping the forwarding-permit rule; "+
			"this is expected if Docker's own iptables management is disabled, otherwise "+
			"forwarded traffic for bypass/authenticated devices may be silently dropped", err)
		return nil
	}

	tx := m.dockerUserNft.NewTransaction()
	for _, rule := range existing {
		if rule.Comment != nil && *rule.Comment == dockerUserComment {
			tx.Delete(&knftables.Rule{Chain: "DOCKER-USER", Handle: rule.Handle})
		}
	}
	tx.Insert(&knftables.Rule{
		Chain:   "DOCKER-USER",
		Rule:    "ct mark 0x1 counter accept",
		Comment: knftables.PtrTo(dockerUserComment),
	})
	return m.dockerUserNft.Run(ctx, tx)
}

// baselineRules are the redirect rules from the design skeleton,
// applied in the order given (evaluation order matters -- bypass must
// be checked, and short-circuit via `return`, before anything else).
//
// authenticated_v4 carries only its DNS redirect below; bump_v4
// independently carries the tcp 80/443 redirect to Squid's intercept
// ports, and composes with (does not replace) authenticated_v4 -- a
// device is normally a member of both, since Squid access is a
// separate, admin-chosen per-device opt-in, not a consequence of plain
// authentication. Squid itself narrows this all-or-nothing per-device
// redirect down to specific domains via its own SNI splice/bump logic
// (nftables can't see hostnames below the TLS layer, so it can't be
// selective by domain the way Squid can).
//
// tcp dport 853 (DNS-over-TLS) is redirected alongside port 53: a
// device with DoT enabled (e.g. Android's one-tap Settings > Private
// DNS, no browser setting or technical skill needed) would otherwise
// resolve every domain via an encrypted TLS session straight to
// whatever public resolver it's pointed at, with AdGuard's domain/
// category/schedule/SafeSearch/anti-DoH rules never in the path at all.
// Redirecting to the SAME plain-DNS port already used for port 53 is
// deliberate, not a mistake: AdGuard's listener there speaks plain DNS,
// not TLS, so a redirected DoT ClientHello simply fails the handshake
// (this box has no certificate a random public resolver's hostname
// would validate against, and minting one would mean actually
// terminating arbitrary TLS, a materially bigger undertaking than
// blocking). A failed handshake is the desired outcome here, matching
// how this project already treats an unconfigured bump-mode domain
// (deny the connection outright, see docs/security/overview.md) rather
// than attempting to impersonate the far end -- most DNS stacks fall
// back to their configured plaintext resolver (which IS then correctly
// filtered) when a DoT upstream is unreachable. No UDP 853 rule needed:
// DNS-over-TLS is TCP-only (RFC 7858).
//
// bump_v4 needs no port-853 rule of its own: a bump-eligible device is
// ALWAYS also a member of authenticated_v4 (see above), so the
// authenticated_v4 rule below already covers it.
//
// Known, pre-existing asymmetry NOT addressed here (flagged for a
// future look): unauthenticated_v4 has no tcp dport 53 rule, only udp
// -- a PREAUTH device using TCP-based plain DNS (large responses, some
// resolvers' defaults) would bypass the DNS redirect the same way DoT
// did, though it can never reach an actual destination beyond this
// box's own :5353 either way once port 853 is closed off, since
// PREAUTH's only other open door is tcp/80 to the captive portal.
//
// The two `ct mark set 0x1` statements mark real traffic for bypass_v4
// (its ordinary, non-redirected browsing) and authenticated_v4 (its
// ordinary web traffic, as opposed to the DNS ports redirected above)
// so it can actually be forwarded back out this single-NIC box to reach
// the real internet -- a genuine `redirect` to a local port isn't the
// right tool for that (there's no local service for it to terminate
// at), so unlike every other line here it doesn't end in a terminal
// verdict. `ct mark` is the intentional choice over `meta mark`: it's
// read again much later, at the forward hook, by
// ensureDockerUserException's rule in a completely different table --
// `ct mark` persists for a connection's whole lifetime once set on its
// first packet, `meta mark` would not still be attached by then (see
// that function's own doc comment for the full reasoning).
// unauthenticated_v4 deliberately gets no such rule -- its only
// legitimate paths are the locally-terminating redirects above;
// anything else (e.g. a raw HTTPS request bypassing the captive portal)
// is meant to fail, the same as any real-world captive portal.
//
// The DNS/DoT redirect target (:5353 below, historically -- see
// DefaultDNSRedirectPort's own comment on why that changed) comes from
// (*Manager).baselineRules() below, not this literal slice -- this
// package-level var exists only so every existing test that references
// `baselineRules` directly by name keeps working unchanged, built via a
// zero-value Manager so it reflects DefaultDNSRedirectPort exactly like
// any other caller that doesn't override the port.
var baselineRules = (&Manager{}).baselineRules()

// baselineRules builds the redirect ruleset using this Manager's own
// dnsRedirectPort (DefaultDNSRedirectPort if left at zero -- see that
// field's own comment). A method, not a package-level literal, so the
// same box's chosen port (e.g. because :5354 also collided with
// something) is reflected everywhere this ruleset gets used, not just
// baked in once at compile time.
//
// Self-IP exception: bump_v4's own two redirect rules below match on
// source IP and destination PORT only, with no destination-IP
// exception for the box's own address, which causes two real problems.
// First, a bump-enabled device's request for the `optigate.home`
// troubleshooting page never reaches dashboard/block_page_server.py's
// real port-80 listener -- it hits Squid first, which has no
// special-case awareness that `optigate.home` is a synthetic system
// hostname, so it shows the box's own IP instead of the requesting
// device's. Second, and worse: when AdGuard DNS-rewrites a hard-denied
// domain to the box's own IP for the friendly block page, the same
// unconditional redirect sweeps a bump-enabled device's HTTPS attempt
// to that rewritten address into Squid too, which then sees a
// connection whose real destination is the box's own IP but whose SNI
// says (say) "www.youtube.com", triggers its own built-in
// Host-header-forgery check, and kills the connection outright --
// invisible to the Report page, since that Squid-internal check fires
// before proxy/authz_helper.py or proxy/sni_helper.py (the only places
// that ever write to access_log) get a chance to run at all.
//
// Fixed here rather than on the Squid side: Squid's Host-header-forgery
// check has no config directive to relax for specific cases, and even
// if it did, a rule keyed to the literal `optigate.home` hostname
// couldn't help the second case -- the SNI Squid sees there is the
// actual denied domain, not `optigate.home`. Excluding the box's own
// destination IP from the redirect instead means traffic addressed to
// the gateway itself never reaches Squid in the first place, regardless
// of what SNI it carries -- matching how a real router already treats
// packets addressed to its own interface. `return` (not `accept`) so
// the packet falls through to this base chain's own policy verdict
// exactly as if bump_v4 had never matched it at all, rather than this
// project asserting a verdict of its own.
//
// Deliberately does NOT touch authenticated_v4/unauthenticated_v4 --
// neither has this specific problem (only bump_v4 redirects port 80/443
// to Squid at all), and touching unauthenticated_v4's own captive-portal
// redirect would be a separate, untested behavior change nobody asked
// for. quarantine_v4 has its own, different exception: see
// quarantineRules. selfIP of "" (no
// DASHBOARD_URL configured, or it's not a plain IPv4 host -- see
// SelfIPFromDashboardURL) means these two exception rules are omitted
// entirely, leaving bump_v4's redirect unchanged.
func (m *Manager) baselineRules() []string {
	port := m.dnsPort()
	rules := []string{"ip saddr @bypass_v4 ct mark set 0x1 return", unseenRule(m.gatewayIP)}
	if m.selfIP != "" {
		rules = append(rules,
			fmt.Sprintf("ip saddr @bump_v4 ip daddr %s tcp dport 80 return", m.selfIP),
			fmt.Sprintf("ip saddr @bump_v4 ip daddr %s tcp dport 443 return", m.selfIP),
			// Symmetry with the two tcp returns above -- nothing on this
			// box listens on udp/443, but keeping the self-IP carve-out
			// on all three protocols/ports means the "traffic to the box
			// itself never enters the interception path" invariant holds
			// no matter what a client sends.
			fmt.Sprintf("ip saddr @bump_v4 ip daddr %s udp dport 443 return", m.selfIP),
		)
	}
	rules = append(rules,
		"ip saddr @bump_v4 tcp dport 80 redirect to :3129",
		"ip saddr @bump_v4 tcp dport 443 redirect to :3130",
		// QUIC / HTTP-3 (udp/443) has no ssl-bump equivalent -- there is
		// no forged-certificate MITM for it -- so a bump device left
		// free to use it sends every HTTPS request over a path Squid
		// can't see: per-domain, per-path and per-show rules, plus all
		// Report-page logging, silently bypassed. Browsers that negotiate
		// QUIC via Alt-Svc after their first TCP request (e.g. Chrome)
		// can stay on it indefinitely without falling back to TCP.
		// Dropping udp/443 forces that fallback to tcp/443, which the
		// rule directly above redirects into Squid -- the standard fix
		// every intercepting proxy uses, since QUIC can't be intercepted,
		// only denied. Scoped to bump_v4 only: a DNS-tier
		// (authenticated_v4) device's QUIC is already gated by AdGuard at
		// resolution time and has no decryption expectation to defeat.
		"ip saddr @bump_v4 udp dport 443 drop",
		fmt.Sprintf("ip saddr @authenticated_v4 udp dport 53 redirect to :%d", port),
		fmt.Sprintf("ip saddr @authenticated_v4 tcp dport 53 redirect to :%d", port),
		fmt.Sprintf("ip saddr @authenticated_v4 tcp dport 853 redirect to :%d", port),
		"ip saddr @authenticated_v4 ct mark set 0x1",
		fmt.Sprintf("ip saddr @unauthenticated_v4 udp dport 53 redirect to :%d", port),
		fmt.Sprintf("ip saddr @unauthenticated_v4 tcp dport 853 redirect to :%d", port),
		"ip saddr @unauthenticated_v4 tcp dport 80 redirect to :3131",
	)
	return append(rules, m.quarantineRules()...)
}

// quarantineDrop ends the prerouting chain: a quarantined device (a
// pause, a lockout schedule, a caught MAC copy) opens no new connection.
const quarantineDrop = "ip saddr @quarantine_v4 counter drop"

// quarantineRules are the last rules of the prerouting chain. A
// quarantined device used to be dropped outright, so a paused child's
// browser showed "site can't be reached" and nothing said why (internal #174).
// It now reaches exactly two things, both on this box:
//
//   - the box's own address on tcp 80 and 443, which serve the
//     Troubleshooting Page and the Kids Dashboard. Not 8787 (the admin
//     interface) and not any other port.
//   - AdGuard, for plain DNS on udp/tcp 53 to any address, so
//     `optigate.home` resolves. The controller gives AdGuard a rule that
//     answers every name from a quarantined client with this box's
//     address (controller/adguard_sync.py, build_quarantine_rules), so
//     nothing is looked up for it upstream.
//
// Everything else still ends at quarantineDrop, and containRules still
// drops anything forwarded. Without selfIP there is no page to reach, so
// the DNS redirect is left out too and the chain ends as it always did.
func (m *Manager) quarantineRules() []string {
	if m.selfIP == "" {
		return []string{quarantineDrop}
	}
	port := m.dnsPort()
	return []string{
		fmt.Sprintf("ip saddr @quarantine_v4 ip daddr %s tcp dport 80 return", m.selfIP),
		fmt.Sprintf("ip saddr @quarantine_v4 ip daddr %s tcp dport 443 return", m.selfIP),
		fmt.Sprintf("ip saddr @quarantine_v4 udp dport 53 redirect to :%d", port),
		fmt.Sprintf("ip saddr @quarantine_v4 tcp dport 53 redirect to :%d", port),
		quarantineDrop,
	}
}

// ReadActual reads the live membership of all five sets (allManagedSets)
// from the kernel -- never cached, matching policy.ActualPolicy's own
// doc comment on why a reconciler must always read fresh.
func (m *Manager) ReadActual(ctx context.Context) (policy.ActualPolicy, error) {
	actual := make(policy.ActualPolicy, len(allManagedSets))
	for _, name := range allManagedSets {
		elements, err := m.nft.ListElements(ctx, "set", string(name))
		if err != nil {
			return nil, fmt.Errorf("list elements of %s: %w", name, err)
		}
		ips := make([]string, 0, len(elements))
		for _, el := range elements {
			if len(el.Key) > 0 {
				ips = append(ips, el.Key[0])
			}
		}
		actual[name] = ips
	}
	return actual, nil
}

// ApplyDiffs applies every set's add/remove changes in ONE atomic
// transaction -- either all of it lands, or (per knftables' own
// atomic-transaction guarantee cited in the design doc section 1)
// none of it does.
func (m *Manager) ApplyDiffs(ctx context.Context, diffs map[policy.SetName]policy.SetDiff) error {
	if len(diffs) == 0 {
		return nil
	}
	tx := m.nft.NewTransaction()
	for name, diff := range diffs {
		for _, ip := range diff.Add {
			tx.Add(&knftables.Element{Set: string(name), Key: []string{ip}})
		}
		for _, ip := range diff.Remove {
			tx.Delete(&knftables.Element{Set: string(name), Key: []string{ip}})
		}
	}
	return m.nft.Run(ctx, tx)
}
