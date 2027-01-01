// Package store reads what tunnel-manager needs from the shared SQLite
// database and writes the peers' heartbeats back to tunnel_peers and
// admin_peers.
//
// Uses modernc.org/sqlite (pure Go, no cgo), as nftables-manager does.
package store

import (
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"net/netip"
	"strconv"
	"strings"
	"time"

	"golang.zx2c4.com/wireguard/wgctrl/wgtypes"

	"github.com/J1nx888/parental_proxy/phase3/gocommon/sqlitedb"
	"github.com/J1nx888/parental_proxy/phase3/tunnel-manager/internal/tunnel"
)

const (
	enabledSetting  = "tunnel_enabled"
	rangeSetting    = "tunnel_range"
	endpointSetting = "tunnel_endpoint"

	// Remote admin's switch (dashboard/services/remote_admin.py, internal #247):
	// admin phones are on the interface only while it is "1".
	adminSetting = "admin_tunnel_enabled"

	// What the controller last found the home's public address to be
	// (common/ddns.py's STATUS_SETTING, JSON).
	ddnsStatusSetting = "ddns_status"

	// common/tunnel.py's DEFAULT_RANGE.
	DefaultRange = "10.214.0.0/24"

	// common/tunnel.py's DEFAULT_PORT: the public port of an endpoint
	// stored without one.
	DefaultPublicPort = 51820

	// common/db.py's now_iso() format.
	isoFormat = "2006-01-02T15:04:05Z"
)

// State is the household's tunnel settings and peers.
type State struct {
	Enabled bool
	Range   netip.Prefix
	Peers   []tunnel.Peer

	// PublicPort is the port the phones send their tunnel to, from
	// tunnel_endpoint; 0 while no endpoint is stored or it doesn't parse.
	PublicPort int
	// PublicAddress is the home's public IPv4 address when known: the
	// endpoint's own address, or the one the controller last found for
	// the endpoint's name. The zero Addr otherwise.
	PublicAddress netip.Addr
	// Home is the peers' devices' active addresses on the home network.
	Home []netip.Addr
}

// Store is the database file.
type Store struct {
	path string
}

func New(path string) (Store, error) {
	if path == "" {
		return Store{}, errors.New("the store needs a database path")
	}

	return Store{path: path}, nil
}

// Read returns the current state. A range that doesn't parse counts as
// off, as common/tunnel.py's configured_range() does; a peer row that
// doesn't fit the range is left out.
func (s Store) Read() (State, error) {
	db, err := sqlitedb.Open(s.path, sqlitedb.ReadOnly)
	if err != nil {
		return State{}, err
	}
	defer db.Close()

	settings, err := readSettings(db, enabledSetting, rangeSetting, endpointSetting,
		ddnsStatusSetting, adminSetting)
	if err != nil {
		return State{}, err
	}

	state := State{}

	if settings[enabledSetting] != "1" {
		return state, nil
	}

	raw := settings[rangeSetting]
	if raw == "" {
		raw = DefaultRange
	}

	addrRange, err := tunnel.ParseRange(raw)
	if err != nil {
		log.Printf("the tunnel is off: %v", err)
		return state, nil
	}

	peers, err := readPeers(db, addrRange)
	if err != nil {
		return State{}, err
	}

	if settings[adminSetting] == "1" {
		admins, err := readAdminPeers(db, addrRange, peers)
		if err != nil {
			return State{}, err
		}

		peers = append(peers, admins...)
	}

	home, err := readHome(db, addrRange)
	if err != nil {
		return State{}, err
	}

	state.Enabled = true
	state.Range = addrRange
	state.Peers = peers
	state.PublicPort = publicPort(settings[endpointSetting])
	state.PublicAddress = publicAddress(settings[endpointSetting], settings[ddnsStatusSetting])
	state.Home = home

	return state, nil
}

