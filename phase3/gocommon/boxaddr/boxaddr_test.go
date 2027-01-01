package boxaddr

import "testing"

// Mirrors common/optigate_rewrite.py's parse_block_page_ip() tests.
func TestFromDashboardURL(t *testing.T) {
	cases := []struct {
		name string
		in   string
		want string
	}{
		{"plain http URL with port", "http://192.168.1.200:8787", "192.168.1.200"},
		{"plain http URL with no port", "http://192.168.1.200", "192.168.1.200"},
		{"https URL", "https://192.168.1.200:8787", "192.168.1.200"},
		{"loopback is still an IPv4 address", "http://127.0.0.1:8787", "127.0.0.1"},
		{"empty string", "", ""},
		{"a real hostname, not an IP", "http://dashboard.example.com:8787", ""},
		{"malformed URL", "://not a url", ""},
		{"IPv6 literal", "http://[::1]:8787", ""},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			addr, ok := FromDashboardURL(tc.in)
			got := ""
			if ok {
				got = addr.String()
			}
			if got != tc.want {
				t.Errorf("FromDashboardURL(%q) = %q, want %q", tc.in, got, tc.want)
			}
		})
	}
}
