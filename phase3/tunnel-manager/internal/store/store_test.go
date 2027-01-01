package store

import (
	"database/sql"
	"net/netip"
	"path/filepath"
	"testing"
	"time"

	"golang.zx2c4.com/wireguard/wgctrl/wgtypes"

	"github.com/J1nx888/parental_proxy/phase3/tunnel-manager/internal/tunnel"
)

// The columns tunnel-manager reads and writes, as common/db.py creates them.
const schema = `
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE tunnel_peers (
    id INTEGER PRIMARY KEY,
    device_id INTEGER NOT NULL UNIQUE,
    address TEXT NOT NULL UNIQUE,
    public_key TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    last_handshake_at TEXT,
    rx_bytes INTEGER NOT NULL DEFAULT 0,
    rx_changed_at TEXT,
    policy TEXT NOT NULL DEFAULT 'blocked',
    last_endpoint TEXT
);
CREATE TABLE admin_peers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    address TEXT NOT NULL UNIQUE,
    public_key TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    last_handshake_at TEXT,
    last_endpoint TEXT,
    last_sign_in_at TEXT
);
CREATE TABLE device_bindings (
    id INTEGER PRIMARY KEY,
    device_id INTEGER,
    ipv4_address TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);`

type testDB struct {
	store Store
	db    *sql.DB
}

func newTestDB(t *testing.T) testDB {
	t.Helper()

	path := filepath.Join(t.TempDir(), "optigate.db")

	db, err := sql.Open("sqlite", "file:"+path)
	if err != nil {
		t.Fatalf("open: %v", err)
	}
	t.Cleanup(func() { db.Close() })

	if _, err := db.Exec(schema); err != nil {
		t.Fatalf("schema: %v", err)
	}

	store, err := New(path)
	if err != nil {
		t.Fatalf("New: %v", err)
	}

	return testDB{store: store, db: db}
}

func (d testDB) exec(t *testing.T, query string, args ...any) {
	t.Helper()

	if _, err := d.db.Exec(query, args...); err != nil {
		t.Fatalf("%s: %v", query, err)
	}
}

func (d testDB) addPeer(t *testing.T, deviceID int, address string) wgtypes.Key {
	t.Helper()

	key, err := wgtypes.GeneratePrivateKey()
	if err != nil {
		t.Fatalf("GeneratePrivateKey: %v", err)
	}

	d.exec(t, "INSERT INTO tunnel_peers (device_id, address, public_key, created_at) VALUES (?, ?, ?, '2026-11-02T00:00:00Z')",
		deviceID, address, key.PublicKey().String())

	return key.PublicKey()
}

func TestWhileTheSwitchIsOffNothingIsReadAsATunnel(t *testing.T) {
	d := newTestDB(t)
	d.addPeer(t, 1, "10.214.0.2")

	state, err := d.store.Read()
	if err != nil {
		t.Fatalf("Read: %v", err)
	}

	if state.Enabled || len(state.Peers) != 0 {
		t.Errorf("off, but read %+v", state)
	}
}

func TestTheDefaultRangeAppliesWhenNoneIsStoredAndBadPeerRowsAreLeftOut(t *testing.T) {
	d := newTestDB(t)
	d.exec(t, "INSERT INTO settings VALUES ('tunnel_enabled', '1')")
	good := d.addPeer(t, 1, "10.214.0.2")
	d.addPeer(t, 2, "10.214.0.1")
	d.addPeer(t, 3, "192.168.1.200")
	d.exec(t, "INSERT INTO tunnel_peers (device_id, address, public_key, created_at) VALUES (4, '10.214.0.4', 'not a key', 'x')")

	state, err := d.store.Read()
	if err != nil {
		t.Fatalf("Read: %v", err)
	}

	if !state.Enabled || state.Range.String() != DefaultRange {
		t.Errorf("state = %+v", state)
	}

	if len(state.Peers) != 1 || state.Peers[0].PublicKey != good {
		t.Errorf("peers = %+v, want only the valid one", state.Peers)
	}
}