// WriteHeartbeats records each peer's latest handshake, received bytes and
// the address it connects from, touching a row only when one of them
// changed. rx_changed_at moves only when the byte count does.
// last_endpoint keeps its old value while the interface knows none.
func (s Store) WriteHeartbeats(beats []tunnel.Heartbeat, now time.Time) error {
	if len(beats) == 0 {
		return nil
	}

	db, err := sqlitedb.Open(s.path, sqlitedb.ReadWrite)
	if err != nil {
		return err
	}
	defer db.Close()

	stamp := now.UTC().Format(isoFormat)

	for _, beat := range beats {
		var handshake sql.NullString
		if !beat.LastHandshake.IsZero() {
			handshake = sql.NullString{String: beat.LastHandshake.UTC().Format(isoFormat), Valid: true}
		}

		var endpoint sql.NullString
		if beat.Endpoint.IsValid() {
			endpoint = sql.NullString{String: beat.Endpoint.String(), Valid: true}
		}

		// A restart recreates the interface: no handshake yet and the byte
		// count back at 0. Neither is news about the phone, so the last
		// handshake is kept and a smaller count is only a new baseline.
		_, err := db.Exec(
			"UPDATE tunnel_peers SET "+
				"rx_changed_at = CASE WHEN ?2 > rx_bytes THEN ?3 ELSE rx_changed_at END, "+
				"last_handshake_at = COALESCE(?1, last_handshake_at), rx_bytes = ?2, "+
				"last_endpoint = COALESCE(?5, last_endpoint) "+
				"WHERE public_key = ?4 AND (last_handshake_at IS NOT COALESCE(?1, last_handshake_at) "+
				"OR rx_bytes != ?2 OR last_endpoint IS NOT COALESCE(?5, last_endpoint))",
			handshake, beat.ReceivedBytes, stamp, beat.PublicKey.String(), endpoint,
		)
		if err != nil {
			return fmt.Errorf("write the heartbeat of %s: %w", beat.PublicKey, err)
		}

		// An admin phone (internal #247): the same reading, without the byte count.
		_, err = db.Exec(
			"UPDATE admin_peers SET last_handshake_at = COALESCE(?1, last_handshake_at), "+
				"last_endpoint = COALESCE(?3, last_endpoint) "+
				"WHERE public_key = ?2 AND (last_handshake_at IS NOT COALESCE(?1, last_handshake_at) "+
				"OR last_endpoint IS NOT COALESCE(?3, last_endpoint))",
			handshake, beat.PublicKey.String(), endpoint,
		)
		// A database the dashboard hasn't upgraded yet has no admin_peers,
		// and no admin phone either.
		if err != nil && !strings.Contains(err.Error(), "no such table: admin_peers") {
			return fmt.Errorf("write the heartbeat of admin phone %s: %w", beat.PublicKey, err)
		}
	}

	return nil
}

func readSettings(db *sql.DB, keys ...string) (map[string]string, error) {
	values := make(map[string]string, len(keys))

	for _, key := range keys {
		var value string

		err := db.QueryRow("SELECT value FROM settings WHERE key = ?", key).Scan(&value)
		if errors.Is(err, sql.ErrNoRows) {
			continue
		}

		if err != nil {
			return nil, fmt.Errorf("read setting %s: %w", key, err)
		}

		values[key] = value
	}

	return values, nil
}

func readPeers(db *sql.DB, addrRange netip.Prefix) ([]tunnel.Peer, error) {
	rows, err := db.Query("SELECT public_key, address, policy FROM tunnel_peers ORDER BY id")
	if err != nil {
		return nil, fmt.Errorf("read tunnel_peers: %w", err)
	}
	defer rows.Close()

	var peers []tunnel.Peer

	for rows.Next() {
		var rawKey, rawAddress, rawPolicy string
		if err := rows.Scan(&rawKey, &rawAddress, &rawPolicy); err != nil {
			return nil, fmt.Errorf("read tunnel_peers: %w", err)
		}

		peer, err := parsePeer(rawKey, rawAddress, rawPolicy, addrRange)
		if err != nil {
			log.Printf("tunnel peer left out: %v", err)
			continue
		}

		peers = append(peers, peer)
	}

	return peers, rows.Err()
}

// readAdminPeers reads the admin phones (internal #247). One that shares an
// address or a key with a device's peer, or with an earlier admin phone,
// is left out: the dashboard never stores one, and the interface must
// never hand a device's address the dashboard, nor the other way round.
func readAdminPeers(db *sql.DB, addrRange netip.Prefix, devices []tunnel.Peer) ([]tunnel.Peer, error) {
	rows, err := db.Query("SELECT public_key, address FROM admin_peers ORDER BY id")
	if err != nil {
		return nil, fmt.Errorf("read admin_peers: %w", err)
	}
	defer rows.Close()

	addresses := make(map[netip.Addr]bool, len(devices))
	keys := make(map[wgtypes.Key]bool, len(devices))

	for _, peer := range devices {
		addresses[peer.Address] = true
		keys[peer.PublicKey] = true
	}

	var admins []tunnel.Peer

	for rows.Next() {
		var rawKey, rawAddress string
		if err := rows.Scan(&rawKey, &rawAddress); err != nil {
			return nil, fmt.Errorf("read admin_peers: %w", err)
		}

		peer, err := parsePeer(rawKey, rawAddress, string(tunnel.Blocked), addrRange)
		if err != nil {
			log.Printf("admin phone left out: %v", err)
			continue
		}

		if addresses[peer.Address] || keys[peer.PublicKey] {
			log.Printf("admin phone %s left out: its address or key is already in use", peer.Address)
			continue
		}

		addresses[peer.Address] = true
		keys[peer.PublicKey] = true
		peer.Admin = true
		admins = append(admins, peer)
	}

	return admins, rows.Err()
}

