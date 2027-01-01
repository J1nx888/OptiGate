package link

import (
	"context"
	"errors"
	"net"
	"net/netip"
	"strings"
	"testing"

	"golang.zx2c4.com/wireguard/wgctrl/wgtypes"

	"github.com/J1nx888/parental_proxy/phase3/tunnel-manager/internal/tunnel"
)

const testName = "optigate0"

type fakeLinks struct {
	existing  map[string]bool
	aliases   map[string]string
	addresses []netip.Prefix
	commands  []string
}

// ours: links with these names exist and carry OptiGate's mark.
func ours(names ...string) *fakeLinks {
	links := &fakeLinks{existing: map[string]bool{}, aliases: map[string]string{}}
	for _, name := range names {
		links.existing[name] = true
		links.aliases[name] = Mark
	}

	return links
}

func (f *fakeLinks) IP(_ context.Context, args ...string) error {
	command := strings.Join(args, " ")
	f.commands = append(f.commands, command)

	switch {
	case strings.HasPrefix(command, "link add"):
		f.existing[args[2]] = true
	case strings.HasPrefix(command, "link del"):
		delete(f.existing, args[2])
		delete(f.aliases, args[2])
	case strings.HasPrefix(command, "link set dev") && args[4] == "alias":
		f.aliases[args[3]] = args[5]
	case strings.HasPrefix(command, "address flush"):
		f.addresses = nil
	case strings.HasPrefix(command, "address add"):
		f.addresses = append(f.addresses, netip.MustParsePrefix(args[2]))
	}

	return nil
}

func (f *fakeLinks) Exists(name string) bool { return f.existing[name] }

func (f *fakeLinks) Alias(name string) string { return f.aliases[name] }

func (f *fakeLinks) Addresses(string) ([]netip.Prefix, error) { return f.addresses, nil }

type fakeDevices struct {
	device  wgtypes.Device
	others  map[string]wgtypes.Device
	configs []wgtypes.Config
}

func (f *fakeDevices) Device(name string) (*wgtypes.Device, error) {
	device := f.device
	if other, ok := f.others[name]; ok {
		device = other
	}

	return &device, nil
}

func (f *fakeDevices) ConfigureDevice(_ string, cfg wgtypes.Config) error {
	f.configs = append(f.configs, cfg)

	if cfg.PrivateKey != nil {
		f.device.PrivateKey = *cfg.PrivateKey
	}

	if cfg.ListenPort != nil {
		f.device.ListenPort = *cfg.ListenPort
	}

	return nil
}

func newKey(t *testing.T) wgtypes.Key {
	t.Helper()

	key, err := wgtypes.GeneratePrivateKey()
	if err != nil {
		t.Fatalf("GeneratePrivateKey: %v", err)
	}

	return key
}

func testNetwork(t *testing.T) tunnel.Network {
	t.Helper()

	n, err := tunnel.NewNetwork(testName, "eth0", netip.MustParsePrefix("10.214.0.0/24"), netip.Addr{}, 5354, 51820)
	if err != nil {
		t.Fatalf("NewNetwork: %v", err)
	}

	return n
}

func peer(key wgtypes.Key, address string) tunnel.Peer {
	return tunnel.Peer{PublicKey: key.PublicKey(), Address: netip.MustParseAddr(address)}
}

func devicePeer(key wgtypes.Key, allowed string) wgtypes.Peer {
	_, ipNet, _ := net.ParseCIDR(allowed)

	return wgtypes.Peer{PublicKey: key.PublicKey(), AllowedIPs: []net.IPNet{*ipNet}}
}

func TestEnsureCreatesTheInterfaceWithTheBoxAddressKeyAndPort(t *testing.T) {
	links, devices := ours(), &fakeDevices{}
	iface, _ := NewInterface(testName, links, devices)
	key := newKey(t)

	if err := iface.Ensure(context.Background(), testNetwork(t), key); err != nil {
		t.Fatalf("Ensure: %v", err)
	}

	want := []string{"link add optigate0 type wireguard", "link set dev optigate0 alias optigate-tunnel",
		"address flush dev optigate0", "address add 10.214.0.1/24 dev optigate0", "link set optigate0 mtu 1420 up"}
	if strings.Join(links.commands, "\n") != strings.Join(want, "\n") {
		t.Errorf("commands =\n%s", strings.Join(links.commands, "\n"))
	}

	if devices.device.PrivateKey != key || devices.device.ListenPort != 51820 {
		t.Errorf("device = %+v", devices.device)
	}
}

func TestEnsureLeavesAnUpToDateInterfaceAlone(t *testing.T) {
	key := newKey(t)
	links := ours(testName)
	links.addresses = []netip.Prefix{netip.MustParsePrefix("10.214.0.1/24")}
	devices := &fakeDevices{device: wgtypes.Device{PrivateKey: key, ListenPort: 51820}}
	iface, _ := NewInterface(testName, links, devices)

	if err := iface.Ensure(context.Background(), testNetwork(t), key); err != nil {
		t.Fatalf("Ensure: %v", err)
	}

	if len(devices.configs) != 0 {
		t.Errorf("an up-to-date device was reconfigured: %+v", devices.configs)
	}

	for _, command := range links.commands {
		if strings.HasPrefix(command, "link add") || strings.HasPrefix(command, "address") {
			t.Errorf("unexpected %q", command)
		}
	}
}

