package tunnel

import (
	"net/netip"
	"slices"
	"testing"
)

func policyPeer(address string, forwarding Forwarding) Peer {
	return Peer{Address: netip.MustParseAddr(address), Forwarding: forwarding}
}

func TestABumpedPeerIsAllowedTooAndEveryOtherValueIsBlocked(t *testing.T) {
	policy := NewPolicy([]Peer{
		policyPeer("10.214.0.4", Bumped),
		policyPeer("10.214.0.2", Allowed),
		policyPeer("10.214.0.3", Blocked),
		policyPeer("10.214.0.5", Forwarding("")),
	})

	addrs := func(raw ...string) []netip.Addr {
		out := make([]netip.Addr, len(raw))
		for i, r := range raw {
			out[i] = netip.MustParseAddr(r)
		}

		return out
	}

	if got := policy.Allowed(); !slices.Equal(got, addrs("10.214.0.2", "10.214.0.4")) {
		t.Errorf("allowed = %v", got)
	}

	if got := policy.Bump(); !slices.Equal(got, addrs("10.214.0.4")) {
		t.Errorf("bump = %v", got)
	}

	if got := policy.Blocked(); !slices.Equal(got, addrs("10.214.0.3", "10.214.0.5")) {
		t.Errorf("blocked = %v", got)
	}
}

func TestTheOrderOfThePeersDoesNotChangeThePolicy(t *testing.T) {
	a := policyPeer("10.214.0.2", Allowed)
	b := policyPeer("10.214.0.3", Allowed)

	if !NewPolicy([]Peer{a, b}).Equal(NewPolicy([]Peer{b, a})) {
		t.Error("the same peers in another order made another policy")
	}

	if NewPolicy([]Peer{a, b}).Equal(NewPolicy([]Peer{a})) {
		t.Error("different peers made an equal policy")
	}
}

func TestAnUnknownStoredValueReadsAsBlocked(t *testing.T) {
	if got, ok := ParseForwarding("open"); ok || got != Blocked {
		t.Errorf("ParseForwarding(open) = %q, %v", got, ok)
	}

	if got, ok := ParseForwarding("bump"); !ok || got != Bumped {
		t.Errorf("ParseForwarding(bump) = %q, %v", got, ok)
	}
}
