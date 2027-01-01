// Package link manages the tunnel's network interface: the link itself
// through the `ip` command, and its key, port and peers through the
// kernel's netlink API (wgctrl).
package link

import (
	"context"
	"errors"
	"fmt"
	"net"
	"net/netip"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"

	"golang.zx2c4.com/wireguard/wgctrl/wgtypes"

	"github.com/J1nx888/parental_proxy/phase3/tunnel-manager/internal/tunnel"
)

// MTU leaves room for the tunnel's own headers on a 1500-byte path.
const MTU = 1420

// Mark is the alias OptiGate gives the interface it creates. An interface
// without it is someone else's and is never changed or deleted.
const Mark = "optigate-tunnel"

// LegacyName is the interface's name before 2.0. One left by an older
// version is recognised by the box's key and removed.
const LegacyName = "wg0"

// ErrNotOurs: an interface with the tunnel's name exists that OptiGate
// didn't create.
var ErrNotOurs = errors.New("an interface with that name exists that OptiGate didn't create")

// Devices is the part of wgctrl.Client this package uses.
type Devices interface {
	Device(name string) (*wgtypes.Device, error)
	ConfigureDevice(name string, cfg wgtypes.Config) error
}

// Links runs `ip` and reports what interfaces exist.
type Links interface {
	IP(ctx context.Context, args ...string) error
	Exists(name string) bool
	Addresses(name string) ([]netip.Prefix, error)
	Alias(name string) string
}

// Interface is the tunnel's one network interface.
type Interface struct {
	name    string
	links   Links
	devices Devices
}

func NewInterface(name string, links Links, devices Devices) (*Interface, error) {
	if name == "" {
		return nil, errors.New("the tunnel interface needs a name")
	}

	return &Interface{name: name, links: links, devices: devices}, nil
}

// Ensure creates the interface if it is missing and gives it the box's
// address, key and port.
func (i *Interface) Ensure(ctx context.Context, network tunnel.Network, key wgtypes.Key) error {
	if err := i.removeLegacy(ctx, key); err != nil {
		return err
	}

	if !i.links.Exists(i.name) {
		if err := i.links.IP(ctx, "link", "add", i.name, "type", "wireguard"); err != nil {
			return fmt.Errorf("create %s: %w", i.name, err)
		}

		if err := i.mark(ctx); err != nil {
			return err
		}
	} else if !i.owned() {
		if !i.hasKey(i.name, key) {
			return fmt.Errorf("%s: %w; choose another name for the tunnel's interface", i.name, ErrNotOurs)
		}

		// Ours, from before interfaces were marked.
		if err := i.mark(ctx); err != nil {
			return err
		}
	}

	if err := i.ensureAddress(ctx, network.BoxPrefix()); err != nil {
		return err
	}

	if err := i.links.IP(ctx, "link", "set", i.name, "mtu", strconv.Itoa(MTU), "up"); err != nil {
		return fmt.Errorf("bring %s up: %w", i.name, err)
	}

	device, err := i.devices.Device(i.name)
	if err != nil {
		return fmt.Errorf("read %s: %w", i.name, err)
	}

	if device.PrivateKey == key && device.ListenPort == network.ListenPort() {
		return nil
	}

	port := network.ListenPort()

	return i.devices.ConfigureDevice(i.name, wgtypes.Config{PrivateKey: &key, ListenPort: &port})
}

func (i *Interface) ensureAddress(ctx context.Context, want netip.Prefix) error {
	have, err := i.links.Addresses(i.name)
	if err != nil {
		return fmt.Errorf("read %s's addresses: %w", i.name, err)
	}

	if len(have) == 1 && have[0] == want {
		return nil
	}

	if err := i.links.IP(ctx, "address", "flush", "dev", i.name); err != nil {
		return fmt.Errorf("clear %s's addresses: %w", i.name, err)
	}

	if err := i.links.IP(ctx, "address", "add", want.String(), "dev", i.name); err != nil {
		return fmt.Errorf("address %s: %w", i.name, err)
	}

	return nil
}

// SyncPeers makes the interface's peers match `peers`: a peer that is gone
// is removed, a new one added, and one whose address changed gets the new
// address. A key is never changed in place.
func (i *Interface) SyncPeers(peers []tunnel.Peer) error {
	device, err := i.devices.Device(i.name)
	if err != nil {
		return fmt.Errorf("read %s: %w", i.name, err)
	}

	changes := peerChanges(device.Peers, peers)
	if len(changes) == 0 {
		return nil
	}

	return i.devices.ConfigureDevice(i.name, wgtypes.Config{Peers: changes})
}

// Heartbeats reads what the interface last saw from each peer.
func (i *Interface) Heartbeats() ([]tunnel.Heartbeat, error) {
	device, err := i.devices.Device(i.name)
	if err != nil {
		return nil, fmt.Errorf("read %s: %w", i.name, err)
	}

	beats := make([]tunnel.Heartbeat, len(device.Peers))
	for n, peer := range device.Peers {
		beats[n] = tunnel.Heartbeat{
			PublicKey:     peer.PublicKey,
			LastHandshake: peer.LastHandshakeTime,
			ReceivedBytes: peer.ReceiveBytes,
			Endpoint:      endpointAddress(peer.Endpoint),
		}
	}

	return beats, nil
}

