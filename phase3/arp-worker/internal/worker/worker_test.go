package worker

import (
	"context"
	"errors"
	"net"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

// fakeSender is a test double for ARPSender that just records every
// Reply call -- it lets the scheduling/switching logic in worker.go be
// verified with no real NIC, no CAP_NET_RAW, and no OS dependency.
type fakeSender struct {
	mu       sync.Mutex
	calls    []replyCall
	replyErr error // if non-nil, every Reply() call fails with this
}

type replyCall struct {
	senderIP  net.IP
	senderMAC net.HardwareAddr
	dstIP     net.IP
	dstMAC    net.HardwareAddr
}

func (f *fakeSender) Reply(senderIP net.IP, senderMAC net.HardwareAddr, dstIP net.IP, dstMAC net.HardwareAddr) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.calls = append(f.calls, replyCall{senderIP, senderMAC, dstIP, dstMAC})
	return f.replyErr
}

func (f *fakeSender) Resolve(ip net.IP) (net.HardwareAddr, error) {
	return mustMAC("02:00:00:00:ff:ff"), nil
}

func (f *fakeSender) Close() error { return nil }

func (f *fakeSender) snapshot() []replyCall {
	f.mu.Lock()
	defer f.mu.Unlock()
	out := make([]replyCall, len(f.calls))
	copy(out, f.calls)
	return out
}

func (f *fakeSender) reset() {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.calls = nil
}

func mustMAC(s string) net.HardwareAddr {
	m, err := net.ParseMAC(s)
	if err != nil {
		panic(err)
	}
	return m
}

// fakeListener is a test double for ARPRequestListener: ReadRequest
// blocks on a channel until a test feeds it a request (via inject) or
// Close is called, exactly like the real raw-socket adapter blocking
// until a frame arrives or the socket is closed -- see
// ARPRequestListener's own doc comment for why RunResponder depends on
// Close being able to unblock it.
type fakeListener struct {
	reqs   chan ARPRequest
	closed chan struct{}
}

func newFakeListener() *fakeListener {
	return &fakeListener{reqs: make(chan ARPRequest), closed: make(chan struct{})}
}

func (f *fakeListener) inject(req ARPRequest) { f.reqs <- req }

func (f *fakeListener) ReadRequest() (ARPRequest, error) {
	select {
	case req := <-f.reqs:
		return req, nil
	case <-f.closed:
		return ARPRequest{}, errors.New("fake listener closed")
	}
}

func (f *fakeListener) Close() error {
	close(f.closed)
	return nil
}

// TestRunResponder_AnswersRequestForPoisonedTarget confirms a target
// device's own "who-has the gateway" probe gets an immediate reply
// (senderMAC = the worker's own MAC, addressed back to that device)
// rather than being silently dropped -- the exact gap the internal development log's
// 2026-09-26 entry describes (a client's unicast probes going
// unanswered until it falls back to a broadcast the real gateway
// answers, un-poisoning it).
func TestRunResponder_AnswersRequestForPoisonedTarget(t *testing.T) {
	fs := &fakeSender{}
	selfMAC := mustMAC("02:00:00:00:00:01")
	w := New(fs, selfMAC, Config{Interval: time.Hour, CorrectiveRepeats: 1, CorrectiveSpacing: time.Millisecond})

	gw := Target{IP: net.ParseIP("192.168.1.1"), MAC: mustMAC("02:00:00:00:00:02")}
	victim := Target{IP: net.ParseIP("192.168.1.21"), MAC: mustMAC("02:00:00:00:00:03")}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	w.ApplyGeneration(ctx, Generation{ID: 1, Gateway: gw, Targets: []Target{victim}})
	defer w.Shutdown()

	fl := newFakeListener()
	go w.RunResponder(ctx, fl)

	fl.inject(ARPRequest{TargetIP: gw.IP, RequesterIP: victim.IP, RequesterMAC: victim.MAC})

	deadline := time.After(2 * time.Second)
	for {
		for _, c := range fs.snapshot() {
			if c.senderIP.Equal(gw.IP) && c.senderMAC.String() == selfMAC.String() &&
				c.dstIP.Equal(victim.IP) && c.dstMAC.String() == victim.MAC.String() {
				return // found the expected reply
			}
		}
		select {
		case <-deadline:
			t.Fatal("expected an immediate reply to the poisoned target's who-has-gateway request, got none")
		case <-time.After(time.Millisecond):
		}
	}
}

