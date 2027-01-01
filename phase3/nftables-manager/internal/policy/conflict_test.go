package policy

import (
	"strings"
	"testing"
)

func namesEqual(t *testing.T, got, want []SetName) {
	t.Helper()
	if len(got) != len(want) {
		t.Fatalf("got %v, want %v", got, want)
	}
	for i := range got {
		if got[i] != want[i] {
			t.Fatalf("got %v, want %v", got, want)
		}
	}
}

func TestResolveConflicts_NoConflictsPassesThroughUnchanged(t *testing.T) {
	desired := DesiredPolicy{
		Authenticated: []string{"192.168.1.21"},
		Bypass:        []string{"192.168.1.1"},
	}
	resolved, conflicts := ResolveConflicts(desired)
	if len(conflicts) != 0 {
		t.Fatalf("expected no conflicts, got %+v", conflicts)
	}
	if len(resolved.Authenticated) != 1 || resolved.Authenticated[0] != "192.168.1.21" {
		t.Fatalf("authenticated set changed unexpectedly: %+v", resolved)
	}
	if len(resolved.Bypass) != 1 || resolved.Bypass[0] != "192.168.1.1" {
		t.Fatalf("bypass set changed unexpectedly: %+v", resolved)
	}
}

// internal #46: a conflict means two devices claim one IP; the most restrictive
// set must win, or a kid's device inherits a stale ignored device's bypass.
func TestResolveConflicts_QuarantineWinsOverBypass(t *testing.T) {
	desired := DesiredPolicy{
		Bypass:     []string{"192.168.1.1"},
		Quarantine: []string{"192.168.1.1"},
	}
	resolved, conflicts := ResolveConflicts(desired)

	if len(conflicts) != 1 || conflicts[0].Resolved != SetQuarantine {
		t.Fatalf("expected one conflict resolved to quarantine, got %+v", conflicts)
	}
	if len(resolved.Bypass) != 0 || len(resolved.Quarantine) != 1 {
		t.Fatalf("quarantine must win: bypass=%v quarantine=%v", resolved.Bypass, resolved.Quarantine)
	}
}

func TestResolveConflicts_TheSameIPTwiceInOneSetIsNotAConflict(t *testing.T) {
	desired := DesiredPolicy{Authenticated: []string{"192.168.1.48", "192.168.1.48"}}
	resolved, conflicts := ResolveConflicts(desired)

	if len(conflicts) != 0 {
		t.Fatalf("a duplicate within one set is not a conflict, got %+v", conflicts)
	}
	if len(resolved.Authenticated) != 1 {
		t.Fatalf("expected the IP once, got %v", resolved.Authenticated)
	}
}

func TestResolveConflicts_QuarantineWinsOverAuthenticatedAndUnauthenticated(t *testing.T) {
	desired := DesiredPolicy{
		Authenticated:   []string{"192.168.1.21"},
		Unauthenticated: []string{"192.168.1.21"},
		Quarantine:      []string{"192.168.1.21"},
	}
	resolved, conflicts := ResolveConflicts(desired)

	if len(conflicts) != 1 || conflicts[0].Resolved != SetQuarantine {
		t.Fatalf("expected quarantine to win, got %+v", conflicts)
	}
	if len(resolved.Authenticated) != 0 || len(resolved.Unauthenticated) != 0 || len(resolved.Quarantine) != 1 {
		t.Fatalf("only quarantine should retain the IP: %+v", resolved)
	}
}

func TestResolveConflicts_ConflictRecordsEverySetInPriorityOrder(t *testing.T) {
	desired := DesiredPolicy{
		Bypass:     []string{"192.168.1.1"},
		Quarantine: []string{"192.168.1.1"},
	}
	_, conflicts := ResolveConflicts(desired)
	if len(conflicts) != 1 {
		t.Fatalf("expected exactly one conflict, got %+v", conflicts)
	}
	namesEqual(t, conflicts[0].Sets, []SetName{SetBypass, SetQuarantine})
}

func TestResolveConflicts_BumpPassesThroughWhenAlsoAuthenticated(t *testing.T) {
	desired := DesiredPolicy{
		Authenticated: []string{"192.168.1.21"},
		Bump:          []string{"192.168.1.21"},
	}
	resolved, conflicts := ResolveConflicts(desired)
	if len(conflicts) != 0 {
		t.Fatalf("expected no conflicts, got %+v", conflicts)
	}
	if len(resolved.Authenticated) != 1 || resolved.Authenticated[0] != "192.168.1.21" {
		t.Fatalf("authenticated set changed unexpectedly: %+v", resolved)
	}
	if len(resolved.Bump) != 1 || resolved.Bump[0] != "192.168.1.21" {
		t.Fatalf("expected bump to also carry the IP, got %+v", resolved.Bump)
	}
}

