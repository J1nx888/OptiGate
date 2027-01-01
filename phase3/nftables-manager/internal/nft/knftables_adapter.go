//go:build linux

// Package nft adapts sigs.k8s.io/knftables to the pure
// policy.Reconcile/ResolveConflicts logic in ../policy. This is the one
// piece of nftables-manager that actually needs CAP_NET_ADMIN.
package nft

import (
	"context"
	"fmt"
	"log"
	"slices"
	"strings"

	"sigs.k8s.io/knftables"

	"github.com/J1nx888/parental_proxy/phase3/gocommon/dockeruser"
	"github.com/J1nx888/parental_proxy/phase3/gocommon/ports"
	"github.com/J1nx888/parental_proxy/phase3/nftables-manager/internal/policy"
)

// Manager wraps a knftables.Interface scoped to the dedicated
// "optigate" table for everything except one deliberate,
// narrow exception: dockerUser, the one rule in Docker's DOCKER-USER
// chain (see dockerUserRule). Every other method on this type only ever
// touches "optigate".
type Manager struct {
	nft knftables.Interface

	// dockerUser is nil in a directly-built Manager{}, and then does
	// nothing.
	dockerUser *dockeruser.Exception

	// legacyNfts holds one interface per legacyTableNames entry, used
	// only by pruneLegacyTables to delete tables a pre-rename version of
	// this binary left behind. New() populates it; a directly-built
	// Manager{} leaves it nil and pruneLegacyTables is then a no-op,
	// as a nil dockerUser is.
	legacyNfts map[string]knftables.Interface

	// dnsRedirectPort is the port baselineRules() redirects every
	// port-53/853 flow to -- Technitium's DNS listener. Zero value (every
	// existing test's plain Manager{...} struct literal) means
	// ports.Resolver; New() sets it from docker-compose.yml's
	// DNS_PORT and this binary's own -dns-redirect-port flag.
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

	// pinningApplied is the state ApplyPinning last wrote when that state
	// needs no refreshing (internal #360), nil when unknown or when it does; same
	// role as snatApplied.
	pinningApplied *string

	// gatewayIP is the LAN gateway (validated IPv4, or ""), left out of
	// unseen-sender detection -- see unseenRule.
	gatewayIP string

	// nftJSON runs `nft <args>` and returns its output; nil means the real
	// binary. For what knftables doesn't return: ReadUnpinned's
	// per-element counters (internal #134); tests substitute canned output.
	nftJSON func(ctx context.Context, args ...string) ([]byte, error)
}

// dnsPort is Technitium's DNS listener port: dnsRedirectPort, or
// ports.Resolver if that field was left at its zero value.
func (m *Manager) dnsPort() int {
	if m.dnsRedirectPort == 0 {
		return ports.Resolver
	}
	return m.dnsRedirectPort
}

// SetGatewayIP sets the gateway address unseen-sender detection ignores.
// Call before EnsureBaseline; anything but a plain IPv4 address is
// treated as unset.
func (m *Manager) SetGatewayIP(ip string) {
	m.gatewayIP = ValidGatewayIP(ip)
}

// allManagedSets is every nftables set this package creates and reads
// -- policy.AllSetNames' four mutually-exclusive classes plus the
// orthogonal ones: policy.SetBump, the DNS-pinning sets
// (SetPinEnforce, SetPinExpected) and SetTunnelPin. Deliberately not the same slice as
// policy.AllSetNames: that list's contract is "priority-ordered,
// mutually exclusive" (see its doc comment), which bump_v4 doesn't
// satisfy, but EnsureBaseline/ReadActual just need "every set this
// process manages," so they get their own list instead of overloading
// AllSetNames' meaning.
var allManagedSets = append(append([]policy.SetName{}, policy.AllSetNames...), policy.SetBump,
	policy.SetPinEnforce, policy.SetPinExpected, policy.SetTunnelPin)

// New opens a knftables interface for the `inet` family's
// "optigate" table, plus Docker's own "ip filter" table for the
// DOCKER-USER rule. Requires CAP_NET_ADMIN. A dnsRedirectPort of 0 means
// ports.Resolver -- see that field's own comment. selfIP of "" means
// baselineRules() installs no self-IP exception -- see that field's own
// comment; boxaddr.FromDashboardURL derives it from DASHBOARD_URL.
func New(dnsRedirectPort int, selfIP string) (*Manager, error) {
	nft, err := knftables.New(knftables.InetFamily, "optigate")
	if err != nil {
		return nil, fmt.Errorf("open knftables interface: %w", err)
	}
	dockerUser, err := dockeruser.Open(dockerUserRule, dockerUserComment)
	if err != nil {
		return nil, err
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
		dockerUser:      dockerUser,
		legacyNfts:      legacyNfts,
		dnsRedirectPort: dnsRedirectPort,
		selfIP:          selfIP,
	}, nil
}

