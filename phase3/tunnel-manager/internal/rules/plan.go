// Package rules builds and applies the tunnel's nftables rules
// (the internal design notes, "The table").
//
// Two tables, both owned by this service:
//   - optigate_tunnel: anti-spoofing, the redirects, the direct path for
//     protected devices at home, input isolation, the forward policy and
//     masquerade, loaded whole in one transaction. An admin phone (set
//     t_admin, internal #247) skips every redirect and reaches only the
//     dashboard's port on the box's home or tunnel address; it is never
//     forwarded;
//   - optigate_tunnel_guard: one rule dropping any packet from the tunnel
//     that the main table's input chain didn't mark, so the box stays
//     closed to peers if the main table is ever deleted on its own.
//
// Forwarded traffic is accepted only with the tunnel's own conntrack mark,
// through one rule in Docker's DOCKER-USER chain. Only the main table sets
// that mark, so without it Docker's FORWARD drop stops the traffic.
package rules

import (
	"fmt"
	"net/netip"
	"strings"

	"sigs.k8s.io/knftables"

	"github.com/J1nx888/parental_proxy/phase3/gocommon/netrange"
	"github.com/J1nx888/parental_proxy/phase3/gocommon/ports"
	"github.com/J1nx888/parental_proxy/phase3/tunnel-manager/internal/tunnel"
)

const (
	MainTable  = "optigate_tunnel"
	GuardTable = "optigate_tunnel_guard"

	// Mark is both the conntrack mark on accepted forwards and the packet
	// mark on accepted input. nftables-manager uses 0x1.
	Mark = 0x214

	// Policy sets, filled from the controller's classification.
	SetAllowed = "t_allowed"
	SetBump    = "t_bump"
	SetBlocked = "t_blocked"

	// SetHome is the protected devices' addresses on the home network.
	SetHome = "t_home"

	// SetAdmin is the admin phones' tunnel addresses (internal #247).
	SetAdmin = "t_admin"

	loopback = "lo"
)

const (
	// Prefixed: nft refuses a chain named after one of its keywords
	// (redirect, masquerade), and knftables' fake doesn't check.
	antiSpoofChain  = "t_anti_spoof"
	redirectChain   = "t_redirect"
	atHomeChain     = "t_at_home"
	inputChain      = "t_input"
	forwardChain    = "t_forward"
	masqueradeChain = "t_masquerade"
)

// Plan is the tunnel's rules for one network, its peers' policy, the
// protected devices at home and where admin phones reach the dashboard.
type Plan struct {
	network   tunnel.Network
	policy    tunnel.Policy
	home      tunnel.Home
	dashboard tunnel.Dashboard
}

func NewPlan(network tunnel.Network, policy tunnel.Policy, home tunnel.Home, dashboard tunnel.Dashboard) Plan {
	return Plan{network: network, policy: policy, home: home, dashboard: dashboard}
}

func (p Plan) Equal(other Plan) bool {
	return p.network == other.network && p.policy.Equal(other.policy) && p.home.Equal(other.home) &&
		p.dashboard == other.dashboard
}

// WriteMain adds the whole main table to tx, replacing any older copy.
func (p Plan) WriteMain(tx *knftables.Transaction) {
	tx.Add(&knftables.Table{})
	tx.Delete(&knftables.Table{})
	tx.Add(&knftables.Table{Comment: knftables.PtrTo("optigate: protection away from home (tunnel-manager)")})

	sets := map[string][]netip.Addr{
		SetAllowed: p.policy.Allowed(),
		SetBump:    p.policy.Bump(),
		SetBlocked: p.policy.Blocked(),
		SetHome:    p.home.Addresses(),
		SetAdmin:   p.policy.Admin(),
	}

	for _, name := range []string{SetAllowed, SetBump, SetBlocked, SetHome, SetAdmin} {
		tx.Add(&knftables.Set{Name: name, Type: "ipv4_addr"})

		for _, addr := range sets[name] {
			tx.Add(&knftables.Element{Set: name, Key: []string{addr.String()}})
		}
	}

	p.addChain(tx, antiSpoofChain, knftables.FilterType, knftables.PreroutingHook, knftables.RawPriority, p.antiSpoofRules())
	p.addChain(tx, redirectChain, knftables.NATType, knftables.PreroutingHook, before(knftables.DNATPriority), p.redirectRules())
	p.addChain(tx, atHomeChain, knftables.NATType, knftables.PreroutingHook, before(knftables.DNATPriority), p.atHomeRules())
	p.addChain(tx, inputChain, knftables.FilterType, knftables.InputHook, before(knftables.FilterPriority), p.inputRules())
	p.addChain(tx, forwardChain, knftables.FilterType, knftables.ForwardHook, before(knftables.FilterPriority), p.forwardRules())
	p.addChain(tx, masqueradeChain, knftables.NATType, knftables.PostroutingHook, before(knftables.SNATPriority), p.masqueradeRules())
}