func TestPeersAreAddedRemovedAndReaddressedButAKeyIsNeverChangedInPlace(t *testing.T) {
	kept, moved, gone, added := newKey(t), newKey(t), newKey(t), newKey(t)

	current := []wgtypes.Peer{
		devicePeer(kept, "10.214.0.2/32"),
		devicePeer(moved, "10.214.0.3/32"),
		devicePeer(gone, "10.214.0.4/32"),
	}
	desired := []tunnel.Peer{peer(kept, "10.214.0.2"), peer(moved, "10.214.0.9"), peer(added, "10.214.0.5")}

	changes := peerChanges(current, desired)
	byKey := make(map[wgtypes.Key]wgtypes.PeerConfig, len(changes))
	for _, change := range changes {
		byKey[change.PublicKey] = change
	}

	if _, ok := byKey[kept.PublicKey()]; ok {
		t.Error("an unchanged peer was touched")
	}

	if !byKey[gone.PublicKey()].Remove {
		t.Error("a peer no longer in the database wasn't removed")
	}

	for key, want := range map[wgtypes.Key]string{moved.PublicKey(): "10.214.0.9/32", added.PublicKey(): "10.214.0.5/32"} {
		change, ok := byKey[key]
		if !ok || !change.ReplaceAllowedIPs || len(change.AllowedIPs) != 1 || change.AllowedIPs[0].String() != want {
			t.Errorf("peer %s: %+v, want only %s", key, change, want)
		}
	}

	if len(changes) != 3 {
		t.Errorf("%d changes, want 3: %+v", len(changes), changes)
	}
}

func TestSyncPeersDoesNothingWhenThePeersMatch(t *testing.T) {
	key := newKey(t)
	devices := &fakeDevices{device: wgtypes.Device{Peers: []wgtypes.Peer{devicePeer(key, "10.214.0.2/32")}}}
	iface, _ := NewInterface(testName, ours(testName), devices)

	if err := iface.SyncPeers([]tunnel.Peer{peer(key, "10.214.0.2")}); err != nil {
		t.Fatalf("SyncPeers: %v", err)
	}

	if len(devices.configs) != 0 {
		t.Errorf("matching peers were reconfigured: %+v", devices.configs)
	}
}

func TestHeartbeatsCarryTheAddressEachPeerConnectsFrom(t *testing.T) {
	home, away, quiet := newKey(t), newKey(t), newKey(t)
	devices := &fakeDevices{device: wgtypes.Device{Peers: []wgtypes.Peer{
		{PublicKey: home.PublicKey(), Endpoint: &net.UDPAddr{IP: net.ParseIP("192.168.1.200"), Port: 40000}},
		{PublicKey: away.PublicKey(), Endpoint: &net.UDPAddr{IP: net.ParseIP("::ffff:198.51.100.7"), Port: 1}},
		{PublicKey: quiet.PublicKey()},
	}}}
	iface, _ := NewInterface(testName, ours(testName), devices)

	beats, err := iface.Heartbeats()
	if err != nil {
		t.Fatalf("Heartbeats: %v", err)
	}

	want := []string{"192.168.1.200", "198.51.100.7", "invalid IP"}
	for n, beat := range beats {
		if beat.Endpoint.String() != want[n] {
			t.Errorf("peer %d endpoint = %s, want %s", n, beat.Endpoint, want[n])
		}
	}
}

func TestRemoveDeletesTheInterfaceOnlyWhenItExists(t *testing.T) {
	links := ours()
	iface, _ := NewInterface(testName, links, &fakeDevices{})

	if err := iface.Remove(context.Background()); err != nil || len(links.commands) != 0 {
		t.Errorf("Remove of a missing interface: %v, %q", err, links.commands)
	}

	links.existing[testName], links.aliases[testName] = true, Mark
	if err := iface.Remove(context.Background()); err != nil || links.existing[testName] {
		t.Errorf("Remove: %v, still exists: %v", err, links.existing[testName])
	}
}

func TestSomeoneElsesInterfaceIsNeverChangedOrDeleted(t *testing.T) {
	links := ours()
	links.existing[testName] = true
	devices := &fakeDevices{device: wgtypes.Device{PrivateKey: newKey(t), ListenPort: 51999}}
	iface, _ := NewInterface(testName, links, devices)

	err := iface.Ensure(context.Background(), testNetwork(t), newKey(t))
	if !errors.Is(err, ErrNotOurs) {
		t.Errorf("Ensure on someone else's interface: %v", err)
	}

	if err := iface.Remove(context.Background()); err != nil {
		t.Errorf("Remove: %v", err)
	}

	if len(links.commands) != 0 || len(devices.configs) != 0 || !links.existing[testName] {
		t.Errorf("someone else's interface was touched: %q %+v", links.commands, devices.configs)
	}
}

func TestAnUnmarkedInterfaceWithTheBoxKeyIsAdopted(t *testing.T) {
	key := newKey(t)
	links := ours()
	links.existing[testName] = true
	iface, _ := NewInterface(testName, links, &fakeDevices{device: wgtypes.Device{PrivateKey: key, ListenPort: 51820}})

	if err := iface.Ensure(context.Background(), testNetwork(t), key); err != nil {
		t.Fatalf("Ensure: %v", err)
	}

	if links.aliases[testName] != Mark {
		t.Errorf("not marked: %q", links.commands)
	}
}

func TestTheOldInterfaceIsRemovedOnlyWhenItHasTheBoxKey(t *testing.T) {
	key := newKey(t)

	for name, legacyKey := range map[string]wgtypes.Key{"ours": key, "someone else's": newKey(t)} {
		links := ours()
		links.existing[LegacyName] = true
		devices := &fakeDevices{others: map[string]wgtypes.Device{LegacyName: {PrivateKey: legacyKey}}}
		iface, _ := NewInterface(testName, links, devices)

		if err := iface.Ensure(context.Background(), testNetwork(t), key); err != nil {
			t.Fatalf("%s: Ensure: %v", name, err)
		}

		if gone := !links.existing[LegacyName]; gone != (name == "ours") {
			t.Errorf("%s: old interface removed = %v", name, gone)
		}
	}
}
