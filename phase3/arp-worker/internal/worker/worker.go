package worker

import (
	"bytes"
	"context"
	"fmt"
	"net"
	"sync"
	"sync/atomic"
	"time"
)

// gatewayResolveTimeout bounds how long ResolveGateway waits for a real
// ARP reply before giving up -- see that method's own comment for why
// this can't just block forever on the IPC dispatch path. 2s matches
// DefaultConfig's own poisoning-tick Interval: a generous ARP
// round-trip budget on a LAN, while still failing a stuck resolve fast
// enough that one unresponsive gateway doesn't wedge every subsequent
// replace_targets call.
const gatewayResolveTimeout = 2 * time.Second

// responderMinBackoff/responderMaxBackoff pace RunResponder's retries
// after a read error: quick enough to be back before the next poisoning
// tick after a one-off error, capped so a socket that keeps failing
// can't spin or flood the log.
const (
	responderMinBackoff = 10 * time.Millisecond
	responderMaxBackoff = 5 * time.Second
)

// Worker runs the poisoning/restoration loop for one interface. It
// holds no controller-facing state at all (that's internal/ipc's job,
// glued together in cmd/pp-arp-worker/main.go) -- callers drive it
// purely through ApplyGeneration and Shutdown.
type Worker struct {
	sender  ARPSender
	selfMAC net.HardwareAddr
	cfg     Config

	mu sync.Mutex
	rg *runningGen // nil if nothing is currently running

	// replyMu is held for reading by RunResponder across deciding on a
	// reply and sending it, and for writing while w.rg is swapped. So
	// once a swap has happened, no reply computed from the old
	// generation can still be on its way out, and a corrective pass
	// sent afterwards can't be overtaken by a stale poisoning reply
	// (internal #90).
	replyMu sync.RWMutex

	// shutdownMu is held for the whole of Shutdown, so a second caller
	// (SIGTERM arriving while an IPC shutdown or lease expiry is still
	// sending its corrective pass) waits for that pass to finish instead
	// of returning at once and letting the process exit mid-pass (internal #90).
	shutdownMu sync.Mutex

	sentCounters sync.Map // ip.String() -> *uint64

	strangers strangerLog

	// consecutiveSendFailures counts ARPSender.Reply() failures since
	// the most recent success, across every target/direction combined
	// -- reset to 0 on any successful send, incremented on any failed
	// one. Reported to the controller in "heartbeat_ack" messages (see
	// ConsecutiveSendFailures below) so a sustained failure (the
	// realistic case: the whole bound interface going down, which
	// fails every send regardless of target) surfaces as real
	// controller-visible health data instead of only a local log line.
	consecutiveSendFailures uint64
}

// runningGen tracks the one active generation's goroutine so
// ApplyGeneration/Shutdown can synchronously wait for it to actually
// stop (via stopped) before deciding what corrective ARPs, if any, to
// send -- see the ApplyGeneration doc comment for why this can't be
// left to the goroutine itself.
type runningGen struct {
	gen     Generation
	cancel  context.CancelFunc
	stopped chan struct{}
}

// New creates a Worker. selfMAC is the worker's own interface hardware
// address -- the MAC every poisoning reply claims ownership under.
func New(sender ARPSender, selfMAC net.HardwareAddr, cfg Config) *Worker {
	return &Worker{sender: sender, selfMAC: selfMAC, cfg: cfg}
}

// ApplyGeneration stops any in-flight generation and starts a new one.
//
// It deliberately does NOT send a blanket corrective pass for
// everything in the old generation: a target present in BOTH the old
// and new generation must stay continuously poisoned. Sending it a
// real-MAC "corrective" ARP here would race against the new
// generation's own poisoning ticks -- whichever finishes last wins,
// which could leave a still-in-scope device un-poisoned. Instead only
// targets that are leaving scope entirely (present in old, absent from
// new) get a corrective pass, computed by restorationSet.
func (w *Worker) ApplyGeneration(ctx context.Context, gen Generation) {
	genCtx, cancel := context.WithCancel(ctx)
	stopped := make(chan struct{})
	w.replyMu.Lock()
	w.mu.Lock()
	prev := w.rg
	w.rg = &runningGen{gen: gen, cancel: cancel, stopped: stopped}
	w.mu.Unlock()
	w.replyMu.Unlock()

	if prev != nil {
		prev.cancel()
		<-prev.stopped // wait for the old ticker loop to actually stop before touching the wire again
		w.sendCorrective(restorationSet(prev.gen, gen))
	}

	go w.runGeneration(genCtx, stopped, gen)
}