func TestARangeThatDoesNotParseCountsAsOff(t *testing.T) {
	d := newTestDB(t)
	d.exec(t, "INSERT INTO settings VALUES ('tunnel_enabled', '1'), ('tunnel_range', '8.8.8.0/24')")

	state, err := d.store.Read()
	if err != nil {
		t.Fatalf("Read: %v", err)
	}

	if state.Enabled {
		t.Errorf("a public range was read as on: %+v", state)
	}
}

func TestAHeartbeatIsWrittenOnlyWhenItChangesAndTheByteTimeOnlyMovesWithTheBytes(t *testing.T) {
	d := newTestDB(t)
	key := d.addPeer(t, 1, "10.214.0.2")
	handshake := time.Date(2026, 11, 2, 20, 0, 0, 0, time.UTC)
	first := time.Date(2026, 11, 2, 20, 0, 5, 0, time.UTC)

	beat := tunnel.Heartbeat{PublicKey: key, LastHandshake: handshake, ReceivedBytes: 100}
	if err := d.store.WriteHeartbeats([]tunnel.Heartbeat{beat}, first); err != nil {
		t.Fatalf("WriteHeartbeats: %v", err)
	}

	read := func() (string, int64, string) {
		var at, changed sql.NullString
		var rx int64

		if err := d.db.QueryRow("SELECT last_handshake_at, rx_bytes, rx_changed_at FROM tunnel_peers").Scan(&at, &rx, &changed); err != nil {
			t.Fatalf("select: %v", err)
		}

		return at.String, rx, changed.String
	}

	if at, rx, changed := read(); at != "2026-11-02T20:00:00Z" || rx != 100 || changed != "2026-11-02T20:00:05Z" {
		t.Errorf("after the first beat: %s %d %s", at, rx, changed)
	}

	beat.LastHandshake = handshake.Add(2 * time.Minute)
	if err := d.store.WriteHeartbeats([]tunnel.Heartbeat{beat}, first.Add(time.Minute)); err != nil {
		t.Fatalf("WriteHeartbeats: %v", err)
	}

	if at, _, changed := read(); at != "2026-11-02T20:02:00Z" || changed != "2026-11-02T20:00:05Z" {
		t.Errorf("a new handshake with the same bytes moved the byte time: %s %s", at, changed)
	}
}

func TestARecreatedInterfaceKeepsTheLastHandshakeAndTheByteTime(t *testing.T) {
	d := newTestDB(t)
	key := d.addPeer(t, 1, "10.214.0.2")
	handshake := time.Date(2026, 12, 21, 20, 0, 0, 0, time.UTC)
	first := handshake.Add(5 * time.Second)

	if err := d.store.WriteHeartbeats([]tunnel.Heartbeat{{PublicKey: key, LastHandshake: handshake, ReceivedBytes: 5000}}, first); err != nil {
		t.Fatalf("WriteHeartbeats: %v", err)
	}

	read := func() (string, int64, string) {
		var at, changed sql.NullString
		var rx int64

		if err := d.db.QueryRow("SELECT last_handshake_at, rx_bytes, rx_changed_at FROM tunnel_peers").Scan(&at, &rx, &changed); err != nil {
			t.Fatalf("select: %v", err)
		}

		return at.String, rx, changed.String
	}

	// After a restart: no handshake yet, the counter back at 0.
	if err := d.store.WriteHeartbeats([]tunnel.Heartbeat{{PublicKey: key}}, first.Add(time.Minute)); err != nil {
		t.Fatalf("WriteHeartbeats: %v", err)
	}

	if at, rx, changed := read(); at != "2026-12-21T20:00:00Z" || rx != 0 || changed != "2026-12-21T20:00:05Z" {
		t.Errorf("after the restart: %s %d %s", at, rx, changed)
	}

	// The phone sends again: that is news.
	if err := d.store.WriteHeartbeats([]tunnel.Heartbeat{{PublicKey: key, ReceivedBytes: 300}}, first.Add(2*time.Minute)); err != nil {
		t.Fatalf("WriteHeartbeats: %v", err)
	}

	if _, rx, changed := read(); rx != 300 || changed != "2026-12-21T20:02:05Z" {
		t.Errorf("new bytes after the restart: %d %s", rx, changed)
	}
}

