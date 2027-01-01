// Package dnspin reads Technitium's DNS replies to devices from NFQUEUE and
// pins each answered address for that device before the reply goes out
// (internal #134, the internal design notes). See
// internal/nft/pinned.go for the nftables side.
//
// Every reply is released, whatever happens here: a parse error, a
// failed pin or a slow kernel call never withholds DNS. The queue is
// opened with FailOpen (a full queue lets replies through) and the
// learn rule uses `bypass` (no reader, replies go through), so this
// package can only ever add pins, never break name resolution.
package dnspin

import (
	"context"
	"errors"
	"fmt"
	"log"
	"net"
	"sync"
	"sync/atomic"
	"syscall"
	"time"

	nfqueue "github.com/florianl/go-nfqueue/v2"
	"golang.org/x/net/dns/dnsmessage"
)

// Pinner records `addrs` as pinned for `device`.
type Pinner func(ctx context.Context, device string, addrs []string) error

// Learner owns the NFQUEUE reader.
type Learner struct {
	queueNum uint16
	pin      Pinner

	mu         sync.Mutex // guards tcpReplies
	tcpReplies *tcpReplies

	alive     atomic.Bool
	replies   atomic.Uint64 // replies seen
	addresses atomic.Uint64 // addresses pinned
	failures  atomic.Uint64 // replies that couldn't be parsed or pinned
}

// NewLearner reads the replies on queue `queueNum` and pins their addresses
// with `pin`.
func NewLearner(queueNum uint16, pin Pinner) *Learner {
	return &Learner{queueNum: queueNum, pin: pin, tcpReplies: newTCPReplies()}
}

// Stats is a snapshot of the learner's counters since it started.
type Stats struct {
	Alive                        bool
	Replies, Addresses, Failures uint64
}

// Alive reports whether the queue is open and being read.
func (l *Learner) Alive() bool { return l.alive.Load() }

// Stats returns the counters.
func (l *Learner) Stats() Stats {
	return Stats{Alive: l.Alive(), Replies: l.replies.Load(), Addresses: l.addresses.Load(), Failures: l.failures.Load()}
}

// retryDelay is how long Run waits before reopening a queue that failed.
const retryDelay = 10 * time.Second

// Run reads the queue until ctx ends, reopening it after a failure.
func (l *Learner) Run(ctx context.Context) {
	for ctx.Err() == nil {
		if err := l.runOnce(ctx); err != nil && ctx.Err() == nil {
			log.Printf("dnspin: queue %d: %v -- retrying in %s", l.queueNum, err, retryDelay)
		}
		l.alive.Store(false)
		select {
		case <-ctx.Done():
		case <-time.After(retryDelay):
		}
	}
}

func (l *Learner) runOnce(ctx context.Context) error {
	nf, err := nfqueue.Open(&nfqueue.Config{
		NfQueue:      l.queueNum,
		MaxPacketLen: 0xFFFF,
		MaxQueueLen:  1024,
		Copymode:     nfqueue.NfQnlCopyPacket,
		Flags:        nfqueue.NfQaCfgFlagFailOpen,
		WriteTimeout: 50 * time.Millisecond,
	})
	if err != nil {
		return fmt.Errorf("open: %w", err)
	}
	defer nf.Close()

	attempt, stop := context.WithCancel(ctx)
	defer stop()
	var fatal atomic.Value
	err = nf.RegisterWithErrorFunc(attempt, func(a nfqueue.Attribute) int {
		if a.PacketID == nil {
			return 0
		}
		var payload []byte
		if a.Payload != nil {
			payload = *a.Payload
		}
		l.handle(attempt, payload)
		if err := nf.SetVerdict(*a.PacketID, nfqueue.NfAccept); err != nil {
			l.failures.Add(1)
		}
		return 0
	}, func(e error) int {
		// ENOBUFS: the kernel dropped queue messages for a moment (the
		// replies themselves still went out -- FailOpen). Keep reading.
		if errors.Is(e, syscall.ENOBUFS) {
			l.failures.Add(1)
			return 0
		}
		fatal.Store(e)
		stop()
		return 1
	})
	if err != nil {
		return fmt.Errorf("register: %w", err)
	}
	l.alive.Store(true)
	log.Printf("dnspin: reading DNS replies from queue %d", l.queueNum)
	<-attempt.Done()
	if e, ok := fatal.Load().(error); ok {
		return e
	}
	return nil
}

