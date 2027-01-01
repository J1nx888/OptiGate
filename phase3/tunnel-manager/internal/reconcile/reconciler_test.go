package reconcile

import (
	"context"
	"errors"
	"net/netip"
	"strings"
	"testing"
	"time"

	"golang.zx2c4.com/wireguard/wgctrl/wgtypes"

	"github.com/J1nx888/parental_proxy/phase3/tunnel-manager/internal/rules"
	"github.com/J1nx888/parental_proxy/phase3/tunnel-manager/internal/store"
	"github.com/J1nx888/parental_proxy/phase3/tunnel-manager/internal/tunnel"
)

// journal records every call, in order, across the fakes.
type journal struct {
	calls []string
}

func (j *journal) add(call string) { j.calls = append(j.calls, call) }

func (j *journal) String() string { return strings.Join(j.calls, ", ") }

type fakeSource struct {
	j     *journal
	state store.State
	err   error
}

func (f *fakeSource) Read() (store.State, error) { return f.state, f.err }

func (f *fakeSource) WriteHeartbeats([]tunnel.Heartbeat, time.Time) error {
	f.j.add("heartbeats")
	return nil
}

type fakeKeys struct {
	have bool
}

func (f fakeKeys) Read() (wgtypes.Key, bool, error) { return wgtypes.Key{}, f.have, nil }

type fakeFirewall struct {
	j        *journal
	applyErr error
}

func (f *fakeFirewall) Apply(context.Context, rules.Plan) error {
	f.j.add("rules up")
	return f.applyErr
}

func (f *fakeFirewall) Remove(context.Context) error {
	f.j.add("rules down")
	return nil
}

type fakeLink struct {
	j         *journal
	network   tunnel.Network
	ensureErr error
	syncErr   error
}

func (f *fakeLink) Ensure(_ context.Context, network tunnel.Network, _ wgtypes.Key) error {
	f.network = network
	f.j.add("interface up")
	return f.ensureErr
}

func (f *fakeLink) SyncPeers([]tunnel.Peer) error {
	f.j.add("peers")
	return f.syncErr
}

func (f *fakeLink) Heartbeats() ([]tunnel.Heartbeat, error) { return nil, nil }

func (f *fakeLink) Remove(context.Context) error {
	f.j.add("interface down")
	return nil
}

type rig struct {
	j          *journal
	source     *fakeSource
	firewall   *fakeFirewall
	link       *fakeLink
	reconciler *Reconciler
	clock      *time.Time
}

func newRig(t *testing.T, enabled, haveKey bool) rig {
	t.Helper()

	j := &journal{}
	source := &fakeSource{j: j, state: store.State{Enabled: enabled, Range: netip.MustParsePrefix("10.214.0.0/24")}}
	firewall := &fakeFirewall{j: j}
	host := Host{Interface: "wg0", Uplink: "eth0", DNSPort: 5356, ListenPort: 51820}

	clock := time.Date(2026, 11, 3, 12, 0, 0, 0, time.UTC)
	now := func() time.Time { return clock }

	link := &fakeLink{j: j}
	reconciler, err := New(host, source, fakeKeys{have: haveKey}, firewall, link, now)
	if err != nil {
		t.Fatalf("New: %v", err)
	}

	return rig{j: j, source: source, firewall: firewall, link: link, reconciler: reconciler, clock: &clock}
}

func TestTheTunnelsDNSGoesToTheHostsDNSPort(t *testing.T) {
	r := newRig(t, true, true)

	if err := r.reconciler.Step(context.Background()); err != nil {
		t.Fatalf("Step: %v", err)
	}

	if got := r.link.network.ResolverPort(); got != 5356 {
		t.Errorf("resolver port = %d, want the host's DNS port 5356", got)
	}
}

func TestOnTheWayUpTheRulesComeBeforeTheInterface(t *testing.T) {
	r := newRig(t, true, true)

	if err := r.reconciler.Step(context.Background()); err != nil {
		t.Fatalf("Step: %v", err)
	}

	if got := r.j.String(); got != "rules up, interface up, peers, heartbeats" {
		t.Errorf("calls = %s", got)
	}
}

func TestOnTheWayDownTheInterfaceGoesBeforeTheRules(t *testing.T) {
	r := newRig(t, true, true)

	if err := r.reconciler.Down(context.Background()); err != nil {
		t.Fatalf("Down: %v", err)
	}

	if got := r.j.String(); got != "interface down, rules down" {
		t.Errorf("calls = %s", got)
	}
}

