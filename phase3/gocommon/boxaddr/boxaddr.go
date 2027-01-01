// Package boxaddr reads the box's own LAN address from DASHBOARD_URL.
//
// DASHBOARD_URL is the one setting that already says where the box is
// (the controller requires it), so the Go services read it rather than
// adding a second setting that could drift from it. It is the Go side of
// common/optigate_rewrite.py's parse_block_page_ip().
package boxaddr

import (
	"net/netip"
	"net/url"
)

// FromDashboardURL returns the URL's host when it is a literal IPv4
// address ("http://192.168.1.200:8787" -> 192.168.1.200), and false for
// anything else: a hostname, an IPv6 literal, an empty or malformed URL.
// Callers treat false as "not configured", not as an error.
func FromDashboardURL(dashboardURL string) (netip.Addr, bool) {
	parsed, err := url.Parse(dashboardURL)
	if err != nil {
		return netip.Addr{}, false
	}
	addr, err := netip.ParseAddr(parsed.Hostname())
	if err != nil || !addr.Is4() {
		return netip.Addr{}, false
	}
	return addr, true
}