// Shutdown cancels the active generation (if any) and blocks until a
// full corrective pass has been sent for every target in it. Callers
// (SIGTERM handling in main.go, the systemd ExecStop path, and lease
// expiry) must call this before the process exits or the worker is
// otherwise left unattended -- this is the concrete fail-open
// mechanism that guarantees targets are restored, not left poisoned.
// Concurrent calls are serialized: each returns only once any corrective
// pass already in progress has been sent.
func (w *Worker) Shutdown() {
	w.shutdownMu.Lock()
	defer w.shutdownMu.Unlock()

	w.replyMu.Lock()
	w.mu.Lock()
	rg := w.rg
	w.rg = nil
	w.mu.Unlock()
	w.replyMu.Unlock()

	if rg == nil {
		return // nothing was ever applied -- nothing to restore
	}
	rg.cancel()
	<-rg.stopped
	w.sendCorrective(correctiveSet{
		gateway:    rg.gen.Gateway,
		targets:    rg.gen.Targets,
		fullDuplex: rg.gen.FullDuplex,
	})
}

func (w *Worker) runGeneration(ctx context.Context, stopped chan struct{}, gen Generation) {
	defer close(stopped)

	ticker := time.NewTicker(w.cfg.Interval)
	defer ticker.Stop()

	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			for _, t := range gen.Targets {
				// "gateway is at my MAC" -> told to the client.
				w.sendGratuitousReply(gen.Gateway.IP, w.selfMAC, t.IP, t.MAC)
				if gen.FullDuplex && !t.Absent {
					// "client is at my MAC" -> told to the gateway. Not for an
					// absent device: claiming its address makes the gateway's
					// DHCP server think it is taken (see Target.Absent).
					w.sendGratuitousReply(t.IP, w.selfMAC, gen.Gateway.IP, gen.Gateway.MAC)
				}
				w.incrementCounter(t.IP)
			}
		}
	}
}

func (w *Worker) sendGratuitousReply(senderIP net.IP, senderMAC net.HardwareAddr, dstIP net.IP, dstMAC net.HardwareAddr) {
	if err := w.sender.Reply(senderIP, senderMAC, dstIP, dstMAC); err != nil {
		atomic.AddUint64(&w.consecutiveSendFailures, 1)
		if w.cfg.OnSendError != nil {
			w.cfg.OnSendError(err)
		}
		return
	}
	// A single dropped frame doesn't tear down the whole generation (a
	// single successful send elsewhere in the same tick still resets
	// this to 0, which is deliberate -- see ConsecutiveSendFailures'
	// own doc comment for why a global, not per-target, counter is the
	// right granularity for what this is used for).
	atomic.StoreUint64(&w.consecutiveSendFailures, 0)
}

// ConsecutiveSendFailures returns how many ARPSender.Reply() calls
// have failed in a row since the most recent success, across every
// target/direction combined -- reported to the controller in
// "heartbeat_ack" messages (see cmd/pp-arp-worker/main.go's
// HandleHeartbeat) so it can escalate a sustained run of failures (the
// realistic case is the whole bound interface going down, which fails
// every send regardless of target) into a real fail_open report,
// rather than this only ever being visible as a local log line. A
// global rather than per-target counter is the right granularity here:
// the motivating failure mode (an interface going down) fails every
// send at once, and this field only needs to answer "is ARP
// transmission broken right now," not diagnose which specific target
// is affected -- ipc.GenerationApplied's own ResolutionFailures already
// covers per-target reporting at generation-apply time.
func (w *Worker) ConsecutiveSendFailures() uint64 {
	return atomic.LoadUint64(&w.consecutiveSendFailures)
}

// correctiveSet is what sendCorrective actually restores: a gateway
// and the specific targets that need the truth re-sent to them.
// stillIntercepted names the MACs that stay targets under another
// address, which must not be told the gateway's real MAC.
type correctiveSet struct {
	gateway          Target
	targets          []Target
	fullDuplex       bool
	stillIntercepted map[string]bool
}