// TestRunResponder_IgnoresRequestFromOutOfScopeDevice confirms
// RunResponder never answers a who-has-the-gateway request from a
// device that isn't one of the current generation's targets -- see
// matchActiveGeneration's own doc comment on why this must stay as
// narrow as ValidateTargets, not a general-purpose ARP responder.
func TestRunResponder_IgnoresRequestFromOutOfScopeDevice(t *testing.T) {
	fs := &fakeSender{}
	selfMAC := mustMAC("02:00:00:00:00:01")
	w := New(fs, selfMAC, Config{Interval: time.Hour, CorrectiveRepeats: 1, CorrectiveSpacing: time.Millisecond})

	gw := Target{IP: net.ParseIP("192.168.1.1"), MAC: mustMAC("02:00:00:00:00:02")}
	victim := Target{IP: net.ParseIP("192.168.1.21"), MAC: mustMAC("02:00:00:00:00:03")}
	bystander := Target{IP: net.ParseIP("192.168.1.99"), MAC: mustMAC("02:00:00:00:00:09")}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	w.ApplyGeneration(ctx, Generation{ID: 1, Gateway: gw, Targets: []Target{victim}})
	defer w.Shutdown()
	fs.reset()

	fl := newFakeListener()
	go w.RunResponder(ctx, fl)

	fl.inject(ARPRequest{TargetIP: gw.IP, RequesterIP: bystander.IP, RequesterMAC: bystander.MAC})
	time.Sleep(20 * time.Millisecond)

	for _, c := range fs.snapshot() {
		if c.dstIP.Equal(bystander.IP) {
			t.Errorf("answered a who-has-gateway request from an out-of-scope device: %+v", c)
		}
	}
}

// TestRunResponder_FullDuplexAnswersGatewayQuery covers the reverse
// direction: in full-duplex mode, the gateway itself asking who-has a
// poisoned target must also get an immediate reply.
func TestRunResponder_FullDuplexAnswersGatewayQuery(t *testing.T) {
	fs := &fakeSender{}
	selfMAC := mustMAC("02:00:00:00:00:01")
	w := New(fs, selfMAC, Config{Interval: time.Hour, CorrectiveRepeats: 1, CorrectiveSpacing: time.Millisecond})

	gw := Target{IP: net.ParseIP("192.168.1.1"), MAC: mustMAC("02:00:00:00:00:02")}
	victim := Target{IP: net.ParseIP("192.168.1.21"), MAC: mustMAC("02:00:00:00:00:03")}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	w.ApplyGeneration(ctx, Generation{ID: 1, Gateway: gw, Targets: []Target{victim}, FullDuplex: true})
	defer w.Shutdown()

	fl := newFakeListener()
	go w.RunResponder(ctx, fl)

	fl.inject(ARPRequest{TargetIP: victim.IP, RequesterIP: gw.IP, RequesterMAC: gw.MAC})

	deadline := time.After(2 * time.Second)
	for {
		for _, c := range fs.snapshot() {
			if c.senderIP.Equal(victim.IP) && c.senderMAC.String() == selfMAC.String() &&
				c.dstIP.Equal(gw.IP) && c.dstMAC.String() == gw.MAC.String() {
				return
			}
		}
		select {
		case <-deadline:
			t.Fatal("expected an immediate reply to the gateway's full-duplex who-has-target request, got none")
		case <-time.After(time.Millisecond):
		}
	}
}

// TestRunResponder_IgnoresEverythingWithNoActiveGeneration confirms
// this worker never answers ARP requests when it isn't actively
// poisoning anyone -- answering here would mean lying about a
// relationship no one ever asked this worker to poison.
func TestRunResponder_IgnoresEverythingWithNoActiveGeneration(t *testing.T) {
	fs := &fakeSender{}
	selfMAC := mustMAC("02:00:00:00:00:01")
	w := New(fs, selfMAC, Config{Interval: time.Hour, CorrectiveRepeats: 1, CorrectiveSpacing: time.Millisecond})

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	fl := newFakeListener()
	go w.RunResponder(ctx, fl)

	fl.inject(ARPRequest{
		TargetIP:     net.ParseIP("192.168.1.1"),
		RequesterIP:  net.ParseIP("192.168.1.21"),
		RequesterMAC: mustMAC("02:00:00:00:00:03"),
	})
	time.Sleep(20 * time.Millisecond)

	if len(fs.snapshot()) != 0 {
		t.Errorf("expected no replies with no active generation, got %+v", fs.snapshot())
	}
}

