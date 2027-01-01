package nft

// DNS-pinned connections (internal #134) -- see
// the internal design notes.
//
// A device may open new web connections only to addresses DNS gave it.
// The box answers every device's DNS (Technitium, behind the port-53
// redirect), so it sees every answer:
//
//   - pinLearnChain queues Technitium's replies to devices (NFQUEUE
//     PinQueueNum, `bypass`); internal/dnspin reads them and adds
//     (device . address) to pinnedSet before releasing each reply, so the
//     device can't connect before the box knows the address.
//   - containChain's pinGuardRules send each new connection from a
//     device into pinCheckChain -- but only through pinGuardMap, whose
//     elements expire 30 s after the last refresh (ApplyPinning, every
//     cycle). If this process dies, the check switches itself off: DNS
//     keeps working (`bypass`) and nothing is recorded or dropped.
//   - pinCheckChain skips non-public destinations and non-web traffic,
//     refreshes a pinned address on use, and records everything else in
//     unpinnedSet. Then (internal #134 phase 2) it refuses the connection, but
//     only for a device in policy.SetPinEnforce and never to an address
//     in policy.SetPinExpected: a TCP reset or an ICMP "port unreachable",
//     so an app holding a stale address fails at once and looks it up
//     again instead of hanging. Every other device is report-only.
//   - Devices protected away from home (internal #214) have tunnel addresses,
//     in policy.SetTunnelPin rather than authenticated_v4: the learn and
//     guard rules cover that set too, so their answers are pinned and
//     their connections checked exactly as at home.

import (
	"context"
	"encoding/json"
	"fmt"
	"os/exec"
	"sort"
	"time"

	"sigs.k8s.io/knftables"

	"github.com/J1nx888/parental_proxy/phase3/gocommon/netrange"
	"github.com/J1nx888/parental_proxy/phase3/nftables-manager/internal/policy"
)

const (
	// PinQueueNum is the NFQUEUE number Technitium's replies go to.
	PinQueueNum = 134
	// PinFloor is how long an address stays pinned after its last lookup
	// or use -- far longer than DNS TTLs, because apps keep using an
	// address after its TTL. Started at 1 hour; the first report-only
	// hours (2026-09-28) showed Google/YouTube apps on a phone reusing
	// answers 2-3 hours old while refreshing them in the background, so
	// the owner raised it to 24 hours.
	PinFloor = 24 * time.Hour

	pinnedSet     = "dns_pinned_v4"
	unpinnedSet   = "dns_unpinned_v4"
	pinGuardMap   = "dns_guard"
	pinLearnChain = "dns_learn"
	pinCheckChain = "dns_check"

	pinnedMaxSize   uint64 = 262144
	unpinnedMaxSize uint64 = 16384
	unpinnedKeep           = 24 * time.Hour
	pinGuardTimeout        = 30 * time.Second
)

// Pinning modes (settings.dns_pinning_mode).
const (
	PinningOff    = "off"
	PinningReport = "report"
)

// pinGuardRules send new connections from filtered devices, on the LAN
// and through the tunnel, into the check via the expiring guard map. They
// end containRules.
var pinGuardRules = []string{
	"ip saddr @authenticated_v4 ip saddr != @bypass_v4 ct state new meta l4proto vmap @" + pinGuardMap,
	"ip saddr @" + string(policy.SetTunnelPin) + " ct state new meta l4proto vmap @" + pinGuardMap,
}

// pinCheckRules is pinCheckChain's content.
var pinCheckRules = []string{
	// The LAN, the box, multicast and every other non-public destination.
	"ip daddr " + netrange.NonPublicIPv4Set() + " return",
	// Web only (owner decision): calls, games and other peer-to-peer
	// traffic learn addresses through their own signalling, not DNS.
	"meta l4proto . th dport != { tcp . 80, tcp . 443, udp . 443 } return",
	// Pinned: refresh it on use too (`update` from the packet path resets
	// the timeout), so an address in use stays pinned.
	"ip saddr . ip daddr @" + pinnedSet + " update @" + pinnedSet + " { ip saddr . ip daddr } return",
	"update @" + unpinnedSet + " { ip saddr . ip daddr . meta l4proto . th dport counter }",
	// Blocking (internal #134 phase 2): never to the household's allow-list,
	// and only for the devices set to block. Recorded above either way.
	"ip daddr @" + string(policy.SetPinExpected) + " return",
	"ip saddr @" + string(policy.SetPinEnforce) + " meta l4proto tcp reject with tcp reset",
	"ip saddr @" + string(policy.SetPinEnforce) + " reject with icmpx port-unreachable",
}