// EnsureBaseline creates the table, every named set (allManagedSets), and the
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
	m.pinningApplied = nil

	return m.dockerUser.Ensure(ctx)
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

// baselineIntact asks the kernel twice, whatever the table holds: one
// listing of every object's name and one of every rule (internal #360). Listing
// each set's elements to see that it exists ran about 15 nft processes a
// cycle, and read every pinned address each time.
func (m *Manager) baselineIntact(ctx context.Context) bool {
	objects, err := m.nft.ListAll(ctx)
	if err != nil {
		return false
	}
	present := func(kind string, names ...string) bool {
		for _, name := range names {
			if !slices.Contains(objects[kind], name) {
				return false
			}
		}
		return true
	}
	if !present("chain", "prerouting", snatChain, containChain, pinLearnChain, pinCheckChain) ||
		!present("set", baselineSetNames()...) || !present("map", pinGuardMap) {
		return false
	}
	rules, err := m.nft.ListRules(ctx, "")
	if err != nil {
		return false
	}
	perChain := map[string]int{}
	for _, rule := range rules {
		perChain[rule.Chain]++
	}
	if perChain["prerouting"] != len(m.baselineRules()) || perChain[containChain] != len(containRules) ||
		perChain[pinCheckChain] != len(pinCheckRules) {
		return false
	}
	return m.dockerUser.Present(ctx)
}

// baselineSetNames is every set EnsureBaseline creates.
func baselineSetNames() []string {
	var names []string
	for _, name := range allManagedSets {
		names = append(names, string(name))
	}
	for _, set := range append(unseenSets(), pinningSets()...) {
		names = append(names, set.Name)
	}
	return names
}

// containChain is the forward-hook filter chain holding containRules.
const containChain = "forward_contain"

// containRules drop forwarded traffic from devices that must not reach
// anything beyond the box's own redirects (see EnsureBaseline, internal #59).
// A decrypted device is refused HTTPS on the ports nothing redirects: the
// same site answers there with no rule applied and nothing logged (internal #823).
// Refused, not dropped, so a browser fails at once. The home's own
// addresses stay reachable: a router's or a printer's page may use 8443.
// DNS-pinned connections (internal #134) come last: into the check only while
// the guard map says so -- see pinned.go.
var containRules = append([]string{
	"ip saddr @unauthenticated_v4 counter drop",
	"ip saddr @quarantine_v4 counter drop",
	// An address in no policy set, such as one a device took besides its
	// own (internal #823). A new connection is marked once the address has a set.
	fmt.Sprintf("ip saddr @%s ct mark != 0x1 counter drop", unseenSet),
	fmt.Sprintf("ip saddr @bump_v4 ip daddr != @%s tcp dport %s counter reject with tcp reset", lanSet, ports.AlternateHTTPS),
	fmt.Sprintf("ip saddr @bump_v4 ip daddr != @%s udp dport %s counter reject with icmpx port-unreachable",
		lanSet, ports.AlternateHTTPS),
}, pinGuardRules...)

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
// only needs the current table) is a no-op, as a nil dockerUser is.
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
// outside it (dockerUserRule). Without this, SIGTERM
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

	return m.dockerUser.Remove(ctx)
}

// dockerUserComment finds this service's one rule in DOCKER-USER;
// tunnel-manager finds its own by a different comment.
const dockerUserComment = "optigate: allow marked connections (see knftables_adapter.go)"