// TestRunResponder_StopsOnContextCancel confirms cancelling ctx
// actually unblocks the responder's ReadRequest loop (via
// listener.Close) rather than leaking the goroutine forever.
func TestRunResponder_StopsOnContextCancel(t *testing.T) {
	fs := &fakeSender{}
	selfMAC := mustMAC("02:00:00:00:00:01")
	w := New(fs, selfMAC, DefaultConfig())

	ctx, cancel := context.WithCancel(context.Background())
	fl := newFakeListener()

	done := make(chan struct{})
	go func() {
		w.RunResponder(ctx, fl)
		close(done)
	}()

	cancel()
	select {
	case <-done:
	case <-time.After(2 * time.Second):
		t.Fatal("RunResponder did not return after ctx was cancelled")
	}
}

func TestApplyGeneration_PoisonsWithOwnMAC(t *testing.T) {
	fs := &fakeSender{}
	selfMAC := mustMAC("02:00:00:00:00:01")
	w := New(fs, selfMAC, Config{Interval: 10 * time.Millisecond, CorrectiveRepeats: 1, CorrectiveSpacing: time.Millisecond})

	gw := Target{IP: net.ParseIP("192.168.1.1"), MAC: mustMAC("02:00:00:00:00:02")}
	victim := Target{IP: net.ParseIP("192.168.1.21"), MAC: mustMAC("02:00:00:00:00:03")}
	gen := Generation{ID: 1, Gateway: gw, Targets: []Target{victim}, FullDuplex: true}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	w.ApplyGeneration(ctx, gen)
	time.Sleep(35 * time.Millisecond) // a few ticks

	calls := fs.snapshot()
	if len(calls) == 0 {
		t.Fatal("expected at least one poisoning ARP reply, got none")
	}
	for _, c := range calls {
		if c.senderMAC.String() != selfMAC.String() {
			t.Errorf("poisoning reply sender MAC = %s, want the worker's own MAC %s (never a real owner's during poisoning)", c.senderMAC, selfMAC)
		}
	}

	w.Shutdown()
	after := fs.snapshot()
	if len(after) <= len(calls) {
		t.Fatal("expected Shutdown to send at least one corrective ARP")
	}
	last := after[len(after)-1]
	if last.senderMAC.String() != gw.MAC.String() && last.senderMAC.String() != victim.MAC.String() {
		t.Errorf("corrective reply sender MAC = %s, want a real owner MAC (gateway %s or victim %s)", last.senderMAC, gw.MAC, victim.MAC)
	}
}

func TestApplyGeneration_OverlappingTargetStaysUninterrupted(t *testing.T) {
	fs := &fakeSender{}
	selfMAC := mustMAC("02:00:00:00:00:01")
	w := New(fs, selfMAC, Config{Interval: 5 * time.Millisecond, CorrectiveRepeats: 1, CorrectiveSpacing: time.Millisecond})

	gw := Target{IP: net.ParseIP("192.168.1.1"), MAC: mustMAC("02:00:00:00:00:02")}
	stays := Target{IP: net.ParseIP("192.168.1.21"), MAC: mustMAC("02:00:00:00:00:03")}
	leaves := Target{IP: net.ParseIP("192.168.1.22"), MAC: mustMAC("02:00:00:00:00:04")}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	w.ApplyGeneration(ctx, Generation{ID: 1, Gateway: gw, Targets: []Target{stays, leaves}})
	time.Sleep(20 * time.Millisecond)
	fs.reset() // scope the following assertions to just the generation switch

	w.ApplyGeneration(ctx, Generation{ID: 2, Gateway: gw, Targets: []Target{stays}})
	time.Sleep(20 * time.Millisecond)

	for _, c := range fs.snapshot() {
		if c.dstIP.Equal(stays.IP) && c.senderMAC.String() != selfMAC.String() {
			t.Errorf("target present in both generations received a non-poisoning reply during the switch: %+v -- this is exactly the race restorationSet() exists to prevent", c)
		}
	}

	w.Shutdown()
}

