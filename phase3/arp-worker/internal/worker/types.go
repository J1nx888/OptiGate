// Package worker implements the ARP poisoning/restoration scheduler
// described in the internal design notes section 3. It
// is deliberately independent of any specific raw-socket library --
// see the ARPSender interface below -- so the scheduling, lease, and
// safety-check logic in this package can be unit tested without
// CAP_NET_RAW, a real NIC, or root. The production adapter wiring
// github.com/mdlayher/arp lives in the sibling ../arpio package.
package worker

import (
	"net"
	"time"
)

// Target is one device the worker is actively poisoning: its real IP
// and its real (unspoofed) hardware address, needed so corrective ARPs
// can restore the truth later.
type Target struct {
	IP  net.IP
	MAC net.HardwareAddr

	// Absent marks a device the controller has not seen confirmed on the
	// network recently (asleep, out of range, off). The worker keeps
	// telling it that the gateway is at this worker's MAC, so a device
	// that wakes up is intercepted from its first packet, but it does NOT
	// tell the gateway that this device's address is at this worker's
	// MAC -- neither by the periodic reply nor by answering the gateway's
	// "who-has". An absent device's address is therefore not claimed.
	//
	// Why: a DHCP server checks a candidate address with an ARP probe
	// before leasing it, and treats any answer as "already in use". The
	// full-duplex responder answered every such probe for every target, so
	// the gateway skipped each poisoned address -- including a returning
	// device's own previous one -- and handed it a different address on
	// every full DHCP discover (captured 2026-10-09: replies in 0.1 ms to
	// probes for addresses of devices that were not even on the network).
	// Zero value is present, preserving the old behaviour.
	Absent bool
}

// Generation is one immutable snapshot of "who to poison right now":
// one scheduler operates on this snapshot, not a thread per host. A
// new Generation from the controller always fully replaces the
// previous one -- there is no incremental add/remove of individual
// targets within a running generation.
type Generation struct {
	ID         uint64
	Gateway    Target
	Targets    []Target
	FullDuplex bool
}

// ARPSender abstracts sending/receiving ARP packets so this package's
// scheduling and safety-check logic can be unit tested without a real
// NIC or CAP_NET_RAW. See ../arpio for the production implementation
// (wraps github.com/mdlayher/arp).
type ARPSender interface {
	// Reply sends one ARP reply claiming senderIP is at senderMAC,
	// addressed on the wire to dstMAC. Used both for poisoning
	// (senderMAC = the worker's own MAC) and for corrective
	// restoration (senderMAC = the real owner's MAC).
	Reply(senderIP net.IP, senderMAC net.HardwareAddr, dstIP net.IP, dstMAC net.HardwareAddr) error

	// Resolve performs a genuine ARP request/reply exchange to learn
	// ip's real hardware address. Must never be satisfied from a
	// cache -- see ResolveGateway in safety.go for why.
	Resolve(ip net.IP) (net.HardwareAddr, error)

	Close() error
}

// ARPRequest is one inbound ARP request (an RFC 826 "who-has" query)
// observed on the wire: whoever is at RequesterIP/RequesterMAC is
// asking who owns TargetIP. Reported to RunResponder, which decides
// whether answering it is this worker's job right now -- see that
// method's own doc comment.
type ARPRequest struct {
	TargetIP     net.IP
	RequesterIP  net.IP
	RequesterMAC net.HardwareAddr

	// Broadcast is true when the request was sent to the Ethernet broadcast
	// address, false when it was sent directly to a MAC (unicast). A host
	// refreshing a cache entry it already holds (the gateway re-checking the
	// MAC it has for one of our targets, which is this worker's own) sends
	// unicast; a host with no entry, and a DHCP server probing whether an
	// address is free before leasing it, sends broadcast. See
	// matchActiveGeneration for why the gateway's broadcasts are not answered.
	Broadcast bool
}

// ARPRequestListener abstracts receiving inbound ARP requests, so
// RunResponder's matching/reply logic can be unit tested without a
// real NIC or CAP_NET_RAW. See ../arpio for the production
// implementation.
//
// This is deliberately a SEPARATE interface from ARPSender, backed in
// production by its own dedicated raw socket (see arpio.Listen):
// github.com/mdlayher/arp's Client.Resolve reads from whatever socket
// it's called on in its own internal loop, with no way for a second
// consumer to share it safely -- a listener sharing ResolveGateway's
// socket would race it for incoming frames, and either side could
// silently steal a packet meant for the other (a dropped ARP request,
// or a spuriously "timed out" gateway resolve). Two sockets, each with
// exactly one reader, has no such race -- Linux AF_PACKET allows any
// number of sockets to listen on the same interface/EtherType
// independently, at negligible cost.
type ARPRequestListener interface {
	// ReadRequest blocks until it observes an ARP request or the
	// listener is closed, in which case it returns a non-nil error and
	// must not be called again.
	ReadRequest() (ARPRequest, error)

	// Close unblocks any in-flight ReadRequest call. There's no
	// deadline parameter on ReadRequest to cancel it any other way, so
	// RunResponder's ctx-driven shutdown relies on this to actually
	// take effect.
	Close() error
}

// Config holds tunable constants that don't have real tuned values
// yet. The values in DefaultConfig are placeholders only -- do not
// treat them as tuned.
type Config struct {
	Interval          time.Duration
	CorrectiveRepeats int
	CorrectiveSpacing time.Duration

	// OnSendError, if non-nil, is called for every ARPSender.Reply()
	// failure. Optional (nil is fine) since this is observability, not
	// a behavior change -- the loop must keep running through
	// individual send failures; a single dropped frame must not tear
	// down the whole generation. Sustained failure is surfaced through
	// heartbeat_ack's send-failure counter, which the controller turns
	// into a fail_open Health status (ARP_SEND_FAILURE_THRESHOLD).
	OnSendError func(error)

	// OnResponderError, if non-nil, is called for every failed
	// ARPRequestListener.ReadRequest() while RunResponder keeps going
	// (internal #58). Optional, observability only.
	OnResponderError func(error)
}

// DefaultConfig returns conservative placeholder values. See the
// Config doc comment -- these are not soak-tested numbers.
func DefaultConfig() Config {
	return Config{
		Interval:          2 * time.Second,
		CorrectiveRepeats: 5,
		CorrectiveSpacing: 200 * time.Millisecond,
	}
}