// pinningSets are the sets EnsureBaseline creates for this feature.
func pinningSets() []*knftables.Set {
	return []*knftables.Set{
		{
			Name:    pinnedSet,
			Type:    "ipv4_addr . ipv4_addr",
			Flags:   []knftables.SetFlag{knftables.DynamicFlag, knftables.TimeoutFlag},
			Timeout: knftables.PtrTo(PinFloor),
			Size:    knftables.PtrTo(pinnedMaxSize),
		},
		{
			Name:    unpinnedSet,
			Type:    "ipv4_addr . ipv4_addr . inet_proto . inet_service",
			Flags:   []knftables.SetFlag{knftables.DynamicFlag, knftables.TimeoutFlag},
			Timeout: knftables.PtrTo(unpinnedKeep),
			Size:    knftables.PtrTo(unpinnedMaxSize),
		},
	}
}

func pinningGuardMap() *knftables.Map {
	return &knftables.Map{
		Name:    pinGuardMap,
		Type:    "inet_proto : verdict",
		Flags:   []knftables.SetFlag{knftables.TimeoutFlag},
		Timeout: knftables.PtrTo(pinGuardTimeout),
	}
}

// addPinningBaseline adds this feature's sets, map and chains to an
// EnsureBaseline transaction (before containChain's rules, which refer to
// the map). The learn chain and the map start empty: ApplyPinning fills
// them from the dashboard's mode on the next cycle.
func addPinningBaseline(tx *knftables.Transaction) {
	for _, set := range pinningSets() {
		tx.Add(set)
	}
	tx.Add(pinningGuardMap())
	tx.Flush(&knftables.Map{Name: pinGuardMap})

	tx.Add(&knftables.Chain{Name: pinCheckChain})
	tx.Flush(&knftables.Chain{Name: pinCheckChain})
	for _, rule := range pinCheckRules {
		tx.Add(&knftables.Rule{Chain: pinCheckChain, Rule: rule})
	}

	tx.Add(&knftables.Chain{
		Name:     pinLearnChain,
		Type:     knftables.PtrTo(knftables.FilterType),
		Hook:     knftables.PtrTo(knftables.OutputHook),
		Priority: knftables.PtrTo(knftables.FilterPriority),
	})
	tx.Flush(&knftables.Chain{Name: pinLearnChain})
}

// pinLearnRules queue Technitium's DNS replies to filtered devices, on the
// LAN and through the tunnel, over UDP and TCP alike: the redirect answers
// both, so an address learned from only one would be refused. At the output hook the reply still carries
// Technitium's own port (NAT's reverse translation to 53 happens at
// postrouting) -- confirmed on the VM.
func (m *Manager) pinLearnRules() []string {
	rules := make([]string, 0, 2)
	for _, set := range []policy.SetName{policy.SetAuthenticated, policy.SetTunnelPin} {
		rules = append(rules, fmt.Sprintf("ip daddr @%s meta l4proto { tcp, udp } th sport %d queue num %d bypass", set, m.dnsPort(), PinQueueNum))
	}
	return rules
}

// ApplyPinning converges the learn chain and the guard map on `mode`;
// call it every cycle. The guard's elements are re-created each time (a
// flush and add in one transaction), which is what keeps them from
// expiring -- and they're only added while `learnerAlive`, so a dead
// DNS reader also switches the check off within pinGuardTimeout. With no
// guard elements to refresh, an unchanged state costs no transaction.
func (m *Manager) ApplyPinning(ctx context.Context, mode string, learnerAlive bool) error {
	guarded := mode == PinningReport && learnerAlive
	state := fmt.Sprintf("%s alive=%t", mode, learnerAlive)
	if !guarded && m.pinningApplied != nil && *m.pinningApplied == state {
		return nil
	}
	m.pinningApplied = nil
	tx := m.nft.NewTransaction()
	tx.Flush(&knftables.Chain{Name: pinLearnChain})
	tx.Flush(&knftables.Map{Name: pinGuardMap})
	if mode == PinningReport {
		for _, rule := range m.pinLearnRules() {
			tx.Add(&knftables.Rule{Chain: pinLearnChain, Rule: rule})
		}
		if learnerAlive {
			for _, proto := range []string{"tcp", "udp"} {
				tx.Add(&knftables.Element{Map: pinGuardMap, Key: []string{proto}, Value: []string{"jump " + pinCheckChain}})
			}
		}
	}
	if err := m.nft.Run(ctx, tx); err != nil {
		return fmt.Errorf("apply dns pinning (%s): %w", mode, err)
	}
	if !guarded {
		m.pinningApplied = &state
	}
	return nil
}

