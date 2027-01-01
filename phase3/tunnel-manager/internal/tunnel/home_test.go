package tunnel

import (
	"net/netip"
	"slices"
	"testing"
)

func TestAHomeKeepsEachAddressOnceInOrder(t *testing.T) {
	home, err := NewHome(51820, netip.Addr{}, []netip.Addr{
		netip.MustParseAddr("192.168.1.202"),
		netip.MustParseAddr("192.168.1.200"),
		netip.MustParseAddr("192.168.1.202"),
	})
	if err != nil {
		t.Fatalf("NewHome: %v", err)
	}

	want := []netip.Addr{netip.MustParseAddr("192.168.1.200"), netip.MustParseAddr("192.168.1.202")}
	if got := home.Addresses(); !slices.Equal(got, want) {
		t.Errorf("addresses = %v, want %v", got, want)
	}

	if home.Port() != 51820 {
		t.Errorf("port = %d", home.Port())
	}
}

func TestAHomeNeedsAValidPortAndIPv4Addresses(t *testing.T) {
	if _, err := NewHome(0, netip.Addr{}, nil); err == nil {
		t.Error("port 0 was accepted")
	}

	if _, err := NewHome(51820, netip.Addr{}, []netip.Addr{netip.MustParseAddr("2001:db8::1")}); err == nil {
		t.Error("an IPv6 address was accepted")
	}

	if _, err := NewHome(51820, netip.MustParseAddr("2001:db8::2"), nil); err == nil {
		t.Error("an IPv6 public address was accepted")
	}
}

func TestHomesAreEqualOnlyWithTheSamePortAndAddresses(t *testing.T) {
	one := []netip.Addr{netip.MustParseAddr("192.168.1.200")}
	a, _ := NewHome(51820, netip.Addr{}, one)
	b, _ := NewHome(51820, netip.Addr{}, one)
	c, _ := NewHome(51999, netip.Addr{}, one)
	d, _ := NewHome(51820, netip.Addr{}, nil)
	e, _ := NewHome(51820, netip.MustParseAddr("203.0.113.7"), one)

	if !a.Equal(b) || a.Equal(c) || a.Equal(d) || a.Equal(e) || !(Home{}).Equal(Home{}) {
		t.Error("Equal disagrees with the port, public address and addresses")
	}
}