// endpointAddress is the address a peer connects from, without its port.
func endpointAddress(endpoint *net.UDPAddr) netip.Addr {
	if endpoint == nil {
		return netip.Addr{}
	}

	address, ok := netip.AddrFromSlice(endpoint.IP)
	if !ok {
		return netip.Addr{}
	}

	return address.Unmap()
}

func (i *Interface) owned() bool { return i.links.Alias(i.name) == Mark }

func (i *Interface) mark(ctx context.Context) error {
	if err := i.links.IP(ctx, "link", "set", "dev", i.name, "alias", Mark); err != nil {
		return fmt.Errorf("mark %s as OptiGate's: %w", i.name, err)
	}

	return nil
}

// hasKey: the named interface is a tunnel with the box's own key.
func (i *Interface) hasKey(name string, key wgtypes.Key) bool {
	device, err := i.devices.Device(name)

	return err == nil && device.PrivateKey == key
}

// removeLegacy deletes the interface an older version made under the old
// name, recognised by the box's key, so the box doesn't run two.
func (i *Interface) removeLegacy(ctx context.Context, key wgtypes.Key) error {
	if i.name == LegacyName || !i.links.Exists(LegacyName) || !i.hasKey(LegacyName, key) {
		return nil
	}

	if err := i.links.IP(ctx, "link", "del", LegacyName); err != nil {
		return fmt.Errorf("delete the old %s: %w", LegacyName, err)
	}

	return nil
}

// Remove deletes the interface, and with it every tunnel. One OptiGate
// didn't create is left alone.
func (i *Interface) Remove(ctx context.Context) error {
	if !i.links.Exists(i.name) || !i.owned() {
		return nil
	}

	if err := i.links.IP(ctx, "link", "del", i.name); err != nil {
		return fmt.Errorf("delete %s: %w", i.name, err)
	}

	return nil
}

func peerChanges(current []wgtypes.Peer, desired []tunnel.Peer) []wgtypes.PeerConfig {
	want := make(map[wgtypes.Key]netip.Prefix, len(desired))
	for _, peer := range desired {
		want[peer.PublicKey] = peer.AllowedPrefix()
	}

	var changes []wgtypes.PeerConfig
	seen := make(map[wgtypes.Key]bool, len(current))

	for _, peer := range current {
		seen[peer.PublicKey] = true
		prefix, ok := want[peer.PublicKey]

		if !ok {
			changes = append(changes, wgtypes.PeerConfig{PublicKey: peer.PublicKey, Remove: true})
		} else if !allowsOnly(peer.AllowedIPs, prefix) {
			changes = append(changes, allowed(peer.PublicKey, prefix))
		}
	}

	for _, peer := range desired {
		if !seen[peer.PublicKey] {
			changes = append(changes, allowed(peer.PublicKey, peer.AllowedPrefix()))
		}
	}

	return changes
}

func allowed(key wgtypes.Key, prefix netip.Prefix) wgtypes.PeerConfig {
	return wgtypes.PeerConfig{
		PublicKey:         key,
		ReplaceAllowedIPs: true,
		AllowedIPs:        []net.IPNet{toIPNet(prefix)},
	}
}

func allowsOnly(ips []net.IPNet, prefix netip.Prefix) bool {
	if len(ips) != 1 {
		return false
	}

	want := toIPNet(prefix)

	return ips[0].String() == want.String()
}

func toIPNet(prefix netip.Prefix) net.IPNet {
	return net.IPNet{
		IP:   prefix.Addr().AsSlice(),
		Mask: net.CIDRMask(prefix.Bits(), prefix.Addr().BitLen()),
	}
}

// SystemLinks is Links on the real host.
type SystemLinks struct{}

func (SystemLinks) IP(ctx context.Context, args ...string) error {
	out, err := exec.CommandContext(ctx, "ip", args...).CombinedOutput()
	if err != nil {
		return fmt.Errorf("ip %v: %w: %s", args, err, out)
	}

	return nil
}

func (SystemLinks) Exists(name string) bool {
	_, err := net.InterfaceByName(name)

	return err == nil
}

// Alias is the interface's alias (ip link set dev NAME alias), or none.
func (SystemLinks) Alias(name string) string {
	data, err := os.ReadFile(filepath.Join("/sys/class/net", name, "ifalias"))
	if err != nil {
		return ""
	}

	return strings.TrimSpace(string(data))
}

func (SystemLinks) Addresses(name string) ([]netip.Prefix, error) {
	iface, err := net.InterfaceByName(name)
	if err != nil {
		return nil, err
	}

	addrs, err := iface.Addrs()
	if err != nil {
		return nil, err
	}

	var prefixes []netip.Prefix
	for _, addr := range addrs {
		if prefix, err := netip.ParsePrefix(addr.String()); err == nil && prefix.Addr().Is4() {
			prefixes = append(prefixes, prefix)
		}
	}

	return prefixes, nil
}