// PinAddresses pins each of `addrs` for `device` (valid IPv4 strings,
// checked by the caller) for a full PinFloor from now. Called by
// internal/dnspin for every DNS reply, before the reply is released.
//
// Re-adding an element that already exists doesn't restart its timeout,
// so a device looking up the same server every few minutes would still
// lose it PinFloor after the FIRST lookup (seen in production,
// 2026-09-28). So each element is added, deleted and added again in one
// transaction: the first add makes the delete safe when it's new, and the
// last one starts a fresh timeout. Checked on nft 1.0.6.
func (m *Manager) PinAddresses(ctx context.Context, device string, addrs []string) error {
	if len(addrs) == 0 {
		return nil
	}
	tx := m.nft.NewTransaction()
	for _, addr := range addrs {
		tx.Add(&knftables.Element{Set: pinnedSet, Key: []string{device, addr}})
		tx.Delete(&knftables.Element{Set: pinnedSet, Key: []string{device, addr}})
		tx.Add(&knftables.Element{Set: pinnedSet, Key: []string{device, addr}})
	}
	return m.nft.Run(ctx, tx)
}

// Unpinned is one recorded web connection to an address DNS didn't give
// the device.
type Unpinned struct {
	Device, Destination string
	Proto               string // "tcp" or "udp"
	Port                int
	Attempts            uint64 // new-connection packets seen (includes SYN retries)
	ExpiresIn           int    // seconds until it's forgotten (unpinnedKeep after the last one)
}

// ReadUnpinned lists unpinnedSet with its per-element counters, which
// knftables' own ListElements doesn't return -- so this reads `nft -j`
// output directly (read-only).
func (m *Manager) ReadUnpinned(ctx context.Context) ([]Unpinned, error) {
	out, err := m.runNft(ctx, "-j", "list", "set", "inet", "optigate", unpinnedSet)
	if err != nil {
		return nil, fmt.Errorf("list %s: %w", unpinnedSet, err)
	}
	return parseUnpinnedJSON(out)
}

// runNft runs `nft <args>` through m.nftJSON, or the real binary.
func (m *Manager) runNft(ctx context.Context, args ...string) ([]byte, error) {
	if m.nftJSON != nil {
		return m.nftJSON(ctx, args...)
	}
	return exec.CommandContext(ctx, "nft", args...).Output()
}

// parseUnpinnedJSON reads `nft -j list set` output for unpinnedSet,
// sorted by attempts (most first).
func parseUnpinnedJSON(raw []byte) ([]Unpinned, error) {
	var doc struct {
		Nftables []struct {
			Set *struct {
				Elem []json.RawMessage `json:"elem"`
			} `json:"set"`
		} `json:"nftables"`
	}
	if err := json.Unmarshal(raw, &doc); err != nil {
		return nil, fmt.Errorf("parse nft json: %w", err)
	}
	var out []Unpinned
	for _, item := range doc.Nftables {
		if item.Set == nil {
			continue
		}
		for _, rawElem := range item.Set.Elem {
			if u, ok := parseUnpinnedElem(rawElem); ok {
				out = append(out, u)
			}
		}
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].Attempts > out[j].Attempts })
	return out, nil
}

// parseUnpinnedElem reads one element: {"elem": {"val": {"concat": [...]},
// "expires": N, "counter": {...}}}, or a bare {"concat": [...]} when it
// carries no extras.
func parseUnpinnedElem(raw json.RawMessage) (Unpinned, bool) {
	type counter struct {
		Packets uint64 `json:"packets"`
	}
	type concat struct {
		Concat []json.RawMessage `json:"concat"`
	}
	var wrapped struct {
		Elem *struct {
			Val     concat   `json:"val"`
			Expires int      `json:"expires"`
			Counter *counter `json:"counter"`
		} `json:"elem"`
	}
	var parts []json.RawMessage
	var u Unpinned
	if err := json.Unmarshal(raw, &wrapped); err == nil && wrapped.Elem != nil {
		parts = wrapped.Elem.Val.Concat
		u.ExpiresIn = wrapped.Elem.Expires
		if wrapped.Elem.Counter != nil {
			u.Attempts = wrapped.Elem.Counter.Packets
		}
	} else {
		var bare concat
		if err := json.Unmarshal(raw, &bare); err != nil {
			return Unpinned{}, false
		}
		parts = bare.Concat
	}
	if len(parts) != 4 {
		return Unpinned{}, false
	}
	if json.Unmarshal(parts[0], &u.Device) != nil || json.Unmarshal(parts[1], &u.Destination) != nil ||
		json.Unmarshal(parts[3], &u.Port) != nil {
		return Unpinned{}, false
	}
	// The protocol comes back as a number (6) or a name ("tcp") depending
	// on the nft version.
	var protoNum int
	var protoName string
	switch {
	case json.Unmarshal(parts[2], &protoNum) == nil:
		protoName = map[int]string{6: "tcp", 17: "udp"}[protoNum]
	case json.Unmarshal(parts[2], &protoName) == nil:
	}
	if protoName != "tcp" && protoName != "udp" {
		return Unpinned{}, false
	}
	u.Proto = protoName
	return u, true
}
