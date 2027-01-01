// Package sqlitedb opens the database the Python services share
// (/config/optigate.db).
package sqlitedb

import (
	"database/sql"
	"fmt"
	"time"

	_ "modernc.org/sqlite" // registers the "sqlite" driver
)

// busyTimeout makes a connection wait for another process's write lock,
// as common/db.py's PRAGMA busy_timeout=5000 does, instead of failing at
// once. modernc.org/sqlite applies it as `pragma busy_timeout`.
const busyTimeout = 5 * time.Second

// Mode is SQLite's URI mode parameter.
type Mode string

const (
	ReadOnly        Mode = "ro"
	ReadWrite       Mode = "rw"
	ReadWriteCreate Mode = "rwc"
)

// Open returns a handle on path. Nothing is read until it is used.
func Open(path string, mode Mode) (*sql.DB, error) {
	dsn := fmt.Sprintf("file:%s?mode=%s&_busy_timeout=%d", path, mode, busyTimeout.Milliseconds())
	db, err := sql.Open("sqlite", dsn)
	if err != nil {
		return nil, fmt.Errorf("open %s: %w", path, err)
	}
	return db, nil
}
