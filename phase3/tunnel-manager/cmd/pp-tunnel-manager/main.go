// pp-tunnel-manager runs protection away from home on the box (internal #214,
// the internal design notes): the tunnel interface, its nftables
// rules and the peers' heartbeats, reconciled against the database on a
// timer. On SIGTERM or SIGINT it takes the tunnel down, interface first;
// a start that fails removes an interface left from before, so a crash loop
// never leaves phones on old rules.
package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"log"
	"net/netip"
	"os/signal"
	"syscall"
	"time"

	"golang.zx2c4.com/wireguard/wgctrl"

	"github.com/J1nx888/parental_proxy/phase3/gocommon/boxaddr"
	"github.com/J1nx888/parental_proxy/phase3/gocommon/ports"
	"github.com/J1nx888/parental_proxy/phase3/tunnel-manager/internal/link"
	"github.com/J1nx888/parental_proxy/phase3/tunnel-manager/internal/reconcile"
	"github.com/J1nx888/parental_proxy/phase3/tunnel-manager/internal/rules"
	"github.com/J1nx888/parental_proxy/phase3/tunnel-manager/internal/store"
	"github.com/J1nx888/parental_proxy/phase3/tunnel-manager/internal/tunnel"
)

const (
	// Not wg0, which a household may already use for its own WireGuard.
	defaultInterface  = "optigate0"
	defaultListenPort = 51820
	defaultInterval   = 10 * time.Second
	// downTimeout bounds taking the tunnel down; compose.yml's
	// stop_grace_period leaves time for it.
	downTimeout = 20 * time.Second
)

func main() {
	dbPath := flag.String("db-path", "/config/optigate.db", "the shared SQLite database")
	keyPath := flag.String("key-path", "/tunnel/box.key", "the box's private key, written by the controller")
	iface := flag.String("interface", defaultInterface, "the tunnel interface to create")
	uplink := flag.String("uplink", "", "the interface the box reaches the internet on (required)")
	listenPort := flag.Int("listen-port", defaultListenPort, "the UDP port phones connect to")
	dnsPort := flag.Int("dns-port", ports.Resolver, "Technitium's DNS port (DNS_PORT), as nftables-manager's -dns-redirect-port")
	dashboardURL := flag.String("dashboard-url", "", "DASHBOARD_URL; its IPv4 host is the block-page address")
	dashboardBind := flag.String("dashboard-bind", "127.0.0.1", "DASHBOARD_BIND: where admin phones reach the dashboard")
	interval := flag.Duration("interval", defaultInterval, "time between reconciles")
	flag.Parse()

	if *uplink == "" {
		fail(*iface, errors.New("-uplink is required: set TUNNEL_UPLINK_IFACE to the interface the box reaches the internet on"))
	}

	reconciler, err := build(reconcile.Host{
		Interface:  *iface,
		Uplink:     *uplink,
		BlockPage:  blockPageAddress(*dashboardURL),
		DNSPort:    *dnsPort,
		ListenPort: *listenPort,
		Dashboard:  dashboardFor(*dashboardBind),
	}, *dbPath, *keyPath)
	if err != nil {
		fail(*iface, err)
	}

	run(reconciler, *interval)
}

// fail removes the interface a previous run left up, then stops: without
// a reconciler, nothing would keep its peers and rules in line with the
// database.
func fail(name string, err error) {
	ctx, cancel := context.WithTimeout(context.Background(), downTimeout)
	defer cancel()

	if iface, ierr := link.NewInterface(name, link.SystemLinks{}, nil); ierr == nil {
		if rerr := iface.Remove(ctx); rerr != nil {
			log.Printf("remove the interface left from before: %v", rerr)
		}
	}

	log.Fatal(err)
}

func build(host reconcile.Host, dbPath, keyPath string) (*reconcile.Reconciler, error) {
	source, err := store.New(dbPath)
	if err != nil {
		return nil, err
	}

	keys, err := tunnel.NewKeyFile(keyPath)
	if err != nil {
		return nil, err
	}

	firewall, err := rules.OpenFirewall()
	if err != nil {
		return nil, err
	}

	devices, err := wgctrl.New()
	if err != nil {
		return nil, fmt.Errorf("open the kernel's tunnel API: %w", err)
	}

	iface, err := link.NewInterface(host.Interface, link.SystemLinks{}, devices)
	if err != nil {
		return nil, err
	}

	return reconcile.New(host, source, keys, firewall, iface, time.Now)
}

// run reconciles until SIGTERM or SIGINT, which also cuts short a step in
// progress, then takes the tunnel down.
func run(reconciler *reconcile.Reconciler, interval time.Duration) {
	ctx, stopSignals := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer stopSignals()

	ticker := time.NewTicker(interval)
	defer ticker.Stop()

	for {
		if err := reconciler.Step(ctx); err != nil && ctx.Err() == nil {
			log.Printf("reconcile: %v", err)
		}

		select {
		case <-ctx.Done():
			down, cancel := context.WithTimeout(context.Background(), downTimeout)
			if err := reconciler.Down(down); err != nil {
				log.Printf("take the tunnel down: %v", err)
			}

			cancel()

			return
		case <-ticker.C:
		}
	}
}

// blockPageAddress is DASHBOARD_URL's IPv4 host; otherwise none. A
// loopback address isn't one a peer can reach.
func blockPageAddress(dashboardURL string) netip.Addr {
	addr, ok := boxaddr.FromDashboardURL(dashboardURL)
	if !ok || addr.IsLoopback() {
		return netip.Addr{}
	}

	return addr
}

// dashboardFor reads DASHBOARD_BIND. One that doesn't parse leaves admin
// phones with nothing to reach (internal #247), and says so.
func dashboardFor(bind string) tunnel.Dashboard {
	dashboard, err := tunnel.NewDashboard(bind)
	if err != nil {
		log.Printf("admin phones can't reach the dashboard: %v", err)
	}

	if !dashboard.Reachable() {
		log.Printf("the dashboard listens on %q, which admin phones can't reach over the tunnel", bind)
	}

	return dashboard
}
