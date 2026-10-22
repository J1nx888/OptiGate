package arpio

import (
	"net"
	"testing"
)

func TestIsBroadcastMAC(t *testing.T) {
	cases := []struct {
		mac  net.HardwareAddr
		want bool
	}{
		{net.HardwareAddr{0xff, 0xff, 0xff, 0xff, 0xff, 0xff}, true},
		{net.HardwareAddr{0xe8, 0xff, 0x1e, 0xd0, 0xcb, 0xe7}, false}, // a unicast MAC with some 0xff bytes
		{net.HardwareAddr{0xff, 0xff, 0xff, 0xff, 0xff, 0xfe}, false},
		{net.HardwareAddr{}, false},
		{nil, false},
	}
	for _, c := range cases {
		if got := isBroadcastMAC(c.mac); got != c.want {
			t.Errorf("isBroadcastMAC(%v) = %v, want %v", c.mac, got, c.want)
		}
	}
}
