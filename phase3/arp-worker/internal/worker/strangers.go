package worker

import (
	"bytes"
	"net"
	"sync"
)

// maxStrangers bounds what is kept between two heartbeats: requests can
// be forged, so the number of different requesters has no limit of its
// own. One left out is reported when it asks again.
const maxStrangers = 64

// Stranger is a device that asked for the gateway and is not one of the
// current generation's targets.
type Stranger struct {
	IP  net.IP
	MAC net.HardwareAddr
}

// strangerLog holds each stranger once until it is taken.
type strangerLog struct {
	mu   sync.Mutex
	seen map[string]Stranger
}

func (l *strangerLog) add(s Stranger) {
	key := s.IP.String() + " " + s.MAC.String()

	l.mu.Lock()
	defer l.mu.Unlock()
	if len(l.seen) >= maxStrangers {
		return
	}
	if l.seen == nil {
		l.seen = make(map[string]Stranger)
	}
	l.seen[key] = s
}

func (l *strangerLog) take() []Stranger {
	l.mu.Lock()
	defer l.mu.Unlock()
	out := make([]Stranger, 0, len(l.seen))
	for _, s := range l.seen {
		out = append(out, s)
	}
	l.seen = nil
	return out
}

// TakeStrangers returns who asked for the gateway since the last call
// without being a target, for the controller to look up (internal #823). A
// device new to the network sends its traffic straight to the gateway,
// so this question is the only thing the box hears from it. The worker
// still never answers one.
func (w *Worker) TakeStrangers() []Stranger {
	return w.strangers.take()
}

func (w *Worker) noteStranger(req ARPRequest) {
	if w.isStranger(req) {
		w.strangers.add(Stranger{IP: req.RequesterIP, MAC: req.RequesterMAC})
	}
}

func (w *Worker) isStranger(req ARPRequest) bool {
	w.mu.Lock()
	rg := w.rg
	w.mu.Unlock()
	if rg == nil || !req.TargetIP.Equal(rg.gen.Gateway.IP) {
		return false
	}
	// 0.0.0.0 is a device checking that an address is free, not using it.
	if req.RequesterIP.IsUnspecified() || req.RequesterIP.Equal(rg.gen.Gateway.IP) ||
		bytes.Equal(req.RequesterMAC, w.selfMAC) {
		return false
	}
	for _, t := range rg.gen.Targets {
		if t.IP.Equal(req.RequesterIP) && bytes.Equal(t.MAC, req.RequesterMAC) {
			return false
		}
	}
	return true
}
