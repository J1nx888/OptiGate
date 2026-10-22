package worker

import (
	"net"
	"testing"
)

func TestValidateTargets_RejectsGatewaySelfBroadcastMulticastBypass(t *testing.T) {
	selfIP := net.ParseIP("192.168.1.200")
	gw := Target{IP: net.ParseIP("192.168.1.1"), MAC: mustMAC("02:00:00:00:00:02")}
	_, subnet, err := net.ParseCIDR("192.168.1.0/24")
	if err != nil {
		t.Fatal(err)
	}
	bypass := map[string]bool{"192.168.1.5": true}

	legit := net.ParseIP("192.168.1.21")
	candidates := []Target{
		{IP: gw.IP, MAC: gw.MAC},
		{IP: selfIP, MAC: mustMAC("02:00:00:00:00:01")},
		{IP: net.ParseIP("192.168.1.255"), MAC: mustMAC("02:00:00:00:00:03")},
		{IP: net.ParseIP("224.0.0.1"), MAC: mustMAC("02:00:00:00:00:04")},
		{IP: net.ParseIP("192.168.1.5"), MAC: mustMAC("02:00:00:00:00:05")},
		{IP: legit, MAC: mustMAC("02:00:00:00:00:06")},
	}

	accepted, rejected := ValidateTargets(selfIP, mustMAC("02:00:00:00:00:01"), gw, subnet, bypass, candidates)

	if len(accepted) != 1 || !accepted[0].IP.Equal(legit) {
		t.Fatalf("expected exactly the one legitimate target accepted, got %+v", accepted)
	}
	if len(rejected) != 5 {
		t.Fatalf("expected 5 rejections (gateway, self, broadcast, multicast, bypass), got %d: %+v", len(rejected), rejected)
	}
}

func TestBroadcastAddr(t *testing.T) {
	_, subnet, err := net.ParseCIDR("192.168.1.0/24")
	if err != nil {
		t.Fatal(err)
	}
	got := broadcastAddr(subnet)
	want := net.ParseIP("192.168.1.255").To4()
	if got == nil || !got.Equal(want) {
		t.Fatalf("broadcastAddr(%v) = %v, want %v", subnet, got, want)
	}
}

// TestValidateTargets_RejectsBadMACsAndNonHostIPs covers the MAC and
// address-range checks added for internal #95.
func TestValidateTargets_RejectsBadMACsAndNonHostIPs(t *testing.T) {
	selfIP := net.ParseIP("192.168.1.200")
	selfMAC := mustMAC("02:00:00:00:00:01")
	gw := Target{IP: net.ParseIP("192.168.1.1"), MAC: mustMAC("02:00:00:00:00:02")}
	_, subnet, err := net.ParseCIDR("192.168.1.0/24")
	if err != nil {
		t.Fatal(err)
	}
	cases := []struct {
		target Target
		reason string
	}{
		{Target{IP: net.ParseIP("192.168.1.30"), MAC: mustMAC("ff:ff:ff:ff:ff:ff")}, "mac_not_unicast"},
		{Target{IP: net.ParseIP("192.168.1.31"), MAC: mustMAC("01:00:5e:00:00:01")}, "mac_not_unicast"},
		{Target{IP: net.ParseIP("192.168.1.32"), MAC: mustMAC("00:00:00:00:00:00")}, "mac_not_unicast"},
		{Target{IP: net.ParseIP("192.168.1.33"), MAC: selfMAC}, "mac_is_self"},
		{Target{IP: net.ParseIP("192.168.1.34"), MAC: gw.MAC}, "mac_is_gateway"},
		{Target{IP: net.ParseIP("10.0.0.5"), MAC: mustMAC("02:00:00:00:00:35")}, "outside_subnet"},
		{Target{IP: net.ParseIP("255.255.255.255"), MAC: mustMAC("02:00:00:00:00:36")}, "is_broadcast"},
		{Target{IP: net.ParseIP("0.0.0.0"), MAC: mustMAC("02:00:00:00:00:37")}, "is_network_address"},
		{Target{IP: net.ParseIP("192.168.1.0"), MAC: mustMAC("02:00:00:00:00:38")}, "is_network_address"},
		{Target{IP: net.ParseIP("fe80::1"), MAC: mustMAC("02:00:00:00:00:39")}, "not_ipv4"},
	}
	for _, c := range cases {
		accepted, rejected := ValidateTargets(selfIP, selfMAC, gw, subnet, nil, []Target{c.target})
		if len(accepted) != 0 || len(rejected) != 1 || rejected[0].Reason != c.reason {
			t.Errorf("%v %v: got accepted=%v rejected=%+v, want reason %q", c.target.IP, c.target.MAC, accepted, rejected, c.reason)
		}
	}
}
