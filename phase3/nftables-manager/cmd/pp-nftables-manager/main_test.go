package main

import (
	"context"
	"errors"
	"testing"
)

type teardownCounter struct {
	calls int
	err   error
}

func (c *teardownCounter) teardown(context.Context) error {
	c.calls++
	return c.err
}

// Interception turned off from the dashboard (internal #142): the table is
// removed once, every off cycle stops there, and turning back on lets
// the cycle run on (RepairBaseline then rebuilds the table).
func TestStandDown_RemovesTheTableOnceWhileOffAndRunsAgainWhenOn(t *testing.T) {
	ctx := context.Background()
	var s standDown
	td := &teardownCounter{}

	if stop, err := s.step(ctx, td.teardown, false, nil); stop || err != nil {
		t.Fatalf("on: got stop=%v err=%v, want the cycle to run", stop, err)
	}
	for i := 0; i < 3; i++ {
		if stop, err := s.step(ctx, td.teardown, true, nil); !stop || err != nil {
			t.Fatalf("off: got stop=%v err=%v, want the cycle to stop", stop, err)
		}
	}
	if td.calls != 1 {
		t.Fatalf("Teardown ran %d times, want once", td.calls)
	}
	if stop, _ := s.step(ctx, td.teardown, false, nil); stop {
		t.Fatal("back on: the cycle should run again")
	}
	if s.removed {
		t.Fatal("back on: the table should no longer count as removed")
	}
}

// A failed Teardown still stops the cycle (nothing may rebuild the table
// while off) and is retried next cycle.
func TestStandDown_RetriesAFailedTeardown(t *testing.T) {
	ctx := context.Background()
	var s standDown
	td := &teardownCounter{err: errors.New("boom")}

	if stop, err := s.step(ctx, td.teardown, true, nil); !stop || err == nil {
		t.Fatalf("got stop=%v err=%v, want stop with an error", stop, err)
	}
	td.err = nil
	if stop, err := s.step(ctx, td.teardown, true, nil); !stop || err != nil {
		t.Fatalf("retry: got stop=%v err=%v", stop, err)
	}
	if td.calls != 2 || !s.removed {
		t.Fatalf("calls=%d removed=%v, want 2 and true", td.calls, s.removed)
	}
}

// A flag that can't be read never flips interception either way.
func TestStandDown_AReadErrorKeepsTheCurrentState(t *testing.T) {
	ctx := context.Background()
	readErr := errors.New("database is locked")
	td := &teardownCounter{}

	var on standDown
	if stop, _ := on.step(ctx, td.teardown, true, readErr); stop || td.calls != 0 {
		t.Fatalf("on + read error: stop=%v teardowns=%d, want the cycle to run untouched", stop, td.calls)
	}

	off := standDown{removed: true}
	if stop, _ := off.step(ctx, td.teardown, false, readErr); !stop || !off.removed {
		t.Fatalf("off + read error: stop=%v removed=%v, want it to stay off", stop, off.removed)
	}
}
