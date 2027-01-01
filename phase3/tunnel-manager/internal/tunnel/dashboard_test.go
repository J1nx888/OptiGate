package tunnel

import (
	"fmt"
	"net/netip"
	"testing"
)

func TestTheDashboardIsReachableOnEveryAddressOrOneHomeAddressButNotLoopback(t *testing.T) {
	dialed := []netip.Addr{netip.MustParseAddr("10.214.0.1"), netip.MustParseAddr("192.168.1.200")}

	cases := []struct {
		bind      string
		reachable bool
		targets   string
	}{
		{"0.0.0.0", true, "[10.214.0.1 192.168.1.200]"},
		{"192.168.1.200", true, "[192.168.1.200]"},
		{"192.168.1.201", true, "[192.168.1.201]"},
		{"127.0.0.1", false, "[10.214.0.1 192.168.1.200]"},
		{"localhost", false, "[10.214.0.1 192.168.1.200]"},
		{"", false, "[10.214.0.1 192.168.1.200]"},
	}

	for _, c := range cases {
		d, err := NewDashboard(c.bind)
		if err != nil {
			t.Fatalf("NewDashboard(%q): %v", c.bind, err)
		}

		if got := fmt.Sprint(d.Targets(dialed)); d.Reachable() != c.reachable || got != c.targets {
			t.Errorf("NewDashboard(%q) = reachable %v, targets %s; want %v, %s",
				c.bind, d.Reachable(), got, c.reachable, c.targets)
		}
	}
}

func TestADashboardBindThatIsNotIPv4IsRefused(t *testing.T) {
	for _, bind := range []string{"::", "not-an-address", "192.168.1"} {
		if _, err := NewDashboard(bind); err == nil {
			t.Errorf("NewDashboard(%q) accepted", bind)
		}
	}
}

func TestAnAdminPhoneIsOnlyInTheAdminSet(t *testing.T) {
	policy := NewPolicy([]Peer{
		{Address: netip.MustParseAddr("10.214.0.254"), Forwarding: Allowed, Admin: true},
		{Address: netip.MustParseAddr("10.214.0.2"), Forwarding: Allowed},
	})

	if got := policy.Admin(); len(got) != 1 || got[0].String() != "10.214.0.254" {
		t.Errorf("admin = %v", got)
	}

	if got := policy.Allowed(); len(got) != 1 || got[0].String() != "10.214.0.2" {
		t.Errorf("allowed = %v, the admin phone must never be forwarded", got)
	}

	if len(policy.Blocked()) != 0 || len(policy.Bump()) != 0 {
		t.Errorf("blocked = %v, bump = %v", policy.Blocked(), policy.Bump())
	}
}
