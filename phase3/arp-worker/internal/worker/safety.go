package worker

import (
	"bytes"
	"fmt"
	"net"
)

// Rejection records why a candidate target was refused, so callers can
// report it back to the controller (e.g. as a "generation_applied"
// resolution_failures entry) instead of silently dropping it.
type Rejection struct {
	Target Target
	Reason string
}

// ValidateTargets implements the startup/per-generation safety checks
// from the internal design notes section 3: never poison
// the gateway itself, the worker's own interface, the subnet broadcast
// address, any multicast address, or anything the controller marked
// bypass_v4. It also checks the MAC every poisoning reply is sent to:
// it must be a real unicast address that isn't this worker's or the
// gateway's (a broadcast MAC would tell the whole LAN the lie), and the
// IP must be an ordinary host address inside subnet (internal #95).
func ValidateTargets(selfIP net.IP, selfMAC net.HardwareAddr, gateway Target, subnet *net.IPNet, bypass map[string]bool, candidates []Target) (accepted []Target, rejected []Rejection) {
	broadcast := broadcastAddr(subnet)
	for _, t := range candidates {
		switch {
		case t.IP.To4() == nil:
			rejected = append(rejected, Rejection{Target: t, Reason: "not_ipv4"})
		case t.IP.Equal(gateway.IP):
			rejected = append(rejected, Rejection{Target: t, Reason: "is_gateway"})
		case t.IP.Equal(selfIP):
			rejected = append(rejected, Rejection{Target: t, Reason: "is_self"})
		case t.IP.Equal(net.IPv4bcast), broadcast != nil && t.IP.Equal(broadcast):
			rejected = append(rejected, Rejection{Target: t, Reason: "is_broadcast"})
		case t.IP.IsMulticast():
			rejected = append(rejected, Rejection{Target: t, Reason: "is_multicast"})
		case t.IP.IsUnspecified(), subnet != nil && t.IP.Equal(subnet.IP.Mask(subnet.Mask)):
			rejected = append(rejected, Rejection{Target: t, Reason: "is_network_address"})
		case subnet != nil && !subnet.Contains(t.IP):
			rejected = append(rejected, Rejection{Target: t, Reason: "outside_subnet"})
		case !isUnicastMAC(t.MAC):
			rejected = append(rejected, Rejection{Target: t, Reason: "mac_not_unicast"})
		case bytes.Equal(t.MAC, selfMAC):
			rejected = append(rejected, Rejection{Target: t, Reason: "mac_is_self"})
		case bytes.Equal(t.MAC, gateway.MAC):
			rejected = append(rejected, Rejection{Target: t, Reason: "mac_is_gateway"})
		case bypass[t.IP.String()]:
			rejected = append(rejected, Rejection{Target: t, Reason: "bypass_v4"})
		default:
			accepted = append(accepted, t)
		}
	}
	return accepted, rejected
}

// isUnicastMAC reports whether mac is a 6-byte, non-zero address with
// the group (multicast/broadcast) bit clear.
func isUnicastMAC(mac net.HardwareAddr) bool {
	if len(mac) != 6 || mac[0]&1 == 1 {
		return false
	}
	for _, b := range mac {
		if b != 0 {
			return true
		}
	}
	return false
}

// broadcastAddr computes subnet's IPv4 broadcast address, or nil if
// subnet is nil or not a valid IPv4 network.
func broadcastAddr(subnet *net.IPNet) net.IP {
	if subnet == nil {
		return nil
	}
	ip4 := subnet.IP.To4()
	mask := subnet.Mask
	if ip4 == nil || len(mask) != 4 {
		return nil
	}
	bcast := make(net.IP, 4)
	for i := range ip4 {
		bcast[i] = ip4[i] | ^mask[i]
	}
	return bcast
}

// ResolveGateway performs a genuine ARP request/reply exchange to
// learn the gateway's real hardware address. This must never be
// satisfied from the OS neighbor cache: the cache could already be
// poisoned -- by this worker's own prior ungraceful crash, or by
// another actor on the LAN -- which would make the worker treat
// existing poisoning as ground truth.
func ResolveGateway(sender ARPSender, gatewayIP net.IP) (net.HardwareAddr, error) {
	mac, err := sender.Resolve(gatewayIP)
	if err != nil {
		return nil, fmt.Errorf("resolve gateway %s: %w", gatewayIP, err)
	}
	return mac, nil
}