// readHome lists the active home-network address of every device with a
// peer. One inside the tunnel range is left out: identity.record_binding()
// never stores one, and the rule must never match a tunnel source.
func readHome(db *sql.DB, addrRange netip.Prefix) ([]netip.Addr, error) {
	rows, err := db.Query(
		"SELECT DISTINCT b.ipv4_address FROM device_bindings b " +
			"JOIN tunnel_peers p ON p.device_id = b.device_id WHERE b.active = 1 ORDER BY b.ipv4_address",
	)
	if err != nil {
		return nil, fmt.Errorf("read the peers' home addresses: %w", err)
	}
	defer rows.Close()

	var home []netip.Addr

	for rows.Next() {
		var raw string
		if err := rows.Scan(&raw); err != nil {
			return nil, fmt.Errorf("read the peers' home addresses: %w", err)
		}

		addr, err := netip.ParseAddr(raw)
		if err != nil || !addr.Is4() || addrRange.Contains(addr) {
			log.Printf("home address %q left out", raw)
			continue
		}

		home = append(home, addr)
	}

	return home, rows.Err()
}

// publicPort reads the port of a "host[:port]" endpoint, as
// common/tunnel.py's parse_endpoint() does: DefaultPublicPort without one,
// 0 for an empty endpoint or a port that doesn't parse.
func publicPort(endpoint string) int {
	if endpoint == "" {
		return 0
	}

	colon := strings.LastIndex(endpoint, ":")
	if colon < 0 {
		return DefaultPublicPort
	}

	port, err := strconv.Atoi(endpoint[colon+1:])
	if err != nil || port < 1 || port > 65535 {
		return 0
	}

	return port
}

// publicAddress is the endpoint's host when it is an IPv4 address, else
// the address in the controller's DDNS status when that status is for the
// same name, else the zero Addr.
func publicAddress(endpoint, ddnsStatus string) netip.Addr {
	host := endpoint
	if colon := strings.LastIndex(endpoint, ":"); colon >= 0 {
		host = endpoint[:colon]
	}

	if host == "" {
		return netip.Addr{}
	}

	if addr, err := netip.ParseAddr(host); err == nil {
		if addr.Is4() {
			return addr
		}

		return netip.Addr{}
	}

	var status struct {
		Name    string `json:"name"`
		Address string `json:"address"`
	}

	if json.Unmarshal([]byte(ddnsStatus), &status) != nil || !strings.EqualFold(status.Name, host) {
		return netip.Addr{}
	}

	if addr, err := netip.ParseAddr(status.Address); err == nil && addr.Is4() {
		return addr
	}

	return netip.Addr{}
}

// parsePeer reads one row. A policy it doesn't know is read as blocked.
func parsePeer(rawKey, rawAddress, rawPolicy string, addrRange netip.Prefix) (tunnel.Peer, error) {
	key, err := wgtypes.ParseKey(rawKey)
	if err != nil {
		return tunnel.Peer{}, fmt.Errorf("key %q: %w", rawKey, err)
	}

	address, err := netip.ParseAddr(rawAddress)
	if err != nil {
		return tunnel.Peer{}, fmt.Errorf("address %q: %w", rawAddress, err)
	}

	if !addrRange.Contains(address) || address == tunnel.BoxAddressIn(addrRange) || address == addrRange.Addr() {
		return tunnel.Peer{}, fmt.Errorf("address %s isn't a peer address in %s", address, addrRange)
	}

	forwarding, known := tunnel.ParseForwarding(rawPolicy)
	if !known {
		log.Printf("tunnel peer %s: unknown policy %q, blocked", address, rawPolicy)
	}

	return tunnel.Peer{PublicKey: key, Address: address, Forwarding: forwarding}, nil
}