// handle pins the addresses in one queued packet. Never blocks the reply
// on failure; the caller always accepts it.
func (l *Learner) handle(ctx context.Context, raw []byte) {
	packet, err := newIPv4Packet(raw)
	if err != nil {
		l.countUnreadable()
		return
	}

	messages, err := l.messages(packet)
	if err != nil {
		l.countUnreadable()
		return
	}

	for _, message := range messages {
		l.learn(ctx, packet.device, message)
	}
}

func (l *Learner) countUnreadable() {
	l.replies.Add(1)
	l.failures.Add(1)
}

// messages returns the DNS messages `packet` completes: always one over
// UDP, and none, one or several over TCP.
func (l *Learner) messages(packet ipv4Packet) ([][]byte, error) {
	if !packet.isTCP() {
		message, err := packet.udpMessage()
		return [][]byte{message}, err
	}

	segment, err := packet.tcpSegment()
	if err != nil {
		return nil, err
	}

	l.mu.Lock()
	defer l.mu.Unlock()

	return l.tcpReplies.add(segment), nil
}

// learn pins the addresses in one DNS message to `device`.
func (l *Learner) learn(ctx context.Context, device string, message []byte) {
	l.replies.Add(1)

	addrs, err := Addresses(message)
	if err != nil {
		l.failures.Add(1)
		return
	}
	if len(addrs) == 0 {
		return
	}

	if err := l.pin(ctx, device, addrs); err != nil {
		if n := l.failures.Add(1); n == 1 || n%1000 == 0 {
			log.Printf("dnspin: pinning %v for %s failed (%d failures so far): %v", addrs, device, n, err)
		}
		return
	}
	l.addresses.Add(uint64(len(addrs)))
}

// Addresses parses a DNS reply: every IPv4 address in its answers -- A
// records, and the ipv4hint of HTTPS/SVCB records, which browsers also
// connect to. De-duplicated.
func Addresses(message []byte) (addrs []string, err error) {
	var p dnsmessage.Parser
	header, err := p.Start(message)
	if err != nil {
		return nil, fmt.Errorf("dns header: %w", err)
	}
	if !header.Response || header.RCode != dnsmessage.RCodeSuccess {
		return nil, nil
	}
	if err := p.SkipAllQuestions(); err != nil {
		return nil, fmt.Errorf("dns questions: %w", err)
	}
	seen := map[string]bool{}
	add := func(ip net.IP) {
		if v4 := ip.To4(); v4 != nil && !seen[v4.String()] {
			seen[v4.String()] = true
			addrs = append(addrs, v4.String())
		}
	}
	for {
		h, err := p.AnswerHeader()
		if errors.Is(err, dnsmessage.ErrSectionDone) {
			return addrs, nil
		}
		if err != nil {
			return addrs, fmt.Errorf("dns answer: %w", err)
		}
		switch h.Type {
		case dnsmessage.TypeA:
			r, err := p.AResource()
			if err != nil {
				return addrs, fmt.Errorf("dns A record: %w", err)
			}
			add(net.IP(r.A[:]))
		case dnsmessage.TypeHTTPS, dnsmessage.TypeSVCB:
			params, err := serviceParams(&p, h.Type)
			if err != nil {
				// An HTTPS or SVCB record this parser can't read costs only
				// its hints; the reply's A records still count.
				if skipErr := p.SkipAnswer(); skipErr != nil {
					return addrs, fmt.Errorf("dns %v record: %w", h.Type, err)
				}
				continue
			}
			for _, param := range params {
				if param.Key != dnsmessage.SVCParamIPv4Hint {
					continue
				}
				for i := 0; i+4 <= len(param.Value); i += 4 {
					add(net.IP(param.Value[i : i+4]))
				}
			}
		default:
			if err := p.SkipAnswer(); err != nil {
				return addrs, fmt.Errorf("dns answer: %w", err)
			}
		}
	}
}

// serviceParams reads the current HTTPS or SVCB answer's parameters. Each
// type has its own reader: HTTPSResource refuses an SVCB record, which
// used to skip its address hints (internal #463).
func serviceParams(p *dnsmessage.Parser, recordType dnsmessage.Type) ([]dnsmessage.SVCParam, error) {
	if recordType == dnsmessage.TypeSVCB {
		r, err := p.SVCBResource()
		return r.Params, err
	}

	r, err := p.HTTPSResource()
	return r.Params, err
}