func TestApplyGeneration_LeavingTargetGetsCorrective(t *testing.T) {
	fs := &fakeSender{}
	selfMAC := mustMAC("02:00:00:00:00:01")
	w := New(fs, selfMAC, Config{Interval: 5 * time.Millisecond, CorrectiveRepeats: 1, CorrectiveSpacing: time.Millisecond})

	gw := Target{IP: net.ParseIP("192.168.1.1"), MAC: mustMAC("02:00:00:00:00:02")}
	leaves := Target{IP: net.ParseIP("192.168.1.22"), MAC: mustMAC("02:00:00:00:00:04")}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	w.ApplyGeneration(ctx, Generation{ID: 1, Gateway: gw, Targets: []Target{leaves}})
	time.Sleep(20 * time.Millisecond)
	fs.reset()

	// New generation drops "leaves" entirely.
	w.ApplyGeneration(ctx, Generation{ID: 2, Gateway: gw, Targets: nil})
	time.Sleep(10 * time.Millisecond)

	found := false
	for _, c := range fs.snapshot() {
		if c.dstIP.Equal(leaves.IP) && c.senderMAC.String() == gw.MAC.String() {
			found = true
		}
	}
	if !found {
		t.Error("expected a corrective (real gateway MAC) reply sent to the target that left scope, got none")
	}

	w.Shutdown()
}

// TestApplyGeneration_DeviceChangingAddressIsNotToldTheRealGateway: a
// device whose address changed stays intercepted. The real gateway MAC
// would let it past every filter until the next poisoning tick. The
// gateway is still told where the old address really is.
func TestApplyGeneration_DeviceChangingAddressIsNotToldTheRealGateway(t *testing.T) {
	fs := &fakeSender{}
	selfMAC := mustMAC("02:00:00:00:00:01")
	w := New(fs, selfMAC, Config{Interval: time.Hour, CorrectiveRepeats: 1, CorrectiveSpacing: time.Millisecond})

	gw := Target{IP: net.ParseIP("192.168.1.1"), MAC: mustMAC("02:00:00:00:00:02")}
	deviceMAC := mustMAC("02:00:00:00:00:04")
	oldAddress := Target{IP: net.ParseIP("192.168.1.22"), MAC: deviceMAC}
	newAddress := Target{IP: net.ParseIP("192.168.1.23"), MAC: deviceMAC}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	w.ApplyGeneration(ctx, Generation{ID: 1, Gateway: gw, Targets: []Target{oldAddress}, FullDuplex: true})
	fs.reset()

	w.ApplyGeneration(ctx, Generation{ID: 2, Gateway: gw, Targets: []Target{newAddress}, FullDuplex: true})

	gatewayToldOldAddress := false
	for _, c := range fs.snapshot() {
		if c.senderIP.Equal(gw.IP) && c.senderMAC.String() == gw.MAC.String() {
			t.Errorf("the device was told the gateway's real MAC: %+v", c)
		}
		if c.senderIP.Equal(oldAddress.IP) && c.senderMAC.String() == deviceMAC.String() && c.dstIP.Equal(gw.IP) {
			gatewayToldOldAddress = true
		}
	}
	if !gatewayToldOldAddress {
		t.Error("expected the gateway to be told the old address's real MAC")
	}

	w.Shutdown()
}

// TestApplyGeneration_ReportsSendFailuresViaOnSendError confirms that
// when every ARPSender.Reply() call fails, Config.OnSendError is
// called rather than the failure being silently swallowed -- it's the
// mechanism a caller (cmd/pp-arp-worker/main.go) uses to surface this.
func TestApplyGeneration_ReportsSendFailuresViaOnSendError(t *testing.T) {
	fs := &fakeSender{replyErr: errors.New("simulated: operation not permitted")}
	selfMAC := mustMAC("02:00:00:00:00:01")

	var errCount int64
	cfg := Config{Interval: 5 * time.Millisecond, CorrectiveRepeats: 1, CorrectiveSpacing: time.Millisecond}
	cfg.OnSendError = func(err error) {
		atomic.AddInt64(&errCount, 1)
	}
	w := New(fs, selfMAC, cfg)

	gw := Target{IP: net.ParseIP("192.168.1.1"), MAC: mustMAC("02:00:00:00:00:02")}
	target := Target{IP: net.ParseIP("192.168.1.22"), MAC: mustMAC("02:00:00:00:00:04")}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	w.ApplyGeneration(ctx, Generation{ID: 1, Gateway: gw, Targets: []Target{target}})
	time.Sleep(20 * time.Millisecond)
	w.Shutdown()

	if atomic.LoadInt64(&errCount) == 0 {
		t.Error("expected OnSendError to have been called at least once for a sender that always fails")
	}
	// The generation must keep running through send failures -- the
	// fake sender still recorded every attempted call even though each
	// one "failed."
	if len(fs.snapshot()) == 0 {
		t.Error("expected the poisoning loop to keep attempting sends despite failures, not stop after the first")
	}
}

