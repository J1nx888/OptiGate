//go:build linux

// Package arpio adapts github.com/mdlayher/arp to the worker.ARPSender
// and worker.ARPRequestListener interfaces (see internal/worker/types.go).
// This is the one piece of the whole project that actually needs
// CAP_NET_RAW.
//
// github.com/mdlayher/arp's Client.Resolve and arp.NewPacket take
// netip.Addr, not net.IP -- the conversion happens at the boundary
// (see toAddr/fromAddr) so the rest of the codebase (worker.ARPSender)
// can keep using net.IP, matching the stdlib and the rest of this
// project.
package arpio

import (
	"fmt"
	"net"
	"net/netip"
	"sync"
	"time"

	"github.com/mdlayher/arp"
	"github.com/mdlayher/ethernet"
	"github.com/mdlayher/packet"
	"golang.org/x/net/bpf"

	"github.com/J1nx888/parental_proxy/phase3/arp-worker/internal/worker"
)

// protocolARP is the AF_PACKET protocol value for ARP frames, used to
// open the raw sockets below -- the same EtherType arp.Dial itself
// filters on internally.
const protocolARP = int(ethernet.EtherTypeARP)

// resolveTimeout bounds one Resolve exchange with a read deadline, so
// the call really ends instead of being abandoned in a goroutine that
// keeps reading the socket. Shorter than worker.gatewayResolveTimeout
// (2s), which stays as the caller-side backstop, so a timed-out resolve
// has finished before the caller's timer fires.
const resolveTimeout = 1500 * time.Millisecond

// drainBudget caps how long Resolve spends discarding frames that queued
// on the resolver socket since the previous call.
const drainBudget = 100 * time.Millisecond

// dropAll is a BPF program that accepts no packets. The raw send socket
// only ever writes, but a socket bound to ETH_P_ARP would otherwise queue
// a copy of every ARP frame the box receives, forever (internal #94).
var dropAll = []bpf.RawInstruction{{Op: 0x06, K: 0}} // BPF_RET|BPF_K: "ret #0", keep 0 bytes

// Client wraps *arp.Client (used only for the genuine ARP
// request/reply exchange in Resolve -- see worker.ARPRequestListener's
// doc comment for why that must not share a socket with anything
// else) plus its own raw send socket, so Reply can always send the
// truth about this worker's real Ethernet address -- see Reply's own
// doc comment for the bug this works around.
type Client struct {
	c   *arp.Client
	raw *packet.Conn

	// rawMu guards raw.WriteTo: Reply is called concurrently by the
	// poisoning ticker, Shutdown's corrective pass, and
	// RunResponder's answers, and nothing above this adapter
	// serializes those against each other.
	rawMu   sync.Mutex
	selfMAC net.HardwareAddr

	// resolveMu serializes Resolve: two exchanges reading one socket
	// could each consume the other's reply.
	resolveMu sync.Mutex
}

// Dial opens a raw-socket ARP client bound to ifi. Requires
// CAP_NET_RAW (or root). That is the only capability the worker needs;
// its container currently still runs as root with Docker's default set
// plus NET_RAW (internal #92).
func Dial(ifi *net.Interface) (*Client, error) {
	c, err := arp.Dial(ifi)
	if err != nil {
		return nil, err
	}
	raw, err := packet.Listen(ifi, packet.Raw, protocolARP, &packet.Config{Filter: dropAll})
	if err != nil {
		_ = c.Close()
		return nil, fmt.Errorf("open raw send socket on %s: %w", ifi.Name, err)
	}
	return &Client{c: c, raw: raw, selfMAC: ifi.HardwareAddr}, nil
}

// Close releases both underlying raw sockets.
func (cl *Client) Close() error {
	rawErr := cl.raw.Close()
	arpErr := cl.c.Close()
	if rawErr != nil {
		return rawErr
	}
	return arpErr
}

// Resolve performs a genuine ARP request/reply exchange -- never
// served from a cache -- to learn ip's real hardware address. Used by
// worker.ResolveGateway at startup and on every replace_targets call.
//
// The resolver socket keeps receiving ARP frames between calls, so it
// first discards whatever has queued up; otherwise an old gateway reply
// (possibly hours old) would satisfy the request (internal #94). The exchange
// itself is bounded by a read deadline rather than abandoned on timeout.
func (cl *Client) Resolve(ip net.IP) (net.HardwareAddr, error) {
	addr, err := toAddr(ip)
	if err != nil {
		return nil, err
	}
	cl.resolveMu.Lock()
	defer cl.resolveMu.Unlock()

	cl.drainQueued()
	if err := cl.c.SetReadDeadline(time.Now().Add(resolveTimeout)); err != nil {
		return nil, err
	}
	defer func() { _ = cl.c.SetReadDeadline(time.Time{}) }()
	return cl.c.Resolve(addr)
}

// drainQueued reads and discards frames already waiting on the resolver
// socket, stopping at the first read that finds nothing within a
// millisecond, or after drainBudget.
func (cl *Client) drainQueued() {
	stop := time.Now().Add(drainBudget)
	for time.Now().Before(stop) {
		if err := cl.c.SetReadDeadline(time.Now().Add(time.Millisecond)); err != nil {
			return
		}
		if _, _, err := cl.c.Read(); err != nil {
			return
		}
	}
}

