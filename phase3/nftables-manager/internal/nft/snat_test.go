package nft

import (
	"context"
	"strings"
	"testing"

	"sigs.k8s.io/knftables"
)

func TestSNATRule(t *testing.T) {
	cases := []struct {
		name string
		cfg  SNATConfig
		want string
	}{
		{"disabled", SNATConfig{Enabled: false, Subnets: []string{"192.168.1.0/24"}}, ""},
		{"enabled without subnets", SNATConfig{Enabled: true}, ""},
		{
			"one subnet",
			SNATConfig{Enabled: true, Subnets: []string{"192.168.1.0/24"}},
			"ct mark 0x1 ip saddr { 192.168.1.0/24 } ip daddr != { 192.168.1.0/24 } counter masquerade",
		},
		{
			"two subnets",
			SNATConfig{Enabled: true, Subnets: []string{"10.0.0.0/8", "192.168.1.0/24"}},
			"ct mark 0x1 ip saddr { 10.0.0.0/8, 192.168.1.0/24 } ip daddr != { 10.0.0.0/8, 192.168.1.0/24 } counter masquerade",
		},
	}
	for _, c := range cases {
		if got := snatRule(c.cfg); got != c.want {
			t.Errorf("%s: snatRule = %q, want %q", c.name, got, c.want)
		}
	}
}

func snatRules(t *testing.T, fake *knftables.Fake) []*knftables.Rule {
	t.Helper()
	rules, err := fake.ListRules(context.Background(), snatChain)
	if err != nil {
		t.Fatalf("ListRules(%s): %v", snatChain, err)
	}
	return rules
}

func TestEnsureBaseline_CreatesAnEmptyPostroutingChain(t *testing.T) {
	fake := knftables.NewFake(knftables.InetFamily, "optigate")
	m := &Manager{nft: fake}
	if err := m.EnsureBaseline(context.Background()); err != nil {
		t.Fatalf("EnsureBaseline: %v", err)
	}
	if rules := snatRules(t, fake); len(rules) != 0 {
		t.Fatalf("the feature is opt-in: expected no postrouting rules after EnsureBaseline, got %d", len(rules))
	}
}

func TestApplySNAT_EnableDisableAndIdempotent(t *testing.T) {
	fake := knftables.NewFake(knftables.InetFamily, "optigate")
	m := &Manager{nft: fake}
	ctx := context.Background()
	if err := m.EnsureBaseline(ctx); err != nil {
		t.Fatalf("EnsureBaseline: %v", err)
	}

	on := SNATConfig{Enabled: true, Subnets: []string{"192.168.1.0/24"}}
	for i := 0; i < 3; i++ { // repeated ticks must never duplicate the rule
		if err := m.ApplySNAT(ctx, on); err != nil {
			t.Fatalf("ApplySNAT(on) #%d: %v", i, err)
		}
	}
	rules := snatRules(t, fake)
	if len(rules) != 1 {
		t.Fatalf("expected exactly 1 postrouting rule, got %d", len(rules))
	}
	if !strings.Contains(rules[0].Rule, "masquerade") || !strings.Contains(rules[0].Rule, "ct mark 0x1") ||
		!strings.Contains(rules[0].Rule, "ip daddr != { 192.168.1.0/24 }") {
		t.Fatalf("unexpected rule: %q", rules[0].Rule)
	}

	// Subnet change replaces the rule rather than appending a second one.
	if err := m.ApplySNAT(ctx, SNATConfig{Enabled: true, Subnets: []string{"10.0.0.0/24"}}); err != nil {
		t.Fatalf("ApplySNAT(changed subnet): %v", err)
	}
	rules = snatRules(t, fake)
	if len(rules) != 1 || !strings.Contains(rules[0].Rule, "10.0.0.0/24") || strings.Contains(rules[0].Rule, "192.168.1.0/24") {
		t.Fatalf("expected the single rule to be rewritten for the new subnet, got %+v", rules)
	}

	if err := m.ApplySNAT(ctx, SNATConfig{Enabled: false, Subnets: []string{"10.0.0.0/24"}}); err != nil {
		t.Fatalf("ApplySNAT(off): %v", err)
	}
	if rules := snatRules(t, fake); len(rules) != 0 {
		t.Fatalf("expected the rule removed when disabled, got %d", len(rules))
	}
}

func TestApplySNAT_EnabledWithNoSubnetInstallsNothing(t *testing.T) {
	fake := knftables.NewFake(knftables.InetFamily, "optigate")
	m := &Manager{nft: fake}
	ctx := context.Background()
	if err := m.EnsureBaseline(ctx); err != nil {
		t.Fatalf("EnsureBaseline: %v", err)
	}
	if err := m.ApplySNAT(ctx, SNATConfig{Enabled: true}); err != nil {
		t.Fatalf("ApplySNAT: %v", err)
	}
	if rules := snatRules(t, fake); len(rules) != 0 {
		t.Fatalf("an unscoped masquerade must never be installed, got %d rule(s)", len(rules))
	}
}

func TestApplySNAT_RestartReconverges(t *testing.T) {
	fake := knftables.NewFake(knftables.InetFamily, "optigate")
	m := &Manager{nft: fake}
	ctx := context.Background()
	on := SNATConfig{Enabled: true, Subnets: []string{"192.168.1.0/24"}}

	if err := m.EnsureBaseline(ctx); err != nil {
		t.Fatalf("EnsureBaseline: %v", err)
	}
	if err := m.ApplySNAT(ctx, on); err != nil {
		t.Fatalf("ApplySNAT: %v", err)
	}
	// EnsureBaseline empties the chain; the cache must not claim the rule
	// is still there, or the feature would silently stay off.
	if err := m.EnsureBaseline(ctx); err != nil {
		t.Fatalf("EnsureBaseline (restart): %v", err)
	}
	if err := m.ApplySNAT(ctx, on); err != nil {
		t.Fatalf("ApplySNAT (after restart): %v", err)
	}
	if rules := snatRules(t, fake); len(rules) != 1 {
		t.Fatalf("expected the rule re-installed after a baseline reset, got %d", len(rules))
	}
}

func TestApplySNAT_FailedRunIsNotCached(t *testing.T) {
	fake := knftables.NewFake(knftables.InetFamily, "optigate")
	ctx := context.Background()
	m := &Manager{nft: fake}
	if err := m.EnsureBaseline(ctx); err != nil {
		t.Fatalf("EnsureBaseline: %v", err)
	}
	failing := &Manager{nft: &failingRun{Fake: fake, err: context.DeadlineExceeded}}
	on := SNATConfig{Enabled: true, Subnets: []string{"192.168.1.0/24"}}
	if err := failing.ApplySNAT(ctx, on); err == nil {
		t.Fatal("expected the transaction error to propagate")
	}
	if failing.snatApplied != nil {
		t.Fatal("a failed apply must not be recorded as applied, or it would never be retried")
	}
}
