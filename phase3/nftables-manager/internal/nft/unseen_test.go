package nft

import (
	"context"
	"errors"
	"reflect"
	"strings"
	"testing"
	"time"

	"sigs.k8s.io/knftables"
)

func baselineFake(t *testing.T) (*knftables.Fake, *Manager) {
	t.Helper()
	fake := knftables.NewFake(knftables.InetFamily, "optigate")
	m := &Manager{nft: fake}
	if err := m.EnsureBaseline(context.Background()); err != nil {
		t.Fatalf("EnsureBaseline: %v", err)
	}
	return fake, m
}

func setKeys(t *testing.T, fake *knftables.Fake, set string) []string {
	t.Helper()
	elements, err := fake.ListElements(context.Background(), "set", set)
	if err != nil {
		t.Fatalf("ListElements(%s): %v", set, err)
	}
	var keys []string
	for _, el := range elements {
		keys = append(keys, el.Key[0])
	}
	return keys
}

func TestEnsureBaseline_CreatesTheUnseenSetsAndRule(t *testing.T) {
	fake, _ := baselineFake(t)
	for _, name := range []string{lanSet, unseenSet} {
		if _, err := fake.ListElements(context.Background(), "set", name); err != nil {
			t.Fatalf("set %s missing after EnsureBaseline: %v", name, err)
		}
	}
	rules, err := fake.ListRules(context.Background(), "prerouting")
	if err != nil {
		t.Fatalf("ListRules: %v", err)
	}
	// Right after the bypass return: bypass devices never reach it, and it
	// runs before any redirect.
	if len(rules) < 2 || rules[1].Rule != unseenRule("") {
		t.Fatalf("expected the unseen rule second in prerouting, got %v", rules)
	}
}

func TestUnseenRule_OnlyRecordsLANSendersInNoPolicySet(t *testing.T) {
	for _, want := range []string{
		`iifname != "lo"`,
		"ip saddr @lan_v4",
		"ip saddr != @authenticated_v4",
		"ip saddr != @unauthenticated_v4",
		"ip saddr != @quarantine_v4",
		"update @unseen_v4 { ip saddr }",
	} {
		if !strings.Contains(unseenRule(""), want) {
			t.Errorf("unseen rule %q is missing %q", unseenRule(""), want)
		}
	}
	for _, verdict := range []string{"drop", "accept", "redirect", "return", "mark"} {
		if strings.Contains(unseenRule(""), verdict) {
			t.Errorf("unseen rule must never change a packet's fate, but contains %q", verdict)
		}
	}
}

func TestApplyLANNets_ReplacesTheSetContent(t *testing.T) {
	fake, m := baselineFake(t)
	ctx := context.Background()
	if err := m.ApplyLANNets(ctx, []string{"192.168.1.0/24"}); err != nil {
		t.Fatalf("ApplyLANNets: %v", err)
	}
	if got := setKeys(t, fake, lanSet); !reflect.DeepEqual(got, []string{"192.168.1.0/24"}) {
		t.Fatalf("lan set = %v", got)
	}
	if err := m.ApplyLANNets(ctx, []string{"10.0.0.0/8", "192.168.2.0/24"}); err != nil {
		t.Fatalf("ApplyLANNets: %v", err)
	}
	got := setKeys(t, fake, lanSet)
	if len(got) != 2 || strings.Contains(strings.Join(got, " "), "192.168.1.0/24") {
		t.Fatalf("lan set not replaced: %v", got)
	}
	if err := m.ApplyLANNets(ctx, nil); err != nil {
		t.Fatalf("ApplyLANNets(nil): %v", err)
	}
	if got := setKeys(t, fake, lanSet); len(got) != 0 {
		t.Fatalf("an empty local_network should empty the set, got %v", got)
	}
}

func TestApplyLANNets_SkipsTheTransactionWhenUnchanged(t *testing.T) {
	fake, m := baselineFake(t)
	ctx := context.Background()
	if err := m.ApplyLANNets(ctx, []string{"192.168.1.0/24"}); err != nil {
		t.Fatalf("ApplyLANNets: %v", err)
	}
	// Drop the element behind the manager's back: an unchanged setting
	// must not touch the kernel again (EnsureBaseline resets the memo).
	tx := fake.NewTransaction()
	tx.Flush(&knftables.Set{Name: lanSet})
	if err := fake.Run(ctx, tx); err != nil {
		t.Fatalf("flush: %v", err)
	}
	if err := m.ApplyLANNets(ctx, []string{"192.168.1.0/24"}); err != nil {
		t.Fatalf("ApplyLANNets: %v", err)
	}
	if got := setKeys(t, fake, lanSet); len(got) != 0 {
		t.Fatalf("expected no write for an unchanged value, got %v", got)
	}
	if err := m.EnsureBaseline(ctx); err != nil {
		t.Fatalf("EnsureBaseline: %v", err)
	}
	if err := m.ApplyLANNets(ctx, []string{"192.168.1.0/24"}); err != nil {
		t.Fatalf("ApplyLANNets: %v", err)
	}
	if got := setKeys(t, fake, lanSet); len(got) != 1 {
		t.Fatalf("after EnsureBaseline the set must be rewritten, got %v", got)
	}
}