// TestApplyGeneration_NilOnSendErrorIsSafe guards the zero-value case --
// Config{} with OnSendError left nil must not panic on a send failure.
func TestApplyGeneration_NilOnSendErrorIsSafe(t *testing.T) {
	fs := &fakeSender{replyErr: errors.New("simulated failure")}
	selfMAC := mustMAC("02:00:00:00:00:01")
	w := New(fs, selfMAC, Config{Interval: 5 * time.Millisecond, CorrectiveRepeats: 1, CorrectiveSpacing: time.Millisecond})

	gw := Target{IP: net.ParseIP("192.168.1.1"), MAC: mustMAC("02:00:00:00:00:02")}
	target := Target{IP: net.ParseIP("192.168.1.22"), MAC: mustMAC("02:00:00:00:00:04")}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	w.ApplyGeneration(ctx, Generation{ID: 1, Gateway: gw, Targets: []Target{target}})
	time.Sleep(15 * time.Millisecond)
	w.Shutdown() // must not panic
}

// TestConsecutiveSendFailures_IncrementsOnFailure confirms
// ConsecutiveSendFailures increments when sends fail, since it's what
// heartbeat_ack reports to let the controller detect a sustained run
// of failures (otherwise invisible past a local log line via
// OnSendError).
func TestConsecutiveSendFailures_IncrementsOnFailure(t *testing.T) {
	fs := &fakeSender{replyErr: errors.New("simulated: network is down")}
	selfMAC := mustMAC("02:00:00:00:00:01")
	cfg := Config{Interval: 5 * time.Millisecond, CorrectiveRepeats: 1, CorrectiveSpacing: time.Millisecond}
	w := New(fs, selfMAC, cfg)

	gw := Target{IP: net.ParseIP("192.168.1.1"), MAC: mustMAC("02:00:00:00:00:02")}
	target := Target{IP: net.ParseIP("192.168.1.22"), MAC: mustMAC("02:00:00:00:00:04")}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	if got := w.ConsecutiveSendFailures(); got != 0 {
		t.Fatalf("expected 0 before any sends, got %d", got)
	}

	w.ApplyGeneration(ctx, Generation{ID: 1, Gateway: gw, Targets: []Target{target}})
	time.Sleep(20 * time.Millisecond)
	w.Shutdown()

	if got := w.ConsecutiveSendFailures(); got == 0 {
		t.Error("expected ConsecutiveSendFailures to be nonzero after a sender that always fails")
	}
}

// TestConsecutiveSendFailures_ResetsToZeroOnSuccess guards the reset
// half of the same behavior -- a transient failure that later recovers
// (the realistic case: the bound interface comes back up) must not
// leave a stale nonzero count that permanently looks unhealthy.
func TestConsecutiveSendFailures_ResetsToZeroOnSuccess(t *testing.T) {
	fs := &fakeSender{replyErr: errors.New("simulated: network is down")}
	selfMAC := mustMAC("02:00:00:00:00:01")
	cfg := Config{Interval: 5 * time.Millisecond, CorrectiveRepeats: 1, CorrectiveSpacing: time.Millisecond}
	w := New(fs, selfMAC, cfg)

	gw := Target{IP: net.ParseIP("192.168.1.1"), MAC: mustMAC("02:00:00:00:00:02")}
	target := Target{IP: net.ParseIP("192.168.1.22"), MAC: mustMAC("02:00:00:00:00:04")}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	w.ApplyGeneration(ctx, Generation{ID: 1, Gateway: gw, Targets: []Target{target}})
	time.Sleep(20 * time.Millisecond)

	if got := w.ConsecutiveSendFailures(); got == 0 {
		t.Fatal("expected a nonzero failure count before the sender recovers")
	}

	fs.mu.Lock()
	fs.replyErr = nil // "the interface comes back up"
	fs.mu.Unlock()
	time.Sleep(20 * time.Millisecond)
	w.Shutdown()

	if got := w.ConsecutiveSendFailures(); got != 0 {
		t.Errorf("expected ConsecutiveSendFailures to reset to 0 after a successful send, got %d", got)
	}
}

