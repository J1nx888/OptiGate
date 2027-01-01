// Package ports holds the ports the Go services' redirects match and send
// to. The listeners' side is set in docker-compose.yml.
package ports

const (
	// DNS and DoT are what devices send to. DoT is redirected to the same
	// plain-DNS listener on purpose: the TLS handshake fails, so a device
	// can't resolve past the filter.
	DNS = 53
	DoT = 853

	HTTP  = 80
	HTTPS = 443

	// AlternateHTTPS are the other ports Cloudflare answers a site's HTTPS
	// on, as an nftables set. Only 443 is redirected to the proxy, so a
	// decrypted device is refused these (internal #823).
	AlternateHTTPS = "{ 2053, 2083, 2087, 2096, 8443 }"

	// Resolver is docker-compose.yml's default DNS_PORT, where Technitium
	// listens. Not 5353 (mDNS, often taken by avahi-daemon) nor 5355
	// (systemd-resolved's LLMNR).
	Resolver = 5356

	// SquidIntercept is Squid's intercept listener for port 80, and
	// SNIRouter is sni-router's for port 443.
	SquidIntercept = 3129
	SNIRouter      = 3130

	// CaptivePortal is the dashboard's sign-in page for devices nobody has
	// identified yet (dashboard/captive_portal_server.py).
	CaptivePortal = 3131
)
