package tunnel

import (
	"fmt"
	"net/netip"
	"strings"
)

// DashboardPort is dashboard-tls's port (dashboard-tls/haproxy.cfg).
const DashboardPort = 8787

// Dashboard is where admin phones reach the dashboard over the tunnel
// (internal #247), port 8787. A phone opens it on the box's home address, the
// one every device on the home network uses (its QR code's only address),
// or, with a code made before that, on the box's tunnel address.
// dashboard-tls listens on DASHBOARD_BIND. On every address (0.0.0.0) it
// answers on either address itself; on one home-network address the rules
// forward the phone's connection there; on loopback the tunnel can't reach
// it, and admin phones reach nothing.
//
// The zero Dashboard can't be reached.
type Dashboard struct {
	reachable bool
	// forwardTo is the address dashboard-tls listens on when it isn't
	// every address; the zero Addr otherwise.
	forwardTo netip.Addr
}

// NewDashboard reads DASHBOARD_BIND. Empty, "localhost" and loopback give
// the zero Dashboard; anything that isn't an IPv4 address is an error.
func NewDashboard(bind string) (Dashboard, error) {
	bind = strings.TrimSpace(bind)
	if bind == "" || bind == "localhost" {
		return Dashboard{}, nil
	}

	addr, err := netip.ParseAddr(bind)
	if err != nil || !addr.Is4() {
		return Dashboard{}, fmt.Errorf("DASHBOARD_BIND %q isn't an IPv4 address", bind)
	}

	switch {
	case addr.IsLoopback():
		return Dashboard{}, nil
	case addr.IsUnspecified():
		return Dashboard{reachable: true}, nil
	default:
		return Dashboard{reachable: true, forwardTo: addr}, nil
	}
}

// Reachable is whether admin phones can reach the dashboard at all.
func (d Dashboard) Reachable() bool { return d.reachable }

// ForwardTo is the address the phones' connections are forwarded to, or
// the zero Addr when dashboard-tls answers on the tunnel address itself.
func (d Dashboard) ForwardTo() netip.Addr { return d.forwardTo }

// Targets are the addresses a phone's connection to one of dialed arrives
// at once forwarded: ForwardTo when set, else dialed themselves.
func (d Dashboard) Targets(dialed []netip.Addr) []netip.Addr {
	if d.forwardTo.IsValid() {
		return []netip.Addr{d.forwardTo}
	}

	return dialed
}
