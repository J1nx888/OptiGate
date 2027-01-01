package tunnel

import (
	"net/netip"
	"slices"
)

// Forwarding is what the tunnel does with a peer's traffic, as the
// controller decides it (controller/tunnel_policy.py, tunnel_peers.policy).
type Forwarding string

const (
	// Blocked: only the resolver and the kids' page answer.
	Blocked Forwarding = "blocked"
	// Allowed: forwarded straight to the internet.
	Allowed Forwarding = "allowed"
	// Bumped: forwarded, with the web through the proxy.
	Bumped Forwarding = "bump"
)

// ParseForwarding reads a stored value. Anything unknown is Blocked.
func ParseForwarding(raw string) (Forwarding, bool) {
	switch forwarding := Forwarding(raw); forwarding {
	case Blocked, Allowed, Bumped:
		return forwarding, true
	default:
		return Blocked, false
	}
}

// Policy is the tunnel's sets of peer addresses. A bumped peer is in both
// allowed and bump, as the home network's sets have it. An admin phone is
// only in admin.
type Policy struct {
	allowed []netip.Addr
	bump    []netip.Addr
	blocked []netip.Addr
	admin   []netip.Addr
}

func NewPolicy(peers []Peer) Policy {
	var policy Policy

	for _, peer := range peers {
		if peer.Admin {
			policy.admin = append(policy.admin, peer.Address)
			continue
		}

		switch peer.Forwarding {
		case Bumped:
			policy.allowed = append(policy.allowed, peer.Address)
			policy.bump = append(policy.bump, peer.Address)
		case Allowed:
			policy.allowed = append(policy.allowed, peer.Address)
		default:
			policy.blocked = append(policy.blocked, peer.Address)
		}
	}

	for _, set := range []*[]netip.Addr{&policy.allowed, &policy.bump, &policy.blocked, &policy.admin} {
		slices.SortFunc(*set, netip.Addr.Compare)
	}

	return policy
}

func (p Policy) Allowed() []netip.Addr { return slices.Clone(p.allowed) }

func (p Policy) Bump() []netip.Addr { return slices.Clone(p.bump) }

func (p Policy) Blocked() []netip.Addr { return slices.Clone(p.blocked) }

func (p Policy) Admin() []netip.Addr { return slices.Clone(p.admin) }

func (p Policy) Equal(other Policy) bool {
	return slices.Equal(p.allowed, other.allowed) &&
		slices.Equal(p.bump, other.bump) &&
		slices.Equal(p.blocked, other.blocked) &&
		slices.Equal(p.admin, other.admin)
}