// Reply sends an ARP reply claiming senderIP is at senderMAC,
// addressed on the wire directly to dstMAC (unicast rather than
// broadcast -- what actually matters is the target's own ARP cache
// update, not whether the rest of the segment also observes the
// frame).
//
// This deliberately does NOT use (*arp.Client).WriteTo. That method
// sets the Ethernet frame's own source address to the ARP payload's
// SenderHardwareAddr -- fine when senderMAC is this worker's own MAC
// (ordinary poisoning), but wrong for a corrective reply, where
// senderMAC is the real gateway's or the real target's MAC (restoring
// the truth). Sent that way, the frame leaving this box's NIC would
// claim, at the Ethernet layer, to BE the gateway or the target. The
// upstream switch (the Orbi) believes that and moves its
// forwarding-table entry for that MAC onto this box's port -- observed
// live as Sam's tablet and the gateway both losing connectivity
// right after a shutdown/generation change (the internal development log, 2026-09-26).
// The Ethernet source must always be this worker's own real MAC,
// regardless of which MAC the ARP payload itself claims ownership
// under, so the frame is built by hand here instead of through
// WriteTo.
func (cl *Client) Reply(senderIP net.IP, senderMAC net.HardwareAddr, dstIP net.IP, dstMAC net.HardwareAddr) error {
	srcAddr, err := toAddr(senderIP)
	if err != nil {
		return err
	}
	dstAddr, err := toAddr(dstIP)
	if err != nil {
		return err
	}
	pkt, err := arp.NewPacket(arp.OperationReply, senderMAC, srcAddr, dstMAC, dstAddr)
	if err != nil {
		return err
	}
	pb, err := pkt.MarshalBinary()
	if err != nil {
		return err
	}

	f := &ethernet.Frame{
		Destination: dstMAC,
		Source:      cl.selfMAC, // always the box's real MAC -- see doc comment above
		EtherType:   ethernet.EtherTypeARP,
		Payload:     pb,
	}
	fb, err := f.MarshalBinary()
	if err != nil {
		return err
	}

	cl.rawMu.Lock()
	defer cl.rawMu.Unlock()
	_, err = cl.raw.WriteTo(fb, &packet.Addr{HardwareAddr: dstMAC})
	return err
}

// Listener listens for inbound ARP requests on its own dedicated raw
// socket, used to implement worker.ARPRequestListener -- see that
// interface's doc comment for why this must be a separate socket from
// Client's.
type Listener struct {
	c *arp.Client
}

// Listen opens a second raw ARP socket on ifi, dedicated to receiving
// only -- see Listener's own doc comment. Also requires CAP_NET_RAW,
// same as Dial.
func Listen(ifi *net.Interface) (*Listener, error) {
	c, err := arp.Dial(ifi)
	if err != nil {
		return nil, err
	}
	return &Listener{c: c}, nil
}

// Close releases the underlying raw socket, unblocking any in-flight
// ReadRequest call.
func (l *Listener) Close() error {
	return l.c.Close()
}

// ReadRequest blocks until it observes an ARP request (RFC 826
// "who-has") on the wire; replies and anything malformed are skipped
// silently, the same way (*arp.Client).Resolve filters unrelated
// traffic on its own socket.
func (l *Listener) ReadRequest() (worker.ARPRequest, error) {
	for {
		p, hdr, err := l.c.Read()
		if err != nil {
			return worker.ARPRequest{}, err
		}
		if p.Operation != arp.OperationRequest {
			continue
		}
		targetIP, err := fromAddr(p.TargetIP)
		if err != nil {
			continue // not IPv4 -- not something this worker ever poisons
		}
		requesterIP, err := fromAddr(p.SenderIP)
		if err != nil {
			continue
		}
		return worker.ARPRequest{
			TargetIP:     targetIP,
			RequesterIP:  requesterIP,
			RequesterMAC: p.SenderHardwareAddr,
			Broadcast:    hdr != nil && isBroadcastMAC(hdr.Destination),
		}, nil
	}
}

// isBroadcastMAC reports whether mac is the Ethernet broadcast address.
func isBroadcastMAC(mac net.HardwareAddr) bool {
	if len(mac) != 6 {
		return false
	}
	for _, b := range mac {
		if b != 0xff {
			return false
		}
	}
	return true
}

// toAddr converts a net.IP (as used throughout worker.ARPSender and
// the rest of this project) to the netip.Addr that mdlayher/arp's
// current API requires. IPv4-only, matching the rest of this project
// (Generation/Target are IPv4-only per the design doc).
func toAddr(ip net.IP) (netip.Addr, error) {
	ip4 := ip.To4()
	if ip4 == nil {
		return netip.Addr{}, fmt.Errorf("not an IPv4 address: %v", ip)
	}
	addr, ok := netip.AddrFromSlice(ip4)
	if !ok {
		return netip.Addr{}, fmt.Errorf("invalid IPv4 address: %v", ip)
	}
	return addr, nil
}

// fromAddr is toAddr's inverse: it converts a netip.Addr, as read off
// the wire in a Packet, back to the net.IP the rest of this project
// (worker.ARPRequest included) uses. IPv4-only, same as toAddr.
func fromAddr(a netip.Addr) (net.IP, error) {
	if !a.Is4() {
		return nil, fmt.Errorf("not an IPv4 address: %v", a)
	}
	b := a.As4()
	return net.IP(b[:]), nil
}