// blockingSender lets a test hold the corrective pass open: every
// Reply() call after arm() blocks until release is closed.
type blockingSender struct {
	fakeSender
	armed   atomic.Bool
	entered chan struct{}
	release chan struct{}
	once    sync.Once
}

func (b *blockingSender) Reply(senderIP net.IP, senderMAC net.HardwareAddr, dstIP net.IP, dstMAC net.HardwareAddr) error {
	if b.armed.Load() {
		b.once.Do(func() { close(b.entered) })
		<-b.release
	}
	return b.fakeSender.Reply(senderIP, senderMAC, dstIP, dstMAC)
}

// TestShutdown_SecondCallWaitsForInFlightCorrectivePass: SIGTERM's
// Shutdown arriving while an IPC shutdown's corrective pass is still
// sending must not return (and let the process exit) until that pass
// is done (internal #90).
func TestShutdown_SecondCallWaitsForInFlightCorrectivePass(t *testing.T) {
	bs := &blockingSender{entered: make(chan struct{}), release: make(chan struct{})}
	// An hour-long Interval means no poisoning tick ever fires, so the
	// only Reply() calls are the corrective pass's own.
	w := New(bs, mustMAC("02:00:00:00:00:01"), Config{Interval: time.Hour, CorrectiveRepeats: 2, CorrectiveSpacing: time.Millisecond})
	gw := Target{IP: net.ParseIP("192.168.1.1"), MAC: mustMAC("02:00:00:00:00:02")}
	target := Target{IP: net.ParseIP("192.168.1.20"), MAC: mustMAC("02:00:00:00:00:03")}
	w.ApplyGeneration(context.Background(), Generation{ID: 1, Gateway: gw, Targets: []Target{target}})

	bs.armed.Store(true)
	firstDone := make(chan struct{})
	go func() { w.Shutdown(); close(firstDone) }()
	<-bs.entered // the first Shutdown is now inside its corrective pass

	secondDone := make(chan struct{})
	go func() { w.Shutdown(); close(secondDone) }()
	select {
	case <-secondDone:
		t.Fatal("second Shutdown returned while the first corrective pass was still being sent")
	case <-time.After(30 * time.Millisecond):
	}

	close(bs.release)
	<-firstDone
	select {
	case <-secondDone:
	case <-time.After(time.Second):
		t.Fatal("second Shutdown never returned after the corrective pass finished")
	}
}

// TestRunResponder_IgnoresForgedRequesterMAC: a request naming a
// target's IP but another MAC (say, an excluded laptop's) must not be
// answered -- otherwise the lie goes to whichever MAC the forger names
// (internal #95).
func TestRunResponder_IgnoresForgedRequesterMAC(t *testing.T) {
	fs := &fakeSender{}
	w := New(fs, mustMAC("02:00:00:00:00:01"), Config{Interval: time.Hour, CorrectiveRepeats: 1, CorrectiveSpacing: time.Millisecond})
	gw := Target{IP: net.ParseIP("192.168.1.1"), MAC: mustMAC("02:00:00:00:00:02")}
	victim := Target{IP: net.ParseIP("192.168.1.21"), MAC: mustMAC("02:00:00:00:00:03")}
	excluded := mustMAC("02:00:00:00:00:99")

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	w.ApplyGeneration(ctx, Generation{ID: 1, Gateway: gw, Targets: []Target{victim}, FullDuplex: true})
	defer w.Shutdown()

	fl := newFakeListener()
	go w.RunResponder(ctx, fl)
	fl.inject(ARPRequest{TargetIP: gw.IP, RequesterIP: victim.IP, RequesterMAC: excluded})
	fl.inject(ARPRequest{TargetIP: victim.IP, RequesterIP: gw.IP, RequesterMAC: excluded})
	time.Sleep(50 * time.Millisecond)

	if calls := fs.snapshot(); len(calls) != 0 {
		t.Fatalf("expected no reply to forged requests, got %+v", calls)
	}
}

// flakyListener fails its first n reads, then serves injected requests.
type flakyListener struct {
	*fakeListener
	failures atomic.Int32
}

func (f *flakyListener) ReadRequest() (ARPRequest, error) {
	if f.failures.Add(-1) >= 0 {
		return ARPRequest{}, errors.New("recvfrom: network is down")
	}
	return f.fakeListener.ReadRequest()
}