func TestWhileTheSwitchIsOffOrThereIsNoKeyTheTunnelIsTakenDown(t *testing.T) {
	for _, c := range []struct{ enabled, haveKey bool }{{false, true}, {true, false}} {
		r := newRig(t, c.enabled, c.haveKey)

		if err := r.reconciler.Step(context.Background()); err != nil {
			t.Fatalf("Step: %v", err)
		}

		if got := r.j.String(); got != "interface down, rules down" {
			t.Errorf("%+v: calls = %s", c, got)
		}
	}
}

func TestRulesThatFailToLoadTakeTheInterfaceDown(t *testing.T) {
	r := newRig(t, true, true)
	r.firewall.applyErr = errors.New("nft failed")

	if err := r.reconciler.Step(context.Background()); err == nil {
		t.Fatal("Step reported no error")
	}

	if got := r.j.String(); got != "rules up, interface down" {
		t.Errorf("calls = %s", got)
	}
}

func TestAnInterfaceOrPeersThatCannotBeSetTakeTheInterfaceDown(t *testing.T) {
	// A phone removed meanwhile must not keep its tunnel on the old peer list.
	for _, c := range []struct {
		name     string
		ensure   error
		sync     error
		expected string
	}{
		{"ensure", errors.New("port in use"), nil, "rules up, interface up, interface down"},
		{"peers", nil, errors.New("netlink failed"), "rules up, interface up, peers, interface down"},
	} {
		r := newRig(t, true, true)
		r.link.ensureErr, r.link.syncErr = c.ensure, c.sync

		if err := r.reconciler.Step(context.Background()); err == nil {
			t.Fatalf("%s: Step reported no error", c.name)
		}

		if got := r.j.String(); got != c.expected {
			t.Errorf("%s: calls = %s", c.name, got)
		}
	}
}

func TestADatabaseThatCannotBeReadBrieflyChangesNothing(t *testing.T) {
	r := newRig(t, true, true)
	ctx := context.Background()

	if err := r.reconciler.Step(ctx); err != nil {
		t.Fatalf("Step: %v", err)
	}

	r.j.calls = nil
	r.source.err = errors.New("database is locked")
	*r.clock = r.clock.Add(StaleAfter - time.Second)

	if err := r.reconciler.Step(ctx); err == nil {
		t.Fatal("Step reported no error")
	}

	if len(r.j.calls) != 0 {
		t.Errorf("calls = %s, want none", r.j)
	}
}

func TestADatabaseThatStaysUnreadableTakesTheTunnelDown(t *testing.T) {
	r := newRig(t, true, true)
	ctx := context.Background()

	if err := r.reconciler.Step(ctx); err != nil {
		t.Fatalf("Step: %v", err)
	}

	r.j.calls = nil
	r.source.err = errors.New("database is locked")
	*r.clock = r.clock.Add(StaleAfter)

	if err := r.reconciler.Step(ctx); err == nil {
		t.Fatal("Step reported no error")
	}

	if got := r.j.String(); got != "interface down, rules down" {
		t.Errorf("calls = %s", got)
	}
}

func TestNothingReadAtStartKeepsTheTunnelDown(t *testing.T) {
	r := newRig(t, true, true)
	r.source.err = errors.New("no such table")

	if err := r.reconciler.Step(context.Background()); err == nil {
		t.Fatal("Step reported no error")
	}

	if got := r.j.String(); got != "interface down, rules down" {
		t.Errorf("calls = %s", got)
	}
}

func TestTheDirectPathAtHomeWaitsForAnEndpoint(t *testing.T) {
	addrs := []netip.Addr{netip.MustParseAddr("192.168.1.200")}

	if got := homeFor(store.State{Home: addrs}); !got.Equal(tunnel.Home{}) {
		t.Errorf("without a public port: %+v, want the zero Home", got)
	}

	public := netip.MustParseAddr("203.0.113.7")

	want, err := tunnel.NewHome(51999, public, addrs)
	if err != nil {
		t.Fatalf("NewHome: %v", err)
	}

	if got := homeFor(store.State{PublicPort: 51999, PublicAddress: public, Home: addrs}); !got.Equal(want) {
		t.Errorf("with port 51999: %+v, want %+v", got, want)
	}
}
