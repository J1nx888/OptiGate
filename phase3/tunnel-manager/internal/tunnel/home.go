package tunnel

import (
	"fmt"
	"net/netip"
	"slices"
)

// Home is how protected devices at home reach the box directly: their
// addresses on the home network, and the public address and port their
// tunnel is sent to. The box's interception already routes their traffic
// through it, so the rules can take that traffic before it goes out to the
// router and back.
//
// With the public address known, the rules take that port at that address
// from any source; the addresses matter only while it is unknown (the zero
// Addr), when the rules take that port from them to any address that isn't
// the box's.
//
// The zero Home redirects nothing.
type Home struct {
	port      int
	public    netip.Addr
	addresses []netip.Addr
}

// NewHome checks the port and the public address, and keeps each IPv4
// address once, in order.
func NewHome(port int, public netip.Addr, addresses []netip.Addr) (Home, error) {
	if !validPort(port) {
		return Home{}, fmt.Errorf("the public port must be %d-%d: %d", minPort, maxPort, port)
	}

	if public.IsValid() && !public.Is4() {
		return Home{}, fmt.Errorf("the public address %s isn't IPv4", public)
	}

	kept := make([]netip.Addr, 0, len(addresses))

	for _, addr := range addresses {
		if !addr.Is4() {
			return Home{}, fmt.Errorf("the home address %s isn't IPv4", addr)
		}

		kept = append(kept, addr)
	}

	slices.SortFunc(kept, netip.Addr.Compare)

	return Home{port: port, public: public, addresses: slices.Compact(kept)}, nil
}

// Port is the public port; 0 for the zero Home.
func (h Home) Port() int { return h.port }

// Public is the home's public address, or the zero Addr when unknown.
func (h Home) Public() netip.Addr { return h.public }

func (h Home) Addresses() []netip.Addr { return slices.Clone(h.addresses) }

func (h Home) Equal(other Home) bool {
	return h.port == other.port && h.public == other.public && slices.Equal(h.addresses, other.addresses)
}