// TestRunResponder_KeepsAnsweringAfterReadErrors: an interface bounce
// or an unparseable frame must not end the responder for good (internal #58).
func TestRunResponder_KeepsAnsweringAfterReadErrors(t *testing.T) {
	fs := &fakeSender{}
	var reported atomic.Int32
	w := New(fs, mustMAC("02:00:00:00:00:01"), Config{
		Interval: time.Hour, CorrectiveRepeats: 1, CorrectiveSpacing: time.Millisecond,
		OnResponderError: func(error) { reported.Add(1) },
	})
	gw := Target{IP: net.ParseIP("192.168.1.1"), MAC: mustMAC("02:00:00:00:00:02")}
	victim := Target{IP: net.ParseIP("192.168.1.21"), MAC: mustMAC("02:00:00:00:00:03")}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	w.ApplyGeneration(ctx, Generation{ID: 1, Gateway: gw, Targets: []Target{victim}})
	defer w.Shutdown()

	fl := &flakyListener{fakeListener: newFakeListener()}
	fl.failures.Store(3)
	go w.RunResponder(ctx, fl)

	// In a goroutine: if the responder has quit, nothing reads the
	// unbuffered channel and the test must fail, not hang.
	go fl.inject(ARPRequest{TargetIP: gw.IP, RequesterIP: victim.IP, RequesterMAC: victim.MAC})
	deadline := time.After(2 * time.Second)
	for len(fs.snapshot()) == 0 {
		select {
		case <-deadline:
			t.Fatal("responder stopped answering after read errors")
		case <-time.After(time.Millisecond):
		}
	}
	if got := reported.Load(); got != 3 {
		t.Errorf("OnResponderError called %d times, want 3", got)
	}
}

// An absent device's address must not be claimed to the gateway, or the
// gateway's DHCP server (which ARP-probes a candidate address before
// leasing it) sees an "owner" and hands the returning device a different
// address (captured 2026-10-09: replies within 0.1 ms to probes for
// addresses of devices that were not on the network).
func TestRunResponder_StaysSilentForAbsentTargetInFullDuplex(t *testing.T) {
	fs := &fakeSender{}
	selfMAC := mustMAC("02:00:00:00:00:01")
	w := New(fs, selfMAC, Config{Interval: time.Hour, CorrectiveRepeats: 1, CorrectiveSpacing: time.Millisecond})

	gw := Target{IP: net.ParseIP("192.168.1.1"), MAC: mustMAC("02:00:00:00:00:02")}
	absent := Target{IP: net.ParseIP("192.168.1.21"), MAC: mustMAC("02:00:00:00:00:03"), Absent: true}
	present := Target{IP: net.ParseIP("192.168.1.22"), MAC: mustMAC("02:00:00:00:00:04")}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	w.ApplyGeneration(ctx, Generation{ID: 1, Gateway: gw, Targets: []Target{absent, present}, FullDuplex: true})
	defer w.Shutdown()

	fl := newFakeListener()
	go w.RunResponder(ctx, fl)

	fl.inject(ARPRequest{TargetIP: absent.IP, RequesterIP: gw.IP, RequesterMAC: gw.MAC})
	fl.inject(ARPRequest{TargetIP: present.IP, RequesterIP: gw.IP, RequesterMAC: gw.MAC})

	// The present target's answer arrives after the absent one was read, so
	// once it is seen the absent request has certainly been processed.
	deadline := time.After(2 * time.Second)
	for answered := false; !answered; {
		for _, c := range fs.snapshot() {
			if c.senderIP.Equal(present.IP) && c.dstIP.Equal(gw.IP) {
				answered = true
			}
		}
		select {
		case <-deadline:
			t.Fatal("the present target's who-has from the gateway was not answered")
		case <-time.After(time.Millisecond):
		}
	}
	for _, c := range fs.snapshot() {
		if c.senderIP.Equal(absent.IP) && c.dstIP.Equal(gw.IP) {
			t.Errorf("claimed an absent device's address to the gateway: %+v", c)
		}
	}
}

