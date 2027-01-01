package worker

import (
	"context"
	"fmt"
	"net"
	"testing"
	"time"
)

var (
	strangerGateway = Target{IP: net.ParseIP("192.168.1.1"), MAC: mustMAC("02:00:00:00:00:02")}
	strangerTarget  = Target{IP: net.ParseIP("192.168.1.21"), MAC: mustMAC("02:00:00:00:00:03")}
	strangerSelf    = mustMAC("02:00:00:00:00:01")
)

func workerWithOneTarget(t *testing.T) *Worker {
	t.Helper()
	w := New(&fakeSender{}, strangerSelf, Config{Interval: time.Hour, CorrectiveRepeats: 1, CorrectiveSpacing: time.Millisecond})
	ctx, cancel := context.WithCancel(context.Background())
	t.Cleanup(cancel)
	w.ApplyGeneration(ctx, Generation{ID: 1, Gateway: strangerGateway, Targets: []Target{strangerTarget}})
	t.Cleanup(w.Shutdown)
	return w
}

func asks(target net.IP, ip, mac string) ARPRequest {
	return ARPRequest{TargetIP: target, RequesterIP: net.ParseIP(ip), RequesterMAC: mustMAC(mac), Broadcast: true}
}

func TestStrangers_OnlyAnUnknownDeviceAskingForTheGateway(t *testing.T) {
	gw := strangerGateway.IP
	cases := []struct {
		name string
		req  ARPRequest
		want bool
	}{
		{"new address and MAC", asks(gw, "192.168.1.99", "02:00:00:00:00:09"), true},
		{"a target's address with another MAC", asks(gw, "192.168.1.21", "02:00:00:00:00:09"), true},
		{"a target's MAC at another address", asks(gw, "192.168.1.99", "02:00:00:00:00:03"), true},
		{"a target", asks(gw, "192.168.1.21", "02:00:00:00:00:03"), false},
		{"asks for something else", asks(net.ParseIP("192.168.1.30"), "192.168.1.99", "02:00:00:00:00:09"), false},
		{"checks that an address is free", asks(gw, "0.0.0.0", "02:00:00:00:00:09"), false},
		{"the gateway", asks(gw, "192.168.1.1", "02:00:00:00:00:02"), false},
		{"this box", asks(gw, "192.168.1.50", "02:00:00:00:00:01"), false},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			w := workerWithOneTarget(t)
			w.noteStranger(c.req)
			if got := len(w.TakeStrangers()) == 1; got != c.want {
				t.Errorf("reported = %v, want %v", got, c.want)
			}
		})
	}
}

func TestStrangers_NothingIsReportedWithoutAGeneration(t *testing.T) {
	w := New(&fakeSender{}, strangerSelf, DefaultConfig())
	w.noteStranger(asks(strangerGateway.IP, "192.168.1.99", "02:00:00:00:00:09"))
	if got := w.TakeStrangers(); len(got) != 0 {
		t.Errorf("reported %v while nothing is intercepted", got)
	}
}

func TestStrangers_EachOnceUntilTakenAndNoMoreThanTheLimit(t *testing.T) {
	w := workerWithOneTarget(t)
	for range 3 {
		w.noteStranger(asks(strangerGateway.IP, "192.168.1.99", "02:00:00:00:00:09"))
	}
	got := w.TakeStrangers()
	if len(got) != 1 || got[0].IP.String() != "192.168.1.99" || got[0].MAC.String() != "02:00:00:00:00:09" {
		t.Fatalf("got %v, want the one stranger", got)
	}
	if got := w.TakeStrangers(); len(got) != 0 {
		t.Errorf("reported again without a new request: %v", got)
	}

	for i := range maxStrangers + 20 {
		w.noteStranger(asks(strangerGateway.IP, fmt.Sprintf("192.168.1.%d", i+100), "02:00:00:00:00:09"))
	}
	if got := len(w.TakeStrangers()); got != maxStrangers {
		t.Errorf("kept %d strangers, want %d", got, maxStrangers)
	}
}

func TestRunResponder_ReportsAStrangerItDoesNotAnswer(t *testing.T) {
	w := workerWithOneTarget(t)
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	fl := newFakeListener()
	go w.RunResponder(ctx, fl)

	fl.inject(asks(strangerGateway.IP, "192.168.1.99", "02:00:00:00:00:09"))

	deadline := time.Now().Add(2 * time.Second)
	for time.Now().Before(deadline) {
		if len(w.TakeStrangers()) == 1 {
			return
		}
		time.Sleep(time.Millisecond)
	}
	t.Fatal("the responder never reported the stranger")
}
