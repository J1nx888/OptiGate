package nft

import (
	"context"
	"testing"

	"sigs.k8s.io/knftables"
)

// countingNft counts the kernel calls a Manager makes, each of which is
// one nft process on the box (internal #360).
type countingNft struct {
	*knftables.Fake
	calls map[string]int
}

func (c *countingNft) Run(ctx context.Context, tx *knftables.Transaction) error {
	c.calls["Run"]++
	return c.Fake.Run(ctx, tx)
}

func (c *countingNft) ListAll(ctx context.Context) (map[string][]string, error) {
	c.calls["ListAll"]++
	return c.Fake.ListAll(ctx)
}

func (c *countingNft) ListRules(ctx context.Context, chain string) ([]*knftables.Rule, error) {
	c.calls["ListRules"]++
	return c.Fake.ListRules(ctx, chain)
}

func (c *countingNft) ListElements(ctx context.Context, objectType, name string) ([]*knftables.Element, error) {
	c.calls["ListElements"]++
	return c.Fake.ListElements(ctx, objectType, name)
}

func countingBaseline(t *testing.T) (*countingNft, *Manager) {
	t.Helper()
	fake, _ := baselineFake(t)
	counter := &countingNft{Fake: fake, calls: map[string]int{}}
	return counter, &Manager{nft: counter}
}

func TestBaselineIntact_AsksTheKernelTwiceAndReadsNoSetElements(t *testing.T) {
	counter, m := countingBaseline(t)
	if err := m.PinAddresses(context.Background(), "192.168.1.30", []string{"104.18.34.202", "172.64.153.54"}); err != nil {
		t.Fatalf("PinAddresses: %v", err)
	}
	counter.calls = map[string]int{}

	if !m.baselineIntact(context.Background()) {
		t.Fatal("a fresh baseline must be intact")
	}
	if counter.calls["ListAll"] != 1 || counter.calls["ListRules"] != 1 || counter.calls["ListElements"] != 0 {
		t.Fatalf("calls = %v; want one ListAll, one ListRules and no ListElements", counter.calls)
	}
}

func TestBaselineIntact_NoticesEachMissingObject(t *testing.T) {
	var objects []knftables.Object
	for _, name := range baselineSetNames() {
		objects = append(objects, &knftables.Set{Name: name})
	}
	for _, name := range []string{"prerouting", snatChain, containChain, pinLearnChain, pinCheckChain} {
		objects = append(objects, &knftables.Chain{Name: name})
	}
	objects = append(objects, &knftables.Map{Name: pinGuardMap})

	for _, object := range objects {
		fake, m := baselineFake(t)
		tx := fake.NewTransaction()
		tx.Delete(object)
		if err := fake.Run(context.Background(), tx); err != nil {
			t.Fatalf("delete %v: %v", object, err)
		}
		if m.baselineIntact(context.Background()) {
			t.Errorf("baseline reported intact without %v", object)
		}
	}
}

func TestBaselineIntact_NoticesAMissingRule(t *testing.T) {
	for _, chain := range []string{"prerouting", containChain, pinCheckChain} {
		fake, m := baselineFake(t)
		rules, err := fake.ListRules(context.Background(), chain)
		if err != nil || len(rules) == 0 {
			t.Fatalf("ListRules(%s) = %v, %v", chain, rules, err)
		}
		tx := fake.NewTransaction()
		tx.Delete(&knftables.Rule{Chain: chain, Handle: rules[0].Handle})
		if err := fake.Run(context.Background(), tx); err != nil {
			t.Fatalf("delete rule: %v", err)
		}
		if m.baselineIntact(context.Background()) {
			t.Errorf("baseline reported intact with a rule missing from %s", chain)
		}
	}
}

func TestBaselineIntact_FailsWithoutTheTable(t *testing.T) {
	fake, m := baselineFake(t)
	tx := fake.NewTransaction()
	tx.Delete(&knftables.Table{})
	if err := fake.Run(context.Background(), tx); err != nil {
		t.Fatalf("delete table: %v", err)
	}
	if m.baselineIntact(context.Background()) {
		t.Fatal("baseline reported intact with no table")
	}
}

func TestApplyPinning_SkipsAnUnchangedStateWithNothingToRefresh(t *testing.T) {
	ctx := context.Background()
	for _, tc := range []struct {
		mode  string
		alive bool
	}{{PinningOff, true}, {PinningReport, false}} {
		counter, m := countingBaseline(t)
		for i := 0; i < 3; i++ {
			if err := m.ApplyPinning(ctx, tc.mode, tc.alive); err != nil {
				t.Fatalf("ApplyPinning: %v", err)
			}
		}
		if counter.calls["Run"] != 1 {
			t.Errorf("%s alive=%t: %d transactions for an unchanged state, want 1", tc.mode, tc.alive, counter.calls["Run"])
		}
		if err := m.EnsureBaseline(ctx); err != nil {
			t.Fatalf("EnsureBaseline: %v", err)
		}
		before := counter.calls["Run"]
		if err := m.ApplyPinning(ctx, tc.mode, tc.alive); err != nil {
			t.Fatalf("ApplyPinning: %v", err)
		}
		if counter.calls["Run"] != before+1 {
			t.Errorf("%s alive=%t: not written again after EnsureBaseline", tc.mode, tc.alive)
		}
	}
}

func TestApplyPinning_RefreshesTheGuardEveryCycle(t *testing.T) {
	counter, m := countingBaseline(t)
	for i := 0; i < 3; i++ {
		if err := m.ApplyPinning(context.Background(), PinningReport, true); err != nil {
			t.Fatalf("ApplyPinning: %v", err)
		}
	}
	if counter.calls["Run"] != 3 {
		t.Fatalf("%d transactions; the guard's elements expire unless re-added every cycle", counter.calls["Run"])
	}
}

func TestApplyPinning_WritesAChangedState(t *testing.T) {
	fake, m := baselineFake(t)
	ctx := context.Background()
	if err := m.ApplyPinning(ctx, PinningReport, false); err != nil {
		t.Fatalf("ApplyPinning: %v", err)
	}
	if err := m.ApplyPinning(ctx, PinningOff, false); err != nil {
		t.Fatalf("ApplyPinning: %v", err)
	}
	if got := ruleTexts(t, fake, pinLearnChain); len(got) != 0 {
		t.Fatalf("learn chain = %v after switching off", got)
	}
}