// WriteGuard adds the guard table to tx. Its chain runs after the main
// table's input chain.
func (p Plan) WriteGuard(tx *knftables.Transaction) {
	tx.Add(&knftables.Table{Comment: knftables.PtrTo("optigate: closes the box to the tunnel without optigate_tunnel")})
	p.addChain(tx, inputChain, knftables.FilterType, knftables.InputHook, after(knftables.FilterPriority), []string{
		fmt.Sprintf("%s meta mark != %s counter drop", p.fromTunnel(), markValue()),
	})
}

func (p Plan) addChain(tx *knftables.Transaction, name string, kind knftables.BaseChainType, hook knftables.BaseChainHook,
	priority knftables.BaseChainPriority, rules []string) {
	tx.Add(&knftables.Chain{
		Name:     name,
		Type:     knftables.PtrTo(kind),
		Hook:     knftables.PtrTo(hook),
		Priority: knftables.PtrTo(priority),
	})
	tx.Flush(&knftables.Chain{Name: name})

	for _, rule := range rules {
		tx.Add(&knftables.Rule{Chain: name, Rule: rule})
	}
}

func (p Plan) antiSpoofRules() []string {
	return []string{
		fmt.Sprintf("ip saddr %s iifname != { %q, %q } counter drop", p.network.Range(), p.network.Interface(), loopback),
	}
}

// adminRedirectRules come first: an admin phone's traffic is never
// redirected. It opens the dashboard on the box's home address (the one
// in its QR code) or, with an older code, its tunnel address: the same
// addresses a peer may open the kids' page on. A connection to either is
// forwarded to the address dashboard-tls listens on, when that is one
// other address.
func (p Plan) adminRedirectRules() []string {
	from := fmt.Sprintf("%s ip saddr @%s", p.fromTunnel(), SetAdmin)

	var rules []string
	if to := p.dashboard.ForwardTo(); to.IsValid() {
		for _, dialed := range p.network.LocalAddresses() {
			if dialed != to {
				rules = append(rules, fmt.Sprintf("%s ip daddr %s tcp dport %d dnat to %s:%d",
					from, dialed, tunnel.DashboardPort, to, tunnel.DashboardPort))
			}
		}
	}

	return append(rules, fmt.Sprintf("%s return", from))
}

func (p Plan) redirectRules() []string {
	from := p.fromTunnel()
	resolver := p.network.ResolverPort()

	return append(p.adminRedirectRules(),
		fmt.Sprintf("%s udp dport %d redirect to :%d", from, ports.DNS, resolver),
		fmt.Sprintf("%s tcp dport %d redirect to :%d", from, ports.DNS, resolver),
		fmt.Sprintf("%s tcp dport %d redirect to :%d", from, ports.DoT, resolver),
		fmt.Sprintf("%s fib daddr type local return", from),
		fmt.Sprintf("%s ip saddr @%s tcp dport %d redirect to :%d", from, SetBump, ports.HTTP, ports.SquidIntercept),
		fmt.Sprintf("%s ip saddr @%s tcp dport %d redirect to :%d", from, SetBump, ports.HTTPS, ports.SNIRouter),
	)
}

// atHomeRules send a protected device's tunnel straight to the box while it
// is at home. Its traffic already comes through the box, but its tunnel is
// addressed to the home's public address, so without this it would go out
// to the router and back in, or nowhere if the router can't loop it back.
// The redirect is undone on the replies, so the phone sees the address it
// sent to.
//
// When the box knows the home's public address, the tunnel port at that
// address is taken from any source: the router forwards it to the box
// anyway, so only the path changes. The source isn't matched because a
// phone at home isn't always known by its address: with a randomized MAC
// it joins as a new device that isn't let out, so its tunnel could only
// come back in through the router. The tunnel's key says which device it
// is, and inside the tunnel it gets that device's filtering.
//
// While the public address is unknown, only addresses in t_home are taken,
// to any address but the box's: from any source that would capture every
// VPN on the home network that uses the same port. Lockdown leaves only
// the VPN app's own packets outside the tunnel, so nothing else of the
// device's is taken.
func (p Plan) atHomeRules() []string {
	if p.home.Port() == 0 {
		return nil
	}

	match := fmt.Sprintf("ip saddr @%s fib daddr type != local", SetHome)
	if public := p.home.Public(); public.IsValid() {
		match = fmt.Sprintf("iifname != %q ip daddr %s", p.network.Interface(), public)
	}

	return []string{
		fmt.Sprintf("%s udp dport %d redirect to :%d", match, p.home.Port(), p.network.ListenPort()),
	}
}