// dockerUserRule accepts the connections baselineRules marks (bypass_v4
// and authenticated_v4), so they can leave the box. See package
// dockeruser for why the rule is needed at all.
const dockerUserRule = "ct mark 0x1 counter accept"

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
// whatever public resolver it's pointed at, with OptiGate's domain/
// category/schedule/SafeSearch/anti-DoH rules never in the path at all.
// Redirecting to the SAME plain-DNS port already used for port 53 is
// deliberate, not a mistake: Technitium's listener there speaks plain DNS,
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
// box's own DNS redirect port either way once port 853 is closed off, since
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
// read again much later, at the forward hook, by dockerUserRule in a
// completely different table -- `ct mark` persists for a connection's
// whole lifetime once set on its first packet, `meta mark` would not
// still be attached by then.
// unauthenticated_v4 deliberately gets no such rule -- its only
// legitimate paths are the locally-terminating redirects above;
// anything else (e.g. a raw HTTPS request bypassing the captive portal)
// is meant to fail, the same as any real-world captive portal.
//
// baselineRules builds the redirect ruleset using this Manager's own
// DNS port (dnsPort; see the dnsRedirectPort field's own comment). A method, not a package-level literal, so the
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
// device's. Second, and worse: when OptiGate's DNS server answers a
// hard-denied domain with the box's own IP for the friendly block page, the same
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
// boxaddr.FromDashboardURL) means these two exception rules are omitted
// entirely, leaving bump_v4's redirect unchanged.
func (m *Manager) baselineRules() []string {
	port := m.dnsPort()
	rules := []string{"ip saddr @bypass_v4 ct mark set 0x1 return", unseenRule(m.gatewayIP)}
	if m.selfIP != "" {
		rules = append(rules,
			fmt.Sprintf("ip saddr @bump_v4 ip daddr %s tcp dport %d return", m.selfIP, ports.HTTP),
			fmt.Sprintf("ip saddr @bump_v4 ip daddr %s tcp dport %d return", m.selfIP, ports.HTTPS),
			// Symmetry with the two tcp returns above -- nothing on this
			// box listens on udp/443, but keeping the self-IP carve-out
			// on all three protocols/ports means the "traffic to the box
			// itself never enters the interception path" invariant holds
			// no matter what a client sends.
			fmt.Sprintf("ip saddr @bump_v4 ip daddr %s udp dport %d return", m.selfIP, ports.HTTPS),
		)
	}
	rules = append(rules,
		fmt.Sprintf("ip saddr @bump_v4 tcp dport %d redirect to :%d", ports.HTTP, ports.SquidIntercept),
		fmt.Sprintf("ip saddr @bump_v4 tcp dport %d redirect to :%d", ports.HTTPS, ports.SNIRouter),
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
		// (authenticated_v4) device's QUIC is already gated by OptiGate's DNS server at
		// resolution time and has no decryption expectation to defeat.
		fmt.Sprintf("ip saddr @bump_v4 udp dport %d drop", ports.HTTPS),
		fmt.Sprintf("ip saddr @authenticated_v4 udp dport %d redirect to :%d", ports.DNS, port),
		fmt.Sprintf("ip saddr @authenticated_v4 tcp dport %d redirect to :%d", ports.DNS, port),
		fmt.Sprintf("ip saddr @authenticated_v4 tcp dport %d redirect to :%d", ports.DoT, port),
		"ip saddr @authenticated_v4 ct mark set 0x1",
		fmt.Sprintf("ip saddr @unauthenticated_v4 udp dport %d redirect to :%d", ports.DNS, port),
		fmt.Sprintf("ip saddr @unauthenticated_v4 tcp dport %d redirect to :%d", ports.DoT, port),
		fmt.Sprintf("ip saddr @unauthenticated_v4 tcp dport %d redirect to :%d", ports.HTTP, ports.CaptivePortal),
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
//   - Technitium, for plain DNS on udp/tcp 53 to any address, so
//     `optigate.home` resolves. The DNS policy gives a quarantined client
//     a rule that answers every name with this box's address
//     (controller/dns_rules.py, QuarantineRules), so nothing is looked up
//     for it upstream.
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
		fmt.Sprintf("ip saddr @quarantine_v4 ip daddr %s tcp dport %d return", m.selfIP, ports.HTTP),
		fmt.Sprintf("ip saddr @quarantine_v4 ip daddr %s tcp dport %d return", m.selfIP, ports.HTTPS),
		fmt.Sprintf("ip saddr @quarantine_v4 udp dport %d redirect to :%d", ports.DNS, port),
		fmt.Sprintf("ip saddr @quarantine_v4 tcp dport %d redirect to :%d", ports.DNS, port),
		quarantineDrop,
	}
}

// ReadActual reads the live membership of every managed set (allManagedSets)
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
//
// Every Remove is queued before any Add. The sets are interval sets
// without auto-merge, so nft refuses an element that overlaps one still
// in the set: a network replaced by an overlapping one within a single
// poll (a pin edited, or a restore) would fail every cycle from then on,
// freezing quarantine, bedtime and pauses with it (internal #463).
func (m *Manager) ApplyDiffs(ctx context.Context, diffs map[policy.SetName]policy.SetDiff) error {
	if len(diffs) == 0 {
		return nil
	}
	tx := m.nft.NewTransaction()
	for name, diff := range diffs {
		for _, ip := range diff.Remove {
			tx.Delete(&knftables.Element{Set: string(name), Key: []string{ip}})
		}
	}
	for name, diff := range diffs {
		for _, ip := range diff.Add {
			tx.Add(&knftables.Element{Set: string(name), Key: []string{ip}})
		}
	}
	return m.nft.Run(ctx, tx)
}
