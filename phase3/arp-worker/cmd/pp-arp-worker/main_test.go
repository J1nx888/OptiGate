package main

import (
	"context"
	"errors"
	"net"
	"testing"

	"github.com/J1nx888/parental_proxy/phase3/arp-worker/internal/ipc"
	"github.com/J1nx888/parental_proxy/phase3/arp-worker/internal/worker"
)

var errResolveTimedOut = errors.New("fake: gateway ARP resolve timed out")

// testGatewayMAC is the gateway MAC every existing test's wire message
// uses; fakeSender's default Resolve() return matches this so those
// tests keep exercising their OWN concern (target validation, not
// gateway verification) without also having to know about that check.
var testGatewayMAC = net.HardwareAddr{0xaa, 0xbb, 0xcc, 0xdd, 0xee, 0x01}

// fakeSender is a minimal worker.ARPSender double -- no real socket or
// CAP_NET_RAW needed, just enough for a *worker.Worker to exist and
// ApplyGeneration to run without erroring, so HandleReplaceTargets's
// OWN logic (target validation, target count, failure reporting, and
// gateway live-verification) can be tested in isolation. resolveMAC/
// resolveErr are configurable per test; the zero value of
// fakeSender{} would resolve to (nil, nil), which fails EVERY
// generation shut (a nil MAC never bytes.Equal()s a real one) --
// tests that don't care about gateway verification should use
// newTestHandler() below, which sets resolveMAC to testGatewayMAC.
type fakeSender struct {
	resolveMAC net.HardwareAddr
	resolveErr error
}

func (fakeSender) Reply(net.IP, net.HardwareAddr, net.IP, net.HardwareAddr) error { return nil }
func (f fakeSender) Resolve(net.IP) (net.HardwareAddr, error)                     { return f.resolveMAC, f.resolveErr }
func (fakeSender) Close() error                                                   { return nil }

func newTestHandler(t *testing.T) *controllerHandler {
	t.Helper()
	return newTestHandlerWithSender(t, fakeSender{resolveMAC: testGatewayMAC})
}

func newTestHandlerWithSender(t *testing.T, sender fakeSender) *controllerHandler {
	t.Helper()
	w := worker.New(sender, net.HardwareAddr{0xaa, 0xbb, 0xcc, 0xdd, 0xee, 0x99}, worker.DefaultConfig())
	_, subnet, err := net.ParseCIDR("192.168.1.50/24")
	if err != nil {
		t.Fatalf("ParseCIDR: %v", err)
	}
	h := &controllerHandler{
		worker: w,
		selfIP: net.ParseIP("192.168.1.50"),
		subnet: subnet,
	}
	h.lease = worker.NewLeaseMonitor(worker.DefaultConfig().Interval, 5, h.onLeaseExpired)
	t.Cleanup(h.lease.Stop)
	return h
}

// TestHandleReplaceTargets_RejectsTheGateway confirms
// HandleReplaceTargets actually calls worker.ValidateTargets, so a
// controller-side bug sending the gateway's own IP as a "poison this"
// target is rejected rather than applied unquestioningly.
func TestHandleReplaceTargets_RejectsTheGateway(t *testing.T) {
	h := newTestHandler(t)
	reply := h.HandleReplaceTargets(ipc.ReplaceTargets{
		V: ipc.ProtocolVersion, Op: "replace_targets", Generation: 1,
		Gateway: ipc.Target{IP: "192.168.1.1", MAC: "aa:bb:cc:dd:ee:01"},
		Targets: []ipc.Target{
			{IP: "192.168.1.1", MAC: "aa:bb:cc:dd:ee:01"},  // the gateway itself -- must be rejected
			{IP: "192.168.1.21", MAC: "aa:bb:cc:dd:ee:22"}, // a normal target -- must be accepted
		},
	})
	ack, ok := reply[0].(ipc.GenerationApplied)
	if !ok {
		t.Fatalf("expected a GenerationApplied reply, got %T", reply[0])
	}
	if ack.TargetCount != 1 {
		t.Fatalf("expected exactly 1 accepted target (the gateway rejected), got %d", ack.TargetCount)
	}
	found := false
	for _, f := range ack.ResolutionFailures {
		if f == "192.168.1.1" {
			found = true
		}
	}
	if !found {
		t.Fatalf("expected the gateway's IP in ResolutionFailures, got %v", ack.ResolutionFailures)
	}
}