func TestTheEndpointIsRecordedAndKeptWhileTheInterfaceKnowsNone(t *testing.T) {
	d := newTestDB(t)
	key := d.addPeer(t, 1, "10.214.0.2")
	handshake := time.Date(2026, 11, 3, 20, 0, 0, 0, time.UTC)

	read := func() string {
		var endpoint sql.NullString

		if err := d.db.QueryRow("SELECT last_endpoint FROM tunnel_peers").Scan(&endpoint); err != nil {
			t.Fatalf("select: %v", err)
		}

		return endpoint.String
	}

	beat := tunnel.Heartbeat{PublicKey: key, LastHandshake: handshake, Endpoint: netip.MustParseAddr("192.168.1.200")}
	if err := d.store.WriteHeartbeats([]tunnel.Heartbeat{beat}, handshake); err != nil {
		t.Fatalf("WriteHeartbeats: %v", err)
	}

	if got := read(); got != "192.168.1.200" {
		t.Errorf("endpoint = %q, want 192.168.1.200", got)
	}

	beat.Endpoint = netip.MustParseAddr("198.51.100.7")
	if err := d.store.WriteHeartbeats([]tunnel.Heartbeat{beat}, handshake); err != nil {
		t.Fatalf("WriteHeartbeats: %v", err)
	}

	if got := read(); got != "198.51.100.7" {
		t.Errorf("a new endpoint with the same handshake wasn't written: %q", got)
	}

	beat.Endpoint = netip.Addr{}
	if err := d.store.WriteHeartbeats([]tunnel.Heartbeat{beat}, handshake); err != nil {
		t.Fatalf("WriteHeartbeats: %v", err)
	}

	if got := read(); got != "198.51.100.7" {
		t.Errorf("an unknown endpoint cleared the stored one: %q", got)
	}
}

func TestAPeerThatNeverConnectedHasNoHandshakeTime(t *testing.T) {
	d := newTestDB(t)
	key := d.addPeer(t, 1, "10.214.0.2")

	if err := d.store.WriteHeartbeats([]tunnel.Heartbeat{{PublicKey: key}}, time.Now()); err != nil {
		t.Fatalf("WriteHeartbeats: %v", err)
	}

	var at sql.NullString
	if err := d.db.QueryRow("SELECT last_handshake_at FROM tunnel_peers").Scan(&at); err != nil {
		t.Fatalf("select: %v", err)
	}

	if at.Valid {
		t.Errorf("last_handshake_at = %q, want NULL", at.String)
	}
}

func TestEachPeersPolicyIsReadAndAnUnknownOneIsBlocked(t *testing.T) {
	d := newTestDB(t)
	d.exec(t, "INSERT INTO settings VALUES ('tunnel_enabled', '1')")
	d.addPeer(t, 1, "10.214.0.2")
	d.addPeer(t, 2, "10.214.0.3")
	d.addPeer(t, 3, "10.214.0.4")
	d.exec(t, "UPDATE tunnel_peers SET policy = 'bump' WHERE device_id = 1")
	d.exec(t, "UPDATE tunnel_peers SET policy = 'open' WHERE device_id = 2")

	state, err := d.store.Read()
	if err != nil {
		t.Fatalf("Read: %v", err)
	}

	want := []tunnel.Forwarding{tunnel.Bumped, tunnel.Blocked, tunnel.Blocked}
	if len(state.Peers) != len(want) {
		t.Fatalf("peers = %+v", state.Peers)
	}

	for i, peer := range state.Peers {
		if peer.Forwarding != want[i] {
			t.Errorf("peer %s forwarding = %q, want %q", peer.Address, peer.Forwarding, want[i])
		}
	}
}