func TestResolveConflicts_BumpDroppedWithoutAuthenticated(t *testing.T) {
	// A device flagged bump_enabled while also ignored/quarantined (a
	// bug in the caller's own desired-state computation) must not put
	// its IP into bump_v4 unguarded -- the hard-deny invariant depends
	// on bump only ever composing with an actually-authenticated device.
	desired := DesiredPolicy{
		Bypass: []string{"192.168.1.5"},
		Bump:   []string{"192.168.1.5"},
	}
	resolved, conflicts := ResolveConflicts(desired)
	if len(resolved.Bump) != 0 {
		t.Fatalf("expected bump to be dropped when the IP isn't authenticated, got %+v", resolved.Bump)
	}
	found := false
	for _, c := range conflicts {
		if c.IP == "192.168.1.5" && len(c.Sets) == 1 && c.Sets[0] == SetBump {
			found = true
		}
	}
	if !found {
		t.Fatalf("expected a recorded conflict for the dropped bump IP, got %+v", conflicts)
	}
}

func TestResolveConflicts_BumpDeduplicatedAndSorted(t *testing.T) {
	desired := DesiredPolicy{
		Authenticated: []string{"192.168.1.10", "192.168.1.20"},
		Bump:          []string{"192.168.1.20", "192.168.1.10", "192.168.1.20"},
	}
	resolved, _ := ResolveConflicts(desired)
	want := []string{"192.168.1.10", "192.168.1.20"}
	if len(resolved.Bump) != len(want) {
		t.Fatalf("resolved.Bump = %v, want %v", resolved.Bump, want)
	}
	for i, ip := range want {
		if resolved.Bump[i] != ip {
			t.Fatalf("resolved.Bump = %v, want sorted+deduped %v", resolved.Bump, want)
		}
	}
}

func TestResolveConflicts_OutputIsSortedByIP(t *testing.T) {
	desired := DesiredPolicy{Authenticated: []string{"192.168.1.30", "192.168.1.10", "192.168.1.20"}}
	resolved, _ := ResolveConflicts(desired)
	want := []string{"192.168.1.10", "192.168.1.20", "192.168.1.30"}
	if len(resolved.Authenticated) != len(want) {
		t.Fatalf("resolved.Authenticated = %v, want %v", resolved.Authenticated, want)
	}
	for i, ip := range want {
		if resolved.Authenticated[i] != ip {
			t.Fatalf("resolved.Authenticated = %v, want sorted %v", resolved.Authenticated, want)
		}
	}
}

func TestResolveConflicts_PinEnforceKeepsOnlyAuthenticatedDevices(t *testing.T) {
	resolved, conflicts := ResolveConflicts(DesiredPolicy{
		Authenticated: []string{"192.168.1.2", "192.168.1.1"},
		Quarantine:    []string{"192.168.1.9"},
		PinEnforce:    []string{"192.168.1.2", "192.168.1.9", "192.168.1.1", "192.168.1.2"},
		PinExpected:   []string{"45.57.0.0/17", "23.246.0.0/18", "45.57.0.0/17"},
	})
	if got := strings.Join(resolved.PinEnforce, ","); got != "192.168.1.1,192.168.1.2" {
		t.Fatalf("PinEnforce = %s", got)
	}
	if got := strings.Join(resolved.PinExpected, ","); got != "23.246.0.0/18,45.57.0.0/17" {
		t.Fatalf("PinExpected = %s", got)
	}
	if len(conflicts) != 1 || conflicts[0].IP != "192.168.1.9" || conflicts[0].Sets[0] != SetPinEnforce {
		t.Fatalf("conflicts = %+v", conflicts)
	}
}

func TestResolveConflicts_TunnelAddressesAreCheckedAndMayEnforce(t *testing.T) {
	resolved, conflicts := ResolveConflicts(DesiredPolicy{
		Authenticated: []string{"192.168.1.2"},
		TunnelPin:     []string{"10.214.0.3", "10.214.0.2", "10.214.0.3", "192.168.1.2"},
		PinEnforce:    []string{"10.214.0.3", "10.214.0.9"},
	})
	if got := strings.Join(resolved.TunnelPin, ","); got != "10.214.0.2,10.214.0.3" {
		t.Fatalf("TunnelPin = %s", got)
	}
	if got := strings.Join(resolved.PinEnforce, ","); got != "10.214.0.3" {
		t.Fatalf("PinEnforce = %s", got)
	}
	if len(conflicts) != 2 {
		t.Fatalf("conflicts = %+v", conflicts)
	}
	if c := conflicts[0]; c.IP != "192.168.1.2" || c.Sets[0] != SetTunnelPin || c.Resolved != SetAuthenticated {
		t.Fatalf("a LAN address must stay with its LAN set: %+v", c)
	}
	if c := conflicts[1]; c.IP != "10.214.0.9" || c.Sets[0] != SetPinEnforce {
		t.Fatalf("an unknown tunnel address must not enforce: %+v", c)
	}
}