// TestHandleReplaceTargets_RejectsSelfAndBroadcast covers the other two
// checks achievable without a wire-protocol change (self and subnet
// broadcast -- see HandleReplaceTargets's own comment on why bypass_v4
// isn't checked here yet).
func TestHandleReplaceTargets_RejectsSelfAndBroadcast(t *testing.T) {
	h := newTestHandler(t)
	reply := h.HandleReplaceTargets(ipc.ReplaceTargets{
		V: ipc.ProtocolVersion, Op: "replace_targets", Generation: 1,
		Gateway: ipc.Target{IP: "192.168.1.1", MAC: "aa:bb:cc:dd:ee:01"},
		Targets: []ipc.Target{
			{IP: "192.168.1.50", MAC: "aa:bb:cc:dd:ee:50"},  // this worker's own IP
			{IP: "192.168.1.255", MAC: "aa:bb:cc:dd:ee:ff"}, // the /24's broadcast address
			{IP: "192.168.1.21", MAC: "aa:bb:cc:dd:ee:22"},  // a normal target
		},
	})
	ack, ok := reply[0].(ipc.GenerationApplied)
	if !ok {
		t.Fatalf("expected a GenerationApplied reply, got %T", reply[0])
	}
	if ack.TargetCount != 1 {
		t.Fatalf("expected exactly 1 accepted target (self and broadcast rejected), got %d", ack.TargetCount)
	}
}

// TestHandleReplaceTargets_AcceptsOrdinaryTargets is the negative case:
// confirm the new validation step doesn't reject anything it shouldn't.
func TestHandleReplaceTargets_AcceptsOrdinaryTargets(t *testing.T) {
	h := newTestHandler(t)
	reply := h.HandleReplaceTargets(ipc.ReplaceTargets{
		V: ipc.ProtocolVersion, Op: "replace_targets", Generation: 1,
		Gateway: ipc.Target{IP: "192.168.1.1", MAC: "aa:bb:cc:dd:ee:01"},
		Targets: []ipc.Target{
			{IP: "192.168.1.21", MAC: "aa:bb:cc:dd:ee:22"},
			{IP: "192.168.1.22", MAC: "aa:bb:cc:dd:ee:23"},
		},
	})
	ack, ok := reply[0].(ipc.GenerationApplied)
	if !ok {
		t.Fatalf("expected a GenerationApplied reply, got %T", reply[0])
	}
	if ack.TargetCount != 2 {
		t.Fatalf("expected both ordinary targets accepted, got %d", ack.TargetCount)
	}
	if len(ack.ResolutionFailures) != 0 {
		t.Fatalf("expected no failures for ordinary targets, got %v", ack.ResolutionFailures)
	}
}

// TestHandleReplaceTargets_RejectsTheGenerationOnGatewayResolveFailure
// confirms that when safety.go's ResolveGateway (a genuine ARP
// exchange verifying the gateway's real MAC, never satisfied from a
// cache) fails to resolve -- e.g. the real gateway not answering ARP
// -- the whole generation fails closed rather than proceeding with the
// unverified wire-supplied gateway MAC.
func TestHandleReplaceTargets_RejectsTheGenerationOnGatewayResolveFailure(t *testing.T) {
	h := newTestHandlerWithSender(t, fakeSender{resolveErr: errResolveTimedOut})
	reply := h.HandleReplaceTargets(ipc.ReplaceTargets{
		V: ipc.ProtocolVersion, Op: "replace_targets", Generation: 1,
		Gateway: ipc.Target{IP: "192.168.1.1", MAC: "aa:bb:cc:dd:ee:01"},
		Targets: []ipc.Target{
			{IP: "192.168.1.21", MAC: "aa:bb:cc:dd:ee:22"},
			{IP: "192.168.1.22", MAC: "aa:bb:cc:dd:ee:23"},
		},
	})
	assertGenerationRejected(t, reply, "gateway_unverified")
}

// assertGenerationRejected checks a rejection is a fault, not a
// generation_applied: the controller must not record a rejected
// generation as applied, or it never re-sends it (internal #36).
func assertGenerationRejected(t *testing.T, reply []any, reason string) {
	t.Helper()
	if len(reply) != 1 {
		t.Fatalf("expected exactly one reply, got %d", len(reply))
	}
	f, ok := reply[0].(ipc.Fault)
	if !ok {
		t.Fatalf("expected a Fault reply for a rejected generation, got %T", reply[0])
	}
	if f.Op != "fault" || f.Reason != reason || f.Action != "generation_rejected" {
		t.Fatalf("unexpected fault %+v, want reason=%q action=generation_rejected", f, reason)
	}
}