func TestTheHomeAddressesAreTheActiveBindingsOfDevicesWithAPeer(t *testing.T) {
	d := newTestDB(t)
	d.exec(t, "INSERT INTO settings VALUES ('tunnel_enabled', '1'), ('tunnel_endpoint', 'home.example.net')")
	d.addPeer(t, 1, "10.214.0.2")
	d.addPeer(t, 2, "10.214.0.3")
	d.exec(t, "INSERT INTO device_bindings (device_id, ipv4_address, active) VALUES "+
		"(1, '192.168.1.200', 1), (1, '192.168.1.201', 0), (2, '192.168.1.202', 1), "+
		"(2, '10.214.0.9', 1), (2, 'not an address', 1), (3, '192.168.1.203', 1)")

	state, err := d.store.Read()
	if err != nil {
		t.Fatalf("Read: %v", err)
	}

	want := []netip.Addr{netip.MustParseAddr("192.168.1.200"), netip.MustParseAddr("192.168.1.202")}
	if len(state.Home) != len(want) || state.Home[0] != want[0] || state.Home[1] != want[1] {
		t.Errorf("home = %v, want %v", state.Home, want)
	}

	if state.PublicPort != DefaultPublicPort {
		t.Errorf("an endpoint without a port gave port %d, want %d", state.PublicPort, DefaultPublicPort)
	}
}

func TestThePublicAddressIsTheEndpointsOrTheOneFoundForItsName(t *testing.T) {
	found := `{"address": "198.51.100.4", "name": "home.example.net"}`

	for _, c := range []struct{ endpoint, status, want string }{
		{"203.0.113.7:4500", found, "203.0.113.7"},
		{"home.example.net:51820", found, "198.51.100.4"},
		{"home.example.net", found, "198.51.100.4"},
		{"other.example.net:51820", found, ""},
		{"home.example.net:51820", "", ""},
		{"home.example.net:51820", "not json", ""},
		{"home.example.net:51820", `{"address": "", "name": "home.example.net"}`, ""},
		{"", found, ""},
	} {
		got := publicAddress(c.endpoint, c.status)

		want := netip.Addr{}
		if c.want != "" {
			want = netip.MustParseAddr(c.want)
		}

		if got != want {
			t.Errorf("publicAddress(%q, %q) = %v, want %v", c.endpoint, c.status, got, want)
		}
	}
}

func TestThePublicPortComesFromTheEndpoint(t *testing.T) {
	for endpoint, want := range map[string]int{
		"home.example.net:51999": 51999,
		"home.example.net":       DefaultPublicPort,
		"203.0.113.7:4500":       4500,
		"":                       0,
		"home.example.net:0":     0,
		"home.example.net:x":     0,
		"home.example.net:70000": 0,
	} {
		if got := publicPort(endpoint); got != want {
			t.Errorf("publicPort(%q) = %d, want %d", endpoint, got, want)
		}
	}
}

func (d testDB) addAdminPhone(t *testing.T, address string, key wgtypes.Key) {
	t.Helper()

	d.exec(t, "INSERT INTO admin_peers (name, address, public_key, created_at) VALUES ('Sam', ?, ?, 'x')",
		address, key.String())
}

func newKey(t *testing.T) wgtypes.Key {
	t.Helper()

	key, err := wgtypes.GeneratePrivateKey()
	if err != nil {
		t.Fatalf("GeneratePrivateKey: %v", err)
	}

	return key.PublicKey()
}

func admins(peers []tunnel.Peer) []tunnel.Peer {
	var found []tunnel.Peer

	for _, peer := range peers {
		if peer.Admin {
			found = append(found, peer)
		}
	}

	return found
}

