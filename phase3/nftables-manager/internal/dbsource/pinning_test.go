package dbsource

import (
	"database/sql"
	"encoding/json"
	"testing"
)

func setupPinningDB(t *testing.T, settings map[string]string) string {
	t.Helper()
	path := setupSettingsDB(t, settings)
	db, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatalf("open: %v", err)
	}
	defer db.Close()
	// Same shape as common/db.py's dns_unpinned table.
	if _, err := db.Exec(`CREATE TABLE dns_unpinned (
		device_ip TEXT NOT NULL, dst_ip TEXT NOT NULL, proto TEXT NOT NULL, dport INTEGER NOT NULL,
		attempts INTEGER NOT NULL, expires_in_s INTEGER, observed_at TEXT NOT NULL,
		PRIMARY KEY (device_ip, dst_ip, proto, dport))`); err != nil {
		t.Fatalf("create dns_unpinned: %v", err)
	}
	return path
}

func TestReadPinningMode(t *testing.T) {
	for value, want := range map[string]string{"report": "report", " report ": "report", "off": "off", "enforce": "off", "": "off"} {
		got, err := openStore(t, setupPinningDB(t, map[string]string{PinningModeSetting: value})).ReadPinningMode()
		if err != nil || got != want {
			t.Errorf("%q: got %q, %v; want %q", value, got, err, want)
		}
	}
	if got, err := openStore(t, setupPinningDB(t, nil)).ReadPinningMode(); err != nil || got != "off" {
		t.Errorf("no setting: got %q, %v", got, err)
	}
}

func readUnpinned(t *testing.T, path string) (rows [][2]string, status PinningStatus) {
	t.Helper()
	db, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatalf("open: %v", err)
	}
	defer db.Close()
	r, err := db.Query("SELECT device_ip, dst_ip FROM dns_unpinned ORDER BY attempts DESC")
	if err != nil {
		t.Fatalf("query: %v", err)
	}
	defer r.Close()
	for r.Next() {
		var row [2]string
		if err := r.Scan(&row[0], &row[1]); err != nil {
			t.Fatalf("scan: %v", err)
		}
		rows = append(rows, row)
	}
	var raw string
	if err := db.QueryRow("SELECT value FROM settings WHERE key = ?", PinningStatusSetting).Scan(&raw); err != nil {
		t.Fatalf("status: %v", err)
	}
	if err := json.Unmarshal([]byte(raw), &status); err != nil {
		t.Fatalf("status json: %v", err)
	}
	return rows, status
}

func TestWritePinningReport_ReplacesTheSnapshot(t *testing.T) {
	path := setupPinningDB(t, nil)
	first := []UnpinnedRow{{Device: "192.168.1.30", Destination: "1.1.1.1", Proto: "tcp", Port: 443, Attempts: 3}}
	if err := openStore(t, path).WritePinningReport(first, PinningStatus{Mode: "report", LearnerAlive: true, Replies: 10}); err != nil {
		t.Fatalf("WritePinningReport: %v", err)
	}
	second := []UnpinnedRow{
		{Device: "192.168.1.31", Destination: "8.8.8.8", Proto: "udp", Port: 443, Attempts: 9},
		{Device: "192.168.1.30", Destination: "9.9.9.9", Proto: "tcp", Port: 80, Attempts: 1},
	}
	if err := openStore(t, path).WritePinningReport(second, PinningStatus{Mode: "report", LearnerAlive: true, Replies: 20}); err != nil {
		t.Fatalf("WritePinningReport: %v", err)
	}
	rows, status := readUnpinned(t, path)
	if len(rows) != 2 || rows[0] != [2]string{"192.168.1.31", "8.8.8.8"} {
		t.Fatalf("rows = %v", rows)
	}
	if status.Replies != 20 || !status.LearnerAlive || status.Mode != "report" || status.At == "" {
		t.Fatalf("status = %+v", status)
	}
}

func TestWritePinningReport_AFailedReadKeepsTheLastSnapshot(t *testing.T) {
	path := setupPinningDB(t, nil)
	rows := []UnpinnedRow{{Device: "192.168.1.30", Destination: "1.1.1.1", Proto: "tcp", Port: 443, Attempts: 3}}
	if err := openStore(t, path).WritePinningReport(rows, PinningStatus{Mode: "report"}); err != nil {
		t.Fatalf("WritePinningReport: %v", err)
	}
	if err := openStore(t, path).WritePinningReport(nil, PinningStatus{Mode: "report", SnapshotError: "nft failed"}); err != nil {
		t.Fatalf("WritePinningReport: %v", err)
	}
	got, status := readUnpinned(t, path)
	if len(got) != 1 || status.SnapshotError != "nft failed" {
		t.Fatalf("rows = %v, status = %+v", got, status)
	}
}

func TestWritePinningReport_AnEmptySnapshotClearsTheTable(t *testing.T) {
	path := setupPinningDB(t, nil)
	rows := []UnpinnedRow{{Device: "192.168.1.30", Destination: "1.1.1.1", Proto: "tcp", Port: 443, Attempts: 3}}
	if err := openStore(t, path).WritePinningReport(rows, PinningStatus{}); err != nil {
		t.Fatalf("WritePinningReport: %v", err)
	}
	if err := openStore(t, path).WritePinningReport([]UnpinnedRow{}, PinningStatus{}); err != nil {
		t.Fatalf("WritePinningReport: %v", err)
	}
	if got, _ := readUnpinned(t, path); len(got) != 0 {
		t.Fatalf("rows = %v", got)
	}
}