// adminInputRules let an admin phone open the dashboard and nothing else
// on the box: not the resolver, the kids' page, SSH or ping.
func (p Plan) adminInputRules(accept string) []string {
	from := fmt.Sprintf("%s ip saddr @%s", p.fromTunnel(), SetAdmin)

	var rules []string
	if p.dashboard.Reachable() {
		rules = append(rules, fmt.Sprintf("%s ip daddr %s tcp dport %d %s",
			from, addressSet(p.dashboard.Targets(p.network.LocalAddresses())), tunnel.DashboardPort, accept))
	}

	return append(rules, fmt.Sprintf("%s counter drop", from))
}

func (p Plan) inputRules() []string {
	from := p.fromTunnel()
	accept := fmt.Sprintf("meta mark set %s accept", markValue())

	rules := []string{
		// A decrypted device's web goes to the proxy, on the box itself: a
		// connection opened before its pause would go on for as long as it
		// lasts (internal #819). Its connections to the box's own pages were never
		// redirected, so they stay.
		fmt.Sprintf("%s ip saddr @%s ct status dnat meta l4proto tcp ct original proto-dst { %d, %d } counter drop",
			from, SetBlocked, ports.HTTP, ports.HTTPS),
		fmt.Sprintf("%s ct state established,related %s", from, accept),
	}
	rules = append(rules, p.adminInputRules(accept)...)

	return append(rules,
		fmt.Sprintf("%s ct status dnat %s", from, accept),
		// The kids' page, and the plain-http block page a blocked name
		// answered with the block-page address leads to.
		fmt.Sprintf("%s ip daddr %s tcp dport { %d, %d } %s", from, addressSet(p.network.LocalAddresses()),
			ports.HTTP, ports.HTTPS, accept),
		fmt.Sprintf("%s icmp type echo-request %s", from, accept),
		fmt.Sprintf("%s counter drop", from),
	)
}

func (p Plan) forwardRules() []string {
	from := p.fromTunnel()
	toTunnel := fmt.Sprintf("oifname %q", p.network.Interface())

	return []string{
		fmt.Sprintf("%s ip daddr %s counter drop", from, netrange.NonPublicIPv4Set()),
		// An admin phone is never forwarded (it is in no policy set either).
		fmt.Sprintf("%s ip saddr @%s counter drop", from, SetAdmin),
		fmt.Sprintf("%s ip saddr @%s udp dport %d counter drop", from, SetBump, ports.HTTPS),
		// As at home: the same sites, on ports nothing redirects (internal #823).
		// This table is IPv4 only, so the kernel refuses icmpx in it, and
		// the whole ruleset with it.
		fmt.Sprintf("%s ip saddr @%s tcp dport %s counter reject with tcp reset", from, SetBump, ports.AlternateHTTPS),
		fmt.Sprintf("%s ip saddr @%s udp dport %s counter reject with icmp port-unreachable",
			from, SetBump, ports.AlternateHTTPS),
		fmt.Sprintf("%s oifname %q ip saddr @%s ip saddr != @%s ct mark set %s counter accept",
			from, p.network.Uplink(), SetAllowed, SetBlocked, markValue()),
		fmt.Sprintf("%s counter drop", from),
		fmt.Sprintf("%s ct mark %s accept", toTunnel, markValue()),
		fmt.Sprintf("%s counter drop", toTunnel),
	}
}

func (p Plan) masqueradeRules() []string {
	return []string{
		fmt.Sprintf("ip saddr %s oifname %q masquerade", p.network.Range(), p.network.Uplink()),
	}
}

func (p Plan) fromTunnel() string {
	return fmt.Sprintf("iifname %q", p.network.Interface())
}

func markValue() string {
	return fmt.Sprintf("%#x", Mark)
}

func addressSet(addrs []netip.Addr) string {
	parts := make([]string, len(addrs))
	for i, addr := range addrs {
		parts[i] = addr.String()
	}

	return "{ " + strings.Join(parts, ", ") + " }"
}

// The main table's chains run just before nftables-manager's at the same
// hook, and the guard just after.
const priorityOffset = 5

func before(base knftables.BaseChainPriority) knftables.BaseChainPriority {
	return knftables.BaseChainPriority(fmt.Sprintf("%s - %d", base, priorityOffset))
}

func after(base knftables.BaseChainPriority) knftables.BaseChainPriority {
	return knftables.BaseChainPriority(fmt.Sprintf("%s + %d", base, priorityOffset))
}