func TestAdminPhonesAreReadOnlyWhileRemoteAdminIsOn(t *testing.T) {
	d := newTestDB(t)
	d.exec(t, "INSERT INTO settings VALUES ('tunnel_enabled', '1')")
	d.addPeer(t, 1, "10.214.0.2")
	d.addAdminPhone(t, "10.214.0.254", newKey(t))

	state, err := d.store.Read()
	if err != nil {
		t.Fatalf("Read: %v", err)
	}

	if len(admins(state.Peers)) != 0 || len(state.Peers) != 1 {
		t.Fatalf("remote admin is off, but read %+v", state.Peers)
	}

	d.exec(t, "INSERT INTO settings VALUES ('admin_tunnel_enabled', '1')")

	state, err = d.store.Read()
	if err != nil {
		t.Fatalf("Read: %v", err)
	}

	got := admins(state.Peers)
	if len(got) != 1 || got[0].Address.String() != "10.214.0.254" {
		t.Errorf("admin phones = %+v", got)
	}
}

func TestAnAdminPhoneSharingADevicesAddressOrKeyIsLeftOut(t *testing.T) {
	d := newTestDB(t)
	d.exec(t, "INSERT INTO settings VALUES ('tunnel_enabled', '1'), ('admin_tunnel_enabled', '1')")
	deviceKey := d.addPeer(t, 1, "10.214.0.2")
	d.addAdminPhone(t, "10.214.0.254", deviceKey)
	d.exec(t, "UPDATE admin_peers SET address = '10.214.0.250' WHERE address = '10.214.0.254'")
	d.addAdminPhone(t, "10.214.0.253", newKey(t))
	d.exec(t, "INSERT INTO tunnel_peers (device_id, address, public_key, created_at) VALUES (2, '10.214.0.252', ?, 'x')",
		newKey(t).String())
	d.addAdminPhone(t, "10.214.0.249", newKey(t))
	d.exec(t, "UPDATE admin_peers SET address = '10.214.0.252' WHERE address = '10.214.0.249'")

	state, err := d.store.Read()
	if err != nil {
		t.Fatalf("Read: %v", err)
	}

	got := admins(state.Peers)
	if len(got) != 1 || got[0].Address.String() != "10.214.0.253" {
		t.Errorf("admin phones = %+v, want only 10.214.0.253", got)
	}
}

func TestAnAdminPhonesHeartbeatIsWritten(t *testing.T) {
	d := newTestDB(t)
	key := newKey(t)
	d.addAdminPhone(t, "10.214.0.254", key)
	handshake := time.Date(2026, 11, 7, 20, 0, 0, 0, time.UTC)
	beat := tunnel.Heartbeat{PublicKey: key, LastHandshake: handshake, Endpoint: netip.MustParseAddr("192.168.1.50")}

	if err := d.store.WriteHeartbeats([]tunnel.Heartbeat{beat}, handshake); err != nil {
		t.Fatalf("WriteHeartbeats: %v", err)
	}

	var gotHandshake, gotEndpoint string
	if err := d.db.QueryRow("SELECT last_handshake_at, last_endpoint FROM admin_peers").Scan(&gotHandshake, &gotEndpoint); err != nil {
		t.Fatalf("read: %v", err)
	}

	if gotHandshake != "2026-11-07T20:00:00Z" || gotEndpoint != "192.168.1.50" {
		t.Errorf("admin phone heartbeat = %s, %s", gotHandshake, gotEndpoint)
	}
}

func TestHeartbeatsAreWrittenOnADatabaseWithoutAdminPhones(t *testing.T) {
	d := newTestDB(t)
	key := d.addPeer(t, 1, "10.214.0.2")
	d.exec(t, "DROP TABLE admin_peers")

	if err := d.store.WriteHeartbeats([]tunnel.Heartbeat{{PublicKey: key, ReceivedBytes: 10}}, time.Now()); err != nil {
		t.Errorf("WriteHeartbeats: %v", err)
	}
}
