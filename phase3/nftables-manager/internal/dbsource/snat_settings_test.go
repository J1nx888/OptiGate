package dbsource

import (
	"database/sql"
	"reflect"
	"testing"
)

func setupSettingsDB(t *testing.T, settings map[string]string) string {
	t.Helper()
	path := setupDB(t, "")
	db, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatalf("open: %v", err)
	}
	defer db.Close()
	if _, err := db.Exec("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)"); err != nil {
		t.Fatalf("create settings: %v", err)
	}
	for k, v := range settings {
		if _, err := db.Exec("INSERT INTO settings (key, value) VALUES (?, ?)", k, v); err != nil {
			t.Fatalf("seed %s: %v", k, err)
		}
	}
	return path
}

func TestReadSNATSettings_AbsentKeysMeanOff(t *testing.T) {
	got, err := openStore(t, setupSettingsDB(t, nil)).ReadSNATSettings()
	if err != nil {
		t.Fatalf("ReadSNATSettings: %v", err)
	}
	if got.Enabled || len(got.Subnets) != 0 {
		t.Fatalf("expected disabled with no subnets, got %+v", got)
	}
}

func TestReadSNATSettings_EnabledOnlyForExactlyOne(t *testing.T) {
	for val, want := range map[string]bool{"1": true, " 1 ": true, "0": false, "": false, "true": false, "yes": false} {
		got, err := openStore(t, setupSettingsDB(t, map[string]string{"snat_enabled": val})).ReadSNATSettings()
		if err != nil {
			t.Fatalf("ReadSNATSettings(%q): %v", val, err)
		}
		if got.Enabled != want {
			t.Errorf("snat_enabled=%q: Enabled=%v, want %v", val, got.Enabled, want)
		}
	}
}

func TestReadSNATSettings_ParsesLocalNetwork(t *testing.T) {
	got, err := openStore(t, setupSettingsDB(t, map[string]string{
		"snat_enabled":  "1",
		"local_network": "192.168.1.0/24 10.0.0.5/8 fd00::/8 garbage 192.168.1.0/24",
	})).ReadSNATSettings()
	if err != nil {
		t.Fatalf("ReadSNATSettings: %v", err)
	}
	// IPv6 and junk dropped, host bits normalized, duplicates collapsed, sorted.
	if want := []string{"10.0.0.0/8", "192.168.1.0/24"}; !reflect.DeepEqual(got.Subnets, want) {
		t.Fatalf("Subnets = %v, want %v", got.Subnets, want)
	}
}

func TestReadSNATSettings_BlankLocalNetworkYieldsNoSubnets(t *testing.T) {
	got, err := openStore(t, setupSettingsDB(t, map[string]string{"snat_enabled": "1", "local_network": "  "})).ReadSNATSettings()
	if err != nil {
		t.Fatalf("ReadSNATSettings: %v", err)
	}
	if len(got.Subnets) != 0 {
		t.Fatalf("expected no subnets, got %v", got.Subnets)
	}
}

// internal #463: nft refuses overlapping elements in an interval set, so a
// network inside another one (a single address inside the LAN, or a
// restored list with both a /16 and a /24 in it) must be left out, or
// lan_v4 never loads and unseen-sender detection quietly turns off.
func TestParseIPv4CIDRs_LeavesOutNetworksInsideAnother(t *testing.T) {
	cases := map[string][]string{
		"192.168.1.0/24 192.168.1.200/32":                   {"192.168.1.0/24"},
		"192.168.1.200/32 192.168.1.0/24":                   {"192.168.1.0/24"},
		"192.168.1.0/24 192.168.0.0/16 10.0.0.0/8":          {"10.0.0.0/8", "192.168.0.0/16"},
		"192.168.1.0/24 192.168.2.0/24":                     {"192.168.1.0/24", "192.168.2.0/24"},
		"10.1.0.0/16 10.0.0.0/8 10.1.2.0/24 192.168.1.0/24": {"10.0.0.0/8", "192.168.1.0/24"},
	}
	for raw, want := range cases {
		if got := ParseIPv4CIDRs(raw); !reflect.DeepEqual(got, want) {
			t.Errorf("ParseIPv4CIDRs(%q) = %v, want %v", raw, got, want)
		}
	}
}
