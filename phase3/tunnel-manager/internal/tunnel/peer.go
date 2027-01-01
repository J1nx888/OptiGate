package tunnel

import (
	"net/netip"
	"time"

	"golang.zx2c4.com/wireguard/wgctrl/wgtypes"
)

// Peer is one row of tunnel_peers: a device's public key, its one
// address inside the range, and what the tunnel forwards for it. An admin
// phone (admin_peers, internal #247) is a Peer with Admin set: it reaches only
// the dashboard and is never forwarded, whatever Forwarding says.
type Peer struct {
	PublicKey  wgtypes.Key
	Address    netip.Addr
	Forwarding Forwarding
	Admin      bool
}

// AllowedPrefix is the only source address the interface accepts from it.
func (p Peer) AllowedPrefix() netip.Prefix {
	return netip.PrefixFrom(p.Address, p.Address.BitLen())
}

// Heartbeat is what the interface last saw from a peer. A zero
// LastHandshake means it has never connected; a zero Endpoint, that the
// address it connects from isn't known.
type Heartbeat struct {
	PublicKey     wgtypes.Key
	LastHandshake time.Time
	ReceivedBytes int64
	Endpoint      netip.Addr
}
