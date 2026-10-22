package nft

// Unseen-sender detection (internal #131).
//
// A device that changes IP address (a DHCP renewal) keeps sending its
// traffic to this box, because arp-worker is still redirecting it under
// its old address. The new address is in no policy set, so that traffic
// is dropped -- and the box's kernel never resolves the new address
// either, because it has nothing to send there. Nothing records the move
// until the next network sweep, up to its interval later (10-60 min).
//
// unseenRule notices such traffic in the packet path: a packet arriving
// from the LAN (lanSet, kept equal to the dashboard's local_network) whose
// source is in none of the policy sets adds that source to unseenSet. It
// never changes what happens to the packet. Each cycle the main loop reads
// unseenSet and nudges every new address (UnseenNudger) -- one UDP
// datagram, which makes the kernel ARP-resolve it; the controller's
// rtnetlink listener then records the confirmed binding and the address
// joins the right set, usually within ~15 s.

import (
	"context"
	"fmt"
	"log"
	"net"
	"sort"
	"strings"
	"time"

	"sigs.k8s.io/knftables"
)

const (
	// lanSet holds the LAN CIDRs (local_network), see ApplyLANNets.
	lanSet = "lan_v4"
	// unseenSet is filled by unseenRule from the packet path.
	unseenSet = "unseen_v4"
	// unseenTimeout is how long an address stays in unseenSet after its
	// last packet.
	unseenTimeout = 2 * time.Minute
	// unseenMaxSize bounds unseenSet so a flood of spoofed source
	// addresses can't grow it without limit (new ones are then just not
	// added).
	unseenMaxSize uint64 = 1024
)

// unseenRule is the prerouting rule that fills unseenSet. It sits right
// after the bypass_v4 return, so bypass devices never reach it; lo is
// excluded so the box's own traffic, and sni-router's relayed connections,
// never count. prerouting is a NAT chain, so the rule sees only the first
// packet of each connection -- enough, since a device opens new ones
// constantly (every DNS lookup), and cheaper than inspecting every packet.
// (Verified on the smoke-test VM: one long-lived ping that began before
// the LAN set was filled never registered; a new connection did, and was
// recorded 3 s later.)
//
// The gateway is excluded when known: the router talks to this box
// directly and is deliberately in no policy set, so it would otherwise
// sit in unseenSet permanently and be nudged every minute for nothing.
func unseenRule(gatewayIP string) string {
	exclude := ""
	if gatewayIP != "" {
		exclude = fmt.Sprintf("ip saddr != %s ", gatewayIP)
	}
	return fmt.Sprintf(
		`iifname != "lo" ip saddr @%s %sip saddr != @%s ip saddr != @%s ip saddr != @%s update @%s { ip saddr }`,
		lanSet, exclude, "authenticated_v4", "unauthenticated_v4", "quarantine_v4", unseenSet,
	)
}

// ValidGatewayIP returns ip if it is a plain IPv4 address, else "" -- the
// value goes into rule text, so nothing else is accepted.
func ValidGatewayIP(ip string) string {
	parsed := net.ParseIP(ip)
	if parsed == nil || parsed.To4() == nil || parsed.String() != ip {
		return ""
	}
	return ip
}

// unseenSets are the two sets EnsureBaseline creates alongside the
// policy sets.
func unseenSets() []*knftables.Set {
	return []*knftables.Set{
		{Name: lanSet, Type: "ipv4_addr", Flags: []knftables.SetFlag{knftables.IntervalFlag}},
		{
			Name:    unseenSet,
			Type:    "ipv4_addr",
			Flags:   []knftables.SetFlag{knftables.DynamicFlag, knftables.TimeoutFlag},
			Timeout: knftables.PtrTo(unseenTimeout),
			Size:    knftables.PtrTo(unseenMaxSize),
		},
	}
}

// ApplyLANNets makes lanSet hold exactly `subnets` (IPv4 CIDRs, already
// validated, e.g. dbsource.ParseIPv4CIDRs). A no-op when nothing changed
// since the last successful call. An empty list leaves lanSet empty,
// which turns unseen-sender detection off -- the same "LAN check off"
// meaning an empty local_network has everywhere else.
func (m *Manager) ApplyLANNets(ctx context.Context, subnets []string) error {
	key := strings.Join(subnets, " ")
	if m.lanApplied != nil && *m.lanApplied == key {
		return nil
	}
	tx := m.nft.NewTransaction()
	tx.Flush(&knftables.Set{Name: lanSet})
	for _, cidr := range subnets {
		tx.Add(&knftables.Element{Set: lanSet, Key: []string{cidr}})
	}
	if err := m.nft.Run(ctx, tx); err != nil {
		return fmt.Errorf("apply %s: %w", lanSet, err)
	}
	m.lanApplied = &key
	return nil
}

// ReadUnseen returns the addresses currently in unseenSet, sorted.
func (m *Manager) ReadUnseen(ctx context.Context) ([]string, error) {
	elements, err := m.nft.ListElements(ctx, "set", unseenSet)
	if err != nil {
		return nil, fmt.Errorf("list elements of %s: %w", unseenSet, err)
	}
	ips := make([]string, 0, len(elements))
	for _, el := range elements {
		if len(el.Key) > 0 {
			ips = append(ips, el.Key[0])
		}
	}
	sort.Strings(ips)
	return ips, nil
}

// NudgePort is the closed UDP port a nudge is sent to -- the same port
// controller/active_scan.py's nudge() uses.
const NudgePort = 39999

// UDPNudge sends one empty UDP datagram to ip:NudgePort. Nothing listens
// there; sending it is what makes the kernel resolve the address.
func UDPNudge(ip string) error {
	conn, err := net.DialTimeout("udp4", net.JoinHostPort(ip, fmt.Sprint(NudgePort)), time.Second)
	if err != nil {
		return err
	}
	defer conn.Close()
	_, err = conn.Write(nil)
	return err
}

// UnseenNudger decides which unseen addresses to nudge each cycle: each
// address at most once per Cooldown, at most MaxPerCycle per call.
type UnseenNudger struct {
	Cooldown    time.Duration
	MaxPerCycle int
	Send        func(ip string) error

	last map[string]time.Time
}

// NewUnseenNudger returns a nudger with production settings.
func NewUnseenNudger() *UnseenNudger {
	return &UnseenNudger{Cooldown: time.Minute, MaxPerCycle: 32, Send: UDPNudge}
}

// Nudge sends a nudge to each address in `ips` that is due, and returns
// the ones nudged. Addresses no longer in `ips` are forgotten, so one
// that comes back later is treated (and logged) as new again.
func (n *UnseenNudger) Nudge(ips []string, now time.Time) []string {
	if n.last == nil {
		n.last = map[string]time.Time{}
	}
	present := make(map[string]bool, len(ips))
	var nudged []string
	for _, ip := range ips {
		present[ip] = true
		if len(nudged) >= n.MaxPerCycle {
			continue
		}
		prev, seen := n.last[ip]
		if seen && now.Sub(prev) < n.Cooldown {
			continue
		}
		if err := n.Send(ip); err != nil {
			log.Printf("unseen: nudge to %s failed (will retry): %v", ip, err)
			continue
		}
		if !seen {
			log.Printf("unseen: %s is sending traffic through this box but is in no policy set -- "+
				"nudged it so its current device binding is recorded", ip)
		}
		n.last[ip] = now
		nudged = append(nudged, ip)
	}
	for ip := range n.last {
		if !present[ip] {
			delete(n.last, ip)
		}
	}
	return nudged
}
