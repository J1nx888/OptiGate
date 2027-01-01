// Package tunnel holds the values every part of tunnel-manager shares:
// the tunnel's network, its peers and their heartbeats.
package tunnel

import (
	"errors"
	"fmt"
	"net/netip"
)

const (
	// The same limits as common/tunnel.py's parse_range(), which checks the
	// setting when it is saved; this side refuses anything else it reads.
	minRangePrefix = 16
	maxRangePrefix = 29

	minPort = 1
	maxPort = 65535
)

// Network is what the rules and the interface are built from.
type Network struct {
	iface        string
	uplink       string
	addrRange    netip.Prefix
	blockPage    netip.Addr
	resolverPort int
	listenPort   int
}

// NewNetwork checks every value. blockPage may be the zero Addr when the
// box's home address isn't known.
func NewNetwork(iface, uplink string, addrRange netip.Prefix, blockPage netip.Addr, resolverPort, listenPort int) (Network, error) {
	if iface == "" || uplink == "" {
		return Network{}, errors.New("the tunnel and uplink interfaces must both be named")
	}

	if iface == uplink {
		return Network{}, fmt.Errorf("the tunnel interface %q can't also be the uplink", iface)
	}

	if err := checkRange(addrRange); err != nil {
		return Network{}, err
	}

	if blockPage.IsValid() && !blockPage.Is4() {
		return Network{}, fmt.Errorf("the block-page address %s isn't IPv4", blockPage)
	}

	if !validPort(resolverPort) || !validPort(listenPort) {
		return Network{}, fmt.Errorf("ports must be %d-%d: resolver %d, listen %d", minPort, maxPort, resolverPort, listenPort)
	}

	return Network{
		iface:        iface,
		uplink:       uplink,
		addrRange:    addrRange,
		blockPage:    blockPage,
		resolverPort: resolverPort,
		listenPort:   listenPort,
	}, nil
}

// ParseRange reads the tunnel_range setting.
func ParseRange(raw string) (netip.Prefix, error) {
	prefix, err := netip.ParsePrefix(raw)
	if err != nil {
		return netip.Prefix{}, fmt.Errorf("tunnel range %q: %w", raw, err)
	}

	return prefix, checkRange(prefix)
}

func checkRange(prefix netip.Prefix) error {
	if !prefix.IsValid() || !prefix.Addr().Is4() {
		return fmt.Errorf("tunnel range %s isn't an IPv4 network", prefix)
	}

	if prefix.Masked() != prefix {
		return fmt.Errorf("tunnel range %s has host bits set", prefix)
	}

	if prefix.Bits() < minRangePrefix || prefix.Bits() > maxRangePrefix {
		return fmt.Errorf("tunnel range %s must be /%d to /%d", prefix, minRangePrefix, maxRangePrefix)
	}

	if !prefix.Addr().IsPrivate() {
		return fmt.Errorf("tunnel range %s isn't a private network", prefix)
	}

	return nil
}

func validPort(port int) bool {
	return port >= minPort && port <= maxPort
}

func (n Network) Interface() string { return n.iface }

func (n Network) Uplink() string { return n.uplink }

func (n Network) Range() netip.Prefix { return n.addrRange }

func (n Network) ResolverPort() int { return n.resolverPort }

func (n Network) ListenPort() int { return n.listenPort }

func (n Network) BoxAddress() netip.Addr { return BoxAddressIn(n.addrRange) }

// BoxAddressIn is the box's own address inside a range: its first host, as
// common/tunnel.py's box_address().
func BoxAddressIn(addrRange netip.Prefix) netip.Addr { return addrRange.Addr().Next() }

// BoxPrefix is the box's address with the range's length, for the interface.
func (n Network) BoxPrefix() netip.Prefix {
	return netip.PrefixFrom(n.BoxAddress(), n.addrRange.Bits())
}

// LocalAddresses are the box's addresses a peer may open the kids' page on:
// its tunnel address, and its home address when known.
func (n Network) LocalAddresses() []netip.Addr {
	if n.blockPage.IsValid() {
		return []netip.Addr{n.BoxAddress(), n.blockPage}
	}

	return []netip.Addr{n.BoxAddress()}
}