// sendCorrective sends the truth -- the gateway's real MAC and each
// target's real MAC -- to every target in restore, repeated
// cfg.CorrectiveRepeats times with cfg.CorrectiveSpacing between
// rounds. Every path that stops poisoning a target (generation switch,
// shutdown, lease expiry) must route through this before that target
// is left unattended.
//
// A device that only changed address is not left unattended. Telling it
// the gateway's real MAC would send its traffic straight to the router,
// past every filter and any quarantine, until the next poisoning tick.
func (w *Worker) sendCorrective(restore correctiveSet) {
	if len(restore.targets) == 0 {
		return
	}
	for i := 0; i < w.cfg.CorrectiveRepeats; i++ {
		for _, t := range restore.targets {
			if !restore.stillIntercepted[t.MAC.String()] {
				w.sendGratuitousReply(restore.gateway.IP, restore.gateway.MAC, t.IP, t.MAC)
			}
			if restore.fullDuplex {
				w.sendGratuitousReply(t.IP, t.MAC, restore.gateway.IP, restore.gateway.MAC)
			}
		}
		if i < w.cfg.CorrectiveRepeats-1 {
			time.Sleep(w.cfg.CorrectiveSpacing)
		}
	}
}

// restorationSet computes which of prev's targets are NOT present in
// next (by IP) -- see the ApplyGeneration doc comment for why only
// this subset gets a corrective pass on a direct generation switch.
func restorationSet(prev, next Generation) correctiveSet {
	keep := make(map[string]bool, len(next.Targets))
	stillIntercepted := make(map[string]bool, len(next.Targets))
	for _, t := range next.Targets {
		keep[t.IP.String()] = true
		stillIntercepted[t.MAC.String()] = true
	}
	var leaving []Target
	for _, t := range prev.Targets {
		if !keep[t.IP.String()] {
			leaving = append(leaving, t)
		}
	}
	return correctiveSet{
		gateway:          prev.Gateway,
		targets:          leaving,
		fullDuplex:       prev.FullDuplex,
		stillIntercepted: stillIntercepted,
	}
}

func (w *Worker) incrementCounter(ip net.IP) {
	key := ip.String()
	v, _ := w.sentCounters.LoadOrStore(key, new(uint64))
	atomic.AddUint64(v.(*uint64), 1)
}

// SentCounters returns a snapshot of per-target sent-packet counts,
// reported to the controller in "heartbeat_ack" messages.
func (w *Worker) SentCounters() map[string]uint64 {
	out := make(map[string]uint64)
	w.sentCounters.Range(func(k, v any) bool {
		out[k.(string)] = atomic.LoadUint64(v.(*uint64))
		return true
	})
	return out
}

// RunResponder answers inbound ARP requests for a relationship this
// worker is actively poisoning right now, until ctx is cancelled. Call
// it in its own goroutine; it returns only once ctx is done.
//
// A read error doesn't end it: an interface bounce (ENETDOWN on every
// packet socket) or a frame the ARP library can't parse is reported via
// Config.OnResponderError and retried after a short, capped backoff.
// Returning on the first error used to leave the worker without a
// responder, silently, until the next restart (internal #58).
//
// Why this exists: cfg.Interval's gratuitous replies alone don't cover
// a request that lands between ticks, and a device whose own unicast
// probe to this worker's MAC goes unanswered falls back to a broadcast
// "who-has" that the real gateway answers directly, un-poisoning that
// device -- see the internal development log's 2026-09-26 entry ("Sam's tablet sent
// four unicast who-has probes ... and got nothing"). This closes that
// window by answering the request itself, immediately, rather than
// waiting for the next scheduled tick.
//
// Safe to run concurrently with ApplyGeneration/Shutdown: it only ever
// reaches the wire through the same sendGratuitousReply path they use,
// only ever reads w.rg's current generation under w.mu, never mutating
// it, and holds replyMu for reading from that read until its reply is
// sent, so a generation swap waits for an in-flight reply to finish.
func (w *Worker) RunResponder(ctx context.Context, listener ARPRequestListener) {
	go func() {
		<-ctx.Done()
		_ = listener.Close() // unblocks the ReadRequest call below
	}()

	backoff := responderMinBackoff
	for {
		req, err := listener.ReadRequest()
		if err != nil {
			if ctx.Err() != nil {
				return // listener closed because ctx was cancelled
			}
			if w.cfg.OnResponderError != nil {
				w.cfg.OnResponderError(err)
			}
			select {
			case <-ctx.Done():
				return
			case <-time.After(backoff):
			}
			backoff = min(backoff*2, responderMaxBackoff)
			continue
		}
		backoff = responderMinBackoff
		w.replyMu.RLock()
		if senderIP, senderMAC, dstMAC, target, ok := w.matchActiveGeneration(req); ok {
			w.sendGratuitousReply(senderIP, senderMAC, req.RequesterIP, dstMAC)
			w.incrementCounter(target)
		} else {
			w.noteStranger(req)
		}
		w.replyMu.RUnlock()
	}
}

