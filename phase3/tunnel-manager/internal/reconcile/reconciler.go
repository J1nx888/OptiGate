// Package reconcile brings the kernel in line with the database, in the
// order that keeps the tunnel filtered at every step: the rules before
// the interface on the way up, the interface before the rules on the way
// down (the internal research notes, F4).
package reconcile

import (
	"context"
	"errors"
	"fmt"
	"log"
	"net/netip"
	"time"

	"golang.zx2c4.com/wireguard/wgctrl/wgtypes"

	"github.com/J1nx888/parental_proxy/phase3/tunnel-manager/internal/rules"
	"github.com/J1nx888/parental_proxy/phase3/tunnel-manager/internal/store"
	"github.com/J1nx888/parental_proxy/phase3/tunnel-manager/internal/tunnel"
)

// Source is where the household's settings, peers and heartbeats live.
type Source interface {
	Read() (store.State, error)
	WriteHeartbeats(beats []tunnel.Heartbeat, now time.Time) error
}

// Keys is the box's private key, when there is one.
type Keys interface {
	Read() (wgtypes.Key, bool, error)
}

// Firewall loads and removes the tunnel's rules.
type Firewall interface {
	Apply(ctx context.Context, plan rules.Plan) error
	Remove(ctx context.Context) error
}

// Link is the tunnel's interface.
type Link interface {
	Ensure(ctx context.Context, network tunnel.Network, key wgtypes.Key) error
	SyncPeers(peers []tunnel.Peer) error
	Heartbeats() ([]tunnel.Heartbeat, error)
	Remove(ctx context.Context) error
}

// StaleAfter is how long the tunnel stays up on rules it can no longer
// check against the database or the key. A short outage (a write lock, a
// restore) changes nothing; after this, the last policy read may be one
// that now blocks a device, so the tunnel is taken down.
const StaleAfter = time.Minute

// Host is what this box's deployment says, beyond the database.
type Host struct {
	Interface  string
	Uplink     string
	BlockPage  netip.Addr
	DNSPort    int
	ListenPort int
	// Dashboard is where admin phones reach the dashboard (internal #247).
	Dashboard tunnel.Dashboard
}

// Reconciler runs one step at a time.
type Reconciler struct {
	host     Host
	source   Source
	keys     Keys
	firewall Firewall
	link     Link
	now      func() time.Time

	// readAt is when the database and the key were last read; zero
	// before the first read.
	readAt time.Time
}

func New(host Host, source Source, keys Keys, firewall Firewall, link Link, now func() time.Time) (*Reconciler, error) {
	if source == nil || keys == nil || firewall == nil || link == nil || now == nil {
		return nil, errors.New("the reconciler needs a source, keys, a firewall, a link and a clock")
	}

	return &Reconciler{host: host, source: source, keys: keys, firewall: firewall, link: link, now: now}, nil
}

// Step brings the tunnel up to date, or takes it down while the feature is
// off or there is no key yet. A database or key that can't be read leaves
// everything as it is for up to StaleAfter, then takes the tunnel down.
// Rules that can't be loaded, or an interface or peers that can't be
// set, take the interface down, so a peer never reaches anything without
// them or keeps access the database no longer gives it.
func (r *Reconciler) Step(ctx context.Context) error {
	state, err := r.source.Read()
	if err != nil {
		return r.unread(ctx, fmt.Errorf("read the database: %w", err))
	}

	key, haveKey, err := r.keys.Read()
	if err != nil {
		return r.unread(ctx, fmt.Errorf("read the box key: %w", err))
	}

	r.readAt = r.now()

	if !state.Enabled || !haveKey {
		return r.Down(ctx)
	}

	network, err := r.networkFor(state)
	if err != nil {
		return errors.Join(err, r.Down(ctx))
	}

	plan := rules.NewPlan(network, tunnel.NewPolicy(state.Peers), homeFor(state), r.host.Dashboard)
	if err := r.firewall.Apply(ctx, plan); err != nil {
		return errors.Join(err, r.link.Remove(ctx))
	}

	// An interface that can't be brought in line may still carry peers the
	// database no longer has (a phone removed meanwhile): it goes.
	if err := r.link.Ensure(ctx, network, key); err != nil {
		return errors.Join(err, r.link.Remove(ctx))
	}

	if err := r.link.SyncPeers(state.Peers); err != nil {
		return errors.Join(err, r.link.Remove(ctx))
	}

	beats, err := r.link.Heartbeats()
	if err != nil {
		return err
	}

	return r.source.WriteHeartbeats(beats, r.now())
}

// unread keeps the tunnel as it is while the last read is recent, and
// takes it down once it isn't, or when nothing was ever read.
func (r *Reconciler) unread(ctx context.Context, err error) error {
	if !r.readAt.IsZero() && r.now().Sub(r.readAt) < StaleAfter {
		return err
	}

	log.Printf("nothing read since %s: taking the tunnel down", r.readAt.Format(time.RFC3339))

	return errors.Join(err, r.Down(ctx))
}

// Down removes the interface first, then the rules.
func (r *Reconciler) Down(ctx context.Context) error {
	if err := r.link.Remove(ctx); err != nil {
		log.Printf("the tunnel interface could not be removed, so its rules stay: %v", err)
		return err
	}

	return r.firewall.Remove(ctx)
}

// homeFor is the zero Home, which redirects nothing, while no endpoint is
// stored: no phone has a configuration yet.
func homeFor(state store.State) tunnel.Home {
	if state.PublicPort == 0 {
		return tunnel.Home{}
	}

	home, err := tunnel.NewHome(state.PublicPort, state.PublicAddress, state.Home)
	if err != nil {
		log.Printf("no direct path at home: %v", err)
		return tunnel.Home{}
	}

	return home
}

func (r *Reconciler) networkFor(state store.State) (tunnel.Network, error) {
	return tunnel.NewNetwork(r.host.Interface, r.host.Uplink, state.Range, r.host.BlockPage, r.host.DNSPort, r.host.ListenPort)
}
