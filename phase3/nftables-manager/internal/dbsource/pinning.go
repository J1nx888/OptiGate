package dbsource

// DNS-pinned connections (internal #134): the dashboard's mode setting in, the
// report-only snapshot out. See internal/nft/pinned.go.

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"strings"
)

// PinningModeSetting is the settings key the dashboard's Health page
// writes: "off" or "report". Anything else, or no row, is "off".
const PinningModeSetting = "dns_pinning_mode"

// PinningStatusSetting holds this process's JSON status for the Health
// page (see PinningStatus), rewritten with every snapshot.
const PinningStatusSetting = "dns_pinning_status"

// ReadPinningMode returns "off" or "report".
func ReadPinningMode(dbPath string) (string, error) {
	db, err := sql.Open("sqlite", "file:"+dbPath+"?mode=ro&_busy_timeout=5000")
	if err != nil {
		return "off", fmt.Errorf("open %s: %w", dbPath, err)
	}
	defer db.Close()
	var v sql.NullString
	err = db.QueryRow("SELECT value FROM settings WHERE key = ?", PinningModeSetting).Scan(&v)
	if err == sql.ErrNoRows {
		return "off", nil
	}
	if err != nil {
		return "off", fmt.Errorf("read setting %q: %w", PinningModeSetting, err)
	}
	if strings.TrimSpace(v.String) == "report" {
		return "report", nil
	}
	return "off", nil
}

// UnpinnedRow is one row of the dns_unpinned table.
type UnpinnedRow struct {
	Device, Destination, Proto string
	Port                       int
	Attempts                   uint64
	ExpiresIn                  int
}

// PinningStatus is what the Health page shows about this process's side.
type PinningStatus struct {
	Mode          string `json:"mode"`
	LearnerAlive  bool   `json:"learner_alive"`
	Replies       uint64 `json:"replies"`
	Addresses     uint64 `json:"addresses"`
	Failures      uint64 `json:"failures"`
	SnapshotError string `json:"snapshot_error,omitempty"`
	At            string `json:"at"`
}

// WritePinningReport replaces the dns_unpinned table with `rows` (the
// kernel set is the source of truth; the table is only its latest copy)
// and records `status`, in one transaction. A nil `rows` with a
// SnapshotError keeps the previous rows and only updates the status.
func WritePinningReport(dbPath string, rows []UnpinnedRow, status PinningStatus) error {
	db, err := sql.Open("sqlite", dbPath+"?_busy_timeout=5000")
	if err != nil {
		return fmt.Errorf("open %s: %w", dbPath, err)
	}
	defer db.Close()

	status.At = nowISO()
	statusJSON, err := json.Marshal(status)
	if err != nil {
		return fmt.Errorf("encode status: %w", err)
	}

	tx, err := db.Begin()
	if err != nil {
		return fmt.Errorf("begin: %w", err)
	}
	defer tx.Rollback()
	if rows != nil || status.SnapshotError == "" {
		if _, err := tx.Exec("DELETE FROM dns_unpinned"); err != nil {
			return fmt.Errorf("clear dns_unpinned: %w", err)
		}
		stmt, err := tx.Prepare("INSERT INTO dns_unpinned " +
			"(device_ip, dst_ip, proto, dport, attempts, expires_in_s, observed_at) VALUES (?, ?, ?, ?, ?, ?, ?)")
		if err != nil {
			return fmt.Errorf("prepare: %w", err)
		}
		defer stmt.Close()
		for _, r := range rows {
			if _, err := stmt.Exec(r.Device, r.Destination, r.Proto, r.Port, r.Attempts, r.ExpiresIn, status.At); err != nil {
				return fmt.Errorf("insert dns_unpinned: %w", err)
			}
		}
	}
	if _, err := tx.Exec(
		"INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
		PinningStatusSetting, string(statusJSON),
	); err != nil {
		return fmt.Errorf("write %s: %w", PinningStatusSetting, err)
	}
	return tx.Commit()
}