// matchActiveGeneration decides whether req is a "who-has" this worker
// should answer for right now, and if so, what to answer with.
// senderMAC is always w.selfMAC: RunResponder only ever answers for a
// relationship it is already poisoning via ApplyGeneration, so the
// answer is always that same lie, never a corrective truth (that's
// sendCorrective's job, driven by generation changes, not by requests
// arriving on the wire).
//
// This is deliberately as narrow as ValidateTargets: this worker must
// never answer a who-has for anyone it wasn't explicitly told to
// poison, even though it could technically answer any request on the
// segment. Answering indiscriminately would turn this into a
// general-purpose rogue ARP responder instead of the targeted,
// generation-scoped tool the rest of this package is.
//
// The requester is matched on IP AND MAC, and the reply goes to the MAC
// the generation already has (dstMAC), never to whatever MAC the request
// claims: otherwise a forged request naming a target's IP could point
// the lie at any device, including one the admin excluded (internal #95).
func (w *Worker) matchActiveGeneration(req ARPRequest) (senderIP net.IP, senderMAC, dstMAC net.HardwareAddr, target net.IP, ok bool) {
	w.mu.Lock()
	rg := w.rg
	w.mu.Unlock()
	if rg == nil {
		return nil, nil, nil, nil, false // not currently poisoning anyone -- never answer
	}
	gen := rg.gen

	if req.TargetIP.Equal(gen.Gateway.IP) {
		// "who-has the gateway" -- only answer it for a device this
		// worker is actually poisoning into believing that.
		for _, t := range gen.Targets {
			if t.IP.Equal(req.RequesterIP) && bytes.Equal(t.MAC, req.RequesterMAC) {
				return gen.Gateway.IP, w.selfMAC, t.MAC, t.IP, true
			}
		}
		return nil, nil, nil, nil, false
	}

	if gen.FullDuplex && req.RequesterIP.Equal(gen.Gateway.IP) && bytes.Equal(gen.Gateway.MAC, req.RequesterMAC) {
		// The gateway itself asking "who-has" one of our targets --
		// only relevant in full-duplex mode, where this worker also
		// poisons that direction.
		//
		// Only a UNICAST request is answered: that is the gateway
		// re-checking the cache entry it already holds for the target (our
		// own MAC), and answering keeps the entry from expiring. A
		// BROADCAST one is the gateway looking for an address it does not
		// hold, which in practice is its DHCP server probing a candidate
		// address before leasing it; answering made every poisoned address
		// look taken, so a device doing a full DHCP discover was handed a
		// different address each time, its own previous one always being
		// rejected (captured 2026-10-09, replies in 0.1 ms). A present
		// device answers a broadcast itself, and the next periodic reply
		// (cfg.Interval) re-poisons the gateway's cache.
		if req.Broadcast {
			return nil, nil, nil, nil, false
		}
		for _, t := range gen.Targets {
			if t.IP.Equal(req.TargetIP) {
				if t.Absent {
					// Probably the gateway's DHCP server checking whether the
					// address is free: stay silent (see Target.Absent).
					return nil, nil, nil, nil, false
				}
				return t.IP, w.selfMAC, gen.Gateway.MAC, t.IP, true
			}
		}
	}
	return nil, nil, nil, nil, false
}

// ResolveGateway live-verifies gatewayIP's real hardware address via a
// genuine ARP exchange, bounded by gatewayResolveTimeout -- see the
// package-level ResolveGateway in safety.go for why this must never be
// satisfied from a cache. Exposed as a Worker method (rather than
// requiring callers to reach into Worker's private sender field) so
// cmd/pp-arp-worker/main.go's controllerHandler can re-verify the
// wire-supplied gateway MAC on every replace_targets call.
//
// The real sender (internal/arpio) bounds each Resolve with its own
// read deadline, shorter than gatewayResolveTimeout, so a timed-out
// call ends on its own (internal #94). The timer here is a backstop for any
// ARPSender that doesn't, so the IPC dispatch path can never hang on an
// unresponsive gateway.
func (w *Worker) ResolveGateway(gatewayIP net.IP) (net.HardwareAddr, error) {
	type result struct {
		mac net.HardwareAddr
		err error
	}
	ch := make(chan result, 1)
	go func() {
		mac, err := ResolveGateway(w.sender, gatewayIP)
		ch <- result{mac, err}
	}()
	select {
	case r := <-ch:
		return r.mac, r.err
	case <-time.After(gatewayResolveTimeout):
		return nil, fmt.Errorf("resolving gateway %s timed out after %s", gatewayIP, gatewayResolveTimeout)
	}
}