// TestHandleReplaceTargets_RejectsTheGenerationOnGatewayMACMismatch is
// the sibling case: the ARP exchange succeeds, but resolves to a
// DIFFERENT MAC than the controller sent over the wire -- exactly the
// scenario ResolveGateway's own doc comment warns about (a
// controller-side bug, or a rogue ARP-spoofer having poisoned whatever
// fed the controller). Must also fail closed, not trust either value.
func TestHandleReplaceTargets_RejectsTheGenerationOnGatewayMACMismatch(t *testing.T) {
	wrongMAC := net.HardwareAddr{0xaa, 0xbb, 0xcc, 0xdd, 0xee, 0xff} // NOT aa:bb:cc:dd:ee:01
	h := newTestHandlerWithSender(t, fakeSender{resolveMAC: wrongMAC})
	reply := h.HandleReplaceTargets(ipc.ReplaceTargets{
		V: ipc.ProtocolVersion, Op: "replace_targets", Generation: 1,
		Gateway: ipc.Target{IP: "192.168.1.1", MAC: "aa:bb:cc:dd:ee:01"},
		Targets: []ipc.Target{
			{IP: "192.168.1.21", MAC: "aa:bb:cc:dd:ee:22"},
		},
	})
	assertGenerationRejected(t, reply, "gateway_changed")
}

// TestHandleReplaceTargets_RejectsAMalformedGatewayWithAFault covers the
// third rejection exit: a gateway field that doesn't parse must fail the
// generation closed with a fault too (internal #36), before any ARP exchange.
func TestHandleReplaceTargets_RejectsAMalformedGatewayWithAFault(t *testing.T) {
	h := newTestHandler(t)
	reply := h.HandleReplaceTargets(ipc.ReplaceTargets{
		V: ipc.ProtocolVersion, Op: "replace_targets", Generation: 1,
		Gateway: ipc.Target{IP: "not-an-ip", MAC: "aa:bb:cc:dd:ee:01"},
		Targets: []ipc.Target{{IP: "192.168.1.21", MAC: "aa:bb:cc:dd:ee:22"}},
	})
	assertGenerationRejected(t, reply, "gateway_malformed")
}

// TestHandleHeartbeat_ReportsWhoAskedForTheGateway: once, and not at all
// when nobody did.
func TestHandleHeartbeat_ReportsWhoAskedForTheGateway(t *testing.T) {
	h := newTestHandler(t)
	h.HandleReplaceTargets(ipc.ReplaceTargets{
		V: ipc.ProtocolVersion, Op: "replace_targets", Generation: 1,
		Gateway: ipc.Target{IP: "192.168.1.1", MAC: testGatewayMAC.String()},
	})
	t.Cleanup(h.worker.Shutdown)
	ctx, cancel := context.WithCancel(context.Background())
	t.Cleanup(cancel)
	asks := func(ip string) worker.ARPRequest {
		return worker.ARPRequest{
			TargetIP: net.ParseIP("192.168.1.1"), RequesterIP: net.ParseIP(ip),
			RequesterMAC: net.HardwareAddr{0xaa, 0xbb, 0xcc, 0xdd, 0xee, 0x90}, Broadcast: true,
		}
	}
	h.worker.RunResponder(ctx, &requestList{
		cancel: cancel, reqs: []worker.ARPRequest{asks("192.168.1.90"), asks("203.0.113.9")},
	})

	first := h.HandleHeartbeat(ipc.Heartbeat{Sequence: 1})[0].(ipc.HeartbeatAck).UnknownRequesters
	if len(first) != 1 || first[0] != (ipc.Target{IP: "192.168.1.90", MAC: "aa:bb:cc:dd:ee:90"}) {
		t.Errorf("reported %v, want only the device on this network", first)
	}
	if again := h.HandleHeartbeat(ipc.Heartbeat{Sequence: 2})[0].(ipc.HeartbeatAck).UnknownRequesters; len(again) != 0 {
		t.Errorf("reported again: %v", again)
	}
}

// requestList is an ARP listener that hears each request once, then ends the responder.
type requestList struct {
	reqs   []worker.ARPRequest
	cancel context.CancelFunc
}

func (l *requestList) ReadRequest() (worker.ARPRequest, error) {
	if len(l.reqs) == 0 {
		l.cancel()
		return worker.ARPRequest{}, errors.New("no more requests")
	}
	next := l.reqs[0]
	l.reqs = l.reqs[1:]
	return next, nil
}

func (l *requestList) Close() error { return nil }