func TestReadUnseen_ReturnsTheSetSorted(t *testing.T) {
	fake, m := baselineFake(t)
	ctx := context.Background()
	tx := fake.NewTransaction()
	for _, ip := range []string{"192.168.1.202", "192.168.1.14"} {
		tx.Add(&knftables.Element{Set: unseenSet, Key: []string{ip}})
	}
	if err := fake.Run(ctx, tx); err != nil {
		t.Fatalf("add elements: %v", err)
	}
	got, err := m.ReadUnseen(ctx)
	if err != nil {
		t.Fatalf("ReadUnseen: %v", err)
	}
	if !reflect.DeepEqual(got, []string{"192.168.1.14", "192.168.1.202"}) {
		t.Fatalf("ReadUnseen = %v", got)
	}
}

func TestRepairBaseline_RecreatesAMissingUnseenSet(t *testing.T) {
	fake, m := baselineFake(t)
	ctx := context.Background()
	tx := fake.NewTransaction()
	tx.Delete(&knftables.Set{Name: unseenSet})
	if err := fake.Run(ctx, tx); err != nil {
		// A set a rule references can't be deleted on its own; clear the
		// chain first, like an admin flushing it would.
		tx = fake.NewTransaction()
		tx.Flush(&knftables.Chain{Name: "prerouting"})
		tx.Delete(&knftables.Set{Name: unseenSet})
		if err := fake.Run(ctx, tx); err != nil {
			t.Fatalf("delete set: %v", err)
		}
	}
	repaired, err := m.RepairBaseline(ctx)
	if err != nil || !repaired {
		t.Fatalf("RepairBaseline = %v, %v; want a repair", repaired, err)
	}
	if _, err := fake.ListElements(ctx, "set", unseenSet); err != nil {
		t.Fatalf("unseen set not recreated: %v", err)
	}
}

func TestUnseenNudger_PacesCapsAndForgets(t *testing.T) {
	var sent []string
	n := &UnseenNudger{Cooldown: time.Minute, MaxPerCycle: 2, Send: func(ip string) error {
		sent = append(sent, ip)
		return nil
	}}
	t0 := time.Date(2026, 9, 28, 12, 0, 0, 0, time.UTC)

	if got := n.Nudge([]string{"a", "b", "c"}, t0); !reflect.DeepEqual(got, []string{"a", "b"}) {
		t.Fatalf("first cycle nudged %v, want the first two (cap)", got)
	}
	if got := n.Nudge([]string{"a", "b", "c"}, t0.Add(5*time.Second)); !reflect.DeepEqual(got, []string{"c"}) {
		t.Fatalf("second cycle nudged %v, want only c (a, b cooling down)", got)
	}
	if got := n.Nudge([]string{"a", "b", "c"}, t0.Add(61*time.Second)); !reflect.DeepEqual(got, []string{"a", "b"}) {
		t.Fatalf("after the cooldown nudged %v, want a and b again", got)
	}
	// b leaves the set, then returns: nudged again at once.
	n.Nudge([]string{"a", "c"}, t0.Add(62*time.Second))
	if got := n.Nudge([]string{"b"}, t0.Add(63*time.Second)); !reflect.DeepEqual(got, []string{"b"}) {
		t.Fatalf("a returning address should be nudged immediately, got %v", got)
	}
}

func TestUnseenNudger_RetriesAFailedSendNextCycle(t *testing.T) {
	fail := true
	n := &UnseenNudger{Cooldown: time.Minute, MaxPerCycle: 8, Send: func(string) error {
		if fail {
			return errors.New("no route")
		}
		return nil
	}}
	t0 := time.Now()
	if got := n.Nudge([]string{"192.168.1.202"}, t0); len(got) != 0 {
		t.Fatalf("a failed send must not count as nudged, got %v", got)
	}
	fail = false
	if got := n.Nudge([]string{"192.168.1.202"}, t0.Add(5*time.Second)); len(got) != 1 {
		t.Fatalf("expected a retry on the next cycle, got %v", got)
	}
}

func TestUnseenRule_LeavesTheGatewayOut(t *testing.T) {
	rule := unseenRule("192.168.1.1")
	if !strings.Contains(rule, "ip saddr != 192.168.1.1 ") {
		t.Fatalf("gateway not excluded: %q", rule)
	}
	if strings.Contains(unseenRule(""), "!= 192.") {
		t.Fatalf("no gateway given, but one is excluded: %q", unseenRule(""))
	}
}

func TestEnsureBaseline_UsesTheGatewayInTheUnseenRule(t *testing.T) {
	fake := knftables.NewFake(knftables.InetFamily, "optigate")
	m := &Manager{nft: fake}
	m.SetGatewayIP("192.168.1.1")
	if err := m.EnsureBaseline(context.Background()); err != nil {
		t.Fatalf("EnsureBaseline: %v", err)
	}
	rules, _ := fake.ListRules(context.Background(), "prerouting")
	if rules[1].Rule != unseenRule("192.168.1.1") {
		t.Fatalf("second rule = %q", rules[1].Rule)
	}
}

func TestValidGatewayIP_OnlyAcceptsAPlainIPv4Address(t *testing.T) {
	for in, want := range map[string]string{
		"192.168.1.1":        "192.168.1.1",
		"":                   "",
		"192.168.1.1 ; drop": "",
		"192.168.1.0/24":     "",
		"::1":                "",
		"192.168.001.001":    "",
		"router.local":       "",
	} {
		if got := ValidGatewayIP(in); got != want {
			t.Errorf("ValidGatewayIP(%q) = %q, want %q", in, got, want)
		}
	}
}