// The other direction is unchanged for an absent device: it is still told
// the gateway is at this worker, so it is intercepted from its first packet
// when it wakes; only the gateway-facing claim is withheld.
func TestPoisoningLoop_AbsentTargetStillToldGatewayButGatewayNotToldTarget(t *testing.T) {
	fs := &fakeSender{}
	selfMAC := mustMAC("02:00:00:00:00:01")
	w := New(fs, selfMAC, Config{Interval: 10 * time.Millisecond, CorrectiveRepeats: 1, CorrectiveSpacing: time.Millisecond})

	gw := Target{IP: net.ParseIP("192.168.1.1"), MAC: mustMAC("02:00:00:00:00:02")}
	absent := Target{IP: net.ParseIP("192.168.1.21"), MAC: mustMAC("02:00:00:00:00:03"), Absent: true}
	present := Target{IP: net.ParseIP("192.168.1.22"), MAC: mustMAC("02:00:00:00:00:04")}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	w.ApplyGeneration(ctx, Generation{ID: 1, Gateway: gw, Targets: []Target{absent, present}, FullDuplex: true})
	time.Sleep(80 * time.Millisecond)
	w.Shutdown()

	var toAbsent, aboutAbsent, aboutPresent int
	for _, c := range fs.snapshot() {
		if c.senderMAC.String() != selfMAC.String() {
			continue // corrective restorations carry the real owners' MACs
		}
		switch {
		case c.senderIP.Equal(gw.IP) && c.dstIP.Equal(absent.IP):
			toAbsent++
		case c.senderIP.Equal(absent.IP) && c.dstIP.Equal(gw.IP):
			aboutAbsent++
		case c.senderIP.Equal(present.IP) && c.dstIP.Equal(gw.IP):
			aboutPresent++
		}
	}
	if toAbsent == 0 {
		t.Error("an absent device must still be told the gateway is at the worker")
	}
	if aboutAbsent != 0 {
		t.Errorf("the gateway was told an absent device's address is at the worker %d times", aboutAbsent)
	}
	if aboutPresent == 0 {
		t.Error("a present device must still be claimed to the gateway in full-duplex mode")
	}
}

// The gateway's BROADCAST who-has is a DHCP server probing a candidate
// address (or a host with no cache entry); answering it made every poisoned
// address look taken. Its UNICAST who-has is the cache refresh of the entry
// pointing at this worker, which must keep being answered. A client's broadcast
// who-has-gateway is its ordinary ARP and must still be answered too.
func TestRunResponder_GatewayBroadcastNotAnsweredButUnicastIs(t *testing.T) {
	fs := &fakeSender{}
	selfMAC := mustMAC("02:00:00:00:00:01")
	w := New(fs, selfMAC, Config{Interval: time.Hour, CorrectiveRepeats: 1, CorrectiveSpacing: time.Millisecond})

	gw := Target{IP: net.ParseIP("192.168.1.1"), MAC: mustMAC("02:00:00:00:00:02")}
	probed := Target{IP: net.ParseIP("192.168.1.21"), MAC: mustMAC("02:00:00:00:00:03")}
	other := Target{IP: net.ParseIP("192.168.1.22"), MAC: mustMAC("02:00:00:00:00:04")}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	w.ApplyGeneration(ctx, Generation{ID: 1, Gateway: gw, Targets: []Target{probed, other}, FullDuplex: true})
	defer w.Shutdown()

	fl := newFakeListener()
	go w.RunResponder(ctx, fl)

	fl.inject(ARPRequest{TargetIP: probed.IP, RequesterIP: gw.IP, RequesterMAC: gw.MAC, Broadcast: true}) // DHCP probe
	fl.inject(ARPRequest{TargetIP: other.IP, RequesterIP: gw.IP, RequesterMAC: gw.MAC, Broadcast: false}) // cache refresh
	fl.inject(ARPRequest{TargetIP: gw.IP, RequesterIP: probed.IP, RequesterMAC: probed.MAC, Broadcast: true})

	deadline := time.After(2 * time.Second)
	for done := false; !done; {
		var gotOther, gotClientGateway bool
		for _, c := range fs.snapshot() {
			if c.senderIP.Equal(other.IP) && c.dstIP.Equal(gw.IP) {
				gotOther = true
			}
			if c.senderIP.Equal(gw.IP) && c.dstIP.Equal(probed.IP) {
				gotClientGateway = true
			}
		}
		done = gotOther && gotClientGateway
		select {
		case <-deadline:
			if !done {
				t.Fatalf("unicast cache refresh answered=%v, client broadcast who-has-gateway answered=%v; both must be", gotOther, gotClientGateway)
			}
		case <-time.After(time.Millisecond):
		}
	}
	for _, c := range fs.snapshot() {
		if c.senderIP.Equal(probed.IP) && c.dstIP.Equal(gw.IP) {
			t.Errorf("answered the gateway's broadcast probe for a target's address: %+v", c)
		}
	}
}
