package netrange

import (
	"net/netip"
	"testing"
)

func TestEveryRangeParses(t *testing.T) {
	for _, cidr := range NonPublicIPv4() {
		if _, err := netip.ParsePrefix(cidr); err != nil {
			t.Errorf("%q: %v", cidr, err)
		}
	}
}

func TestNonPublicIPv4ReturnsACopy(t *testing.T) {
	NonPublicIPv4()[0] = "changed"
	if NonPublicIPv4()[0] == "changed" {
		t.Error("a caller changed the shared list")
	}
}

func TestNonPublicIPv4Set(t *testing.T) {
	want := "{ 0.0.0.0/8, 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16, " +
		"172.16.0.0/12, 192.168.0.0/16, 224.0.0.0/3 }"
	if got := NonPublicIPv4Set(); got != want {
		t.Errorf("NonPublicIPv4Set() = %q, want %q", got, want)
	}
}
