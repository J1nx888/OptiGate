package tunnel

import (
	"net/netip"
	"testing"
)

func mustNetwork(t *testing.T, blockPage netip.Addr) Network {
	t.Helper()

	n, err := NewNetwork("wg0", "eth0", netip.MustParsePrefix("10.214.0.0/24"), blockPage, 5354, 51820)
	if err != nil {
		t.Fatalf("NewNetwork: %v", err)
	}

	return n
}

func TestTheBoxTakesTheFirstHostOfTheRange(t *testing.T) {
	n := mustNetwork(t, netip.Addr{})

	if got := n.BoxAddress(); got != netip.MustParseAddr("10.214.0.1") {
		t.Errorf("BoxAddress = %s", got)
	}

	if got := n.BoxPrefix(); got != netip.MustParsePrefix("10.214.0.1/24") {
		t.Errorf("BoxPrefix = %s", got)
	}
}

func TestThePeersMayOpenTheKidsPageOnTheHomeAddressOnlyWhenItIsKnown(t *testing.T) {
	if got := mustNetwork(t, netip.Addr{}).LocalAddresses(); len(got) != 1 {
		t.Errorf("without a block-page address: %v", got)
	}

	home := netip.MustParseAddr("192.168.1.200")
	got := mustNetwork(t, home).LocalAddresses()

	if len(got) != 2 || got[1] != home {
		t.Errorf("with a block-page address: %v", got)
	}
}

func TestARangeOutsideTheSettingsLimitsIsRefused(t *testing.T) {
	for _, raw := range []string{
		"not a range",
		"10.214.0.1/24",
		"10.0.0.0/8",
		"10.214.0.0/30",
		"8.8.8.0/24",
		"fd00::/64",
	} {
		if _, err := ParseRange(raw); err == nil {
			t.Errorf("ParseRange(%q) was accepted", raw)
		}
	}

	if _, err := ParseRange("10.214.0.0/24"); err != nil {
		t.Errorf("the default range was refused: %v", err)
	}
}

func TestANetworkNeedsTwoDifferentInterfacesAndValidPorts(t *testing.T) {
	addrRange := netip.MustParsePrefix("10.214.0.0/24")

	cases := []struct {
		iface, uplink string
		resolver      int
		listen        int
	}{
		{"", "eth0", 5354, 51820},
		{"wg0", "", 5354, 51820},
		{"eth0", "eth0", 5354, 51820},
		{"wg0", "eth0", 0, 51820},
		{"wg0", "eth0", 5354, 70000},
	}

	for _, c := range cases {
		if _, err := NewNetwork(c.iface, c.uplink, addrRange, netip.Addr{}, c.resolver, c.listen); err == nil {
			t.Errorf("NewNetwork(%+v) was accepted", c)
		}
	}

	if _, err := NewNetwork("wg0", "eth0", addrRange, netip.MustParseAddr("fd00::1"), 5354, 51820); err == nil {
		t.Error("an IPv6 block-page address was accepted")
	}
}
