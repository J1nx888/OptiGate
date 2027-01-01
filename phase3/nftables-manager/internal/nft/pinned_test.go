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

func ruleTexts(t *testing.T, fake *knftables.Fake, chain string) []string {
	t.Helper()
	rules, err := fake.ListRules(context.Background(), chain)
	if err != nil {
		t.Fatalf("ListRules(%s): %v", chain, err)
	}
	var out []string
	for _, r := range rules {
		out = append(out, r.Rule)
	}
	return out
}

func guardElements(t *testing.T, fake *knftables.Fake) map[string]string {
	t.Helper()
	elements, err := fake.ListElements(context.Background(), "map", pinGuardMap)
	if err != nil {
		t.Fatalf("ListElements(%s): %v", pinGuardMap, err)
	}
	out := map[string]string{}
	for _, el := range elements {
		out[strings.Join(el.Key, " . ")] = strings.Join(el.Value, " . ")
	}
	return out
}

func TestEnsureBaseline_CreatesThePinningObjects(t *testing.T) {
	fake, _ := baselineFake(t)
	ctx := context.Background()
	for _, set := range []string{pinnedSet, unpinnedSet} {
		if _, err := fake.ListElements(ctx, "set", set); err != nil {
			t.Fatalf("set %s missing: %v", set, err)
		}
	}
	if got := guardElements(t, fake); len(got) != 0 {
		t.Fatalf("the guard must start empty (checks off until ApplyPinning), got %v", got)
	}
	if got := ruleTexts(t, fake, pinCheckChain); !reflect.DeepEqual(got, pinCheckRules) {
		t.Fatalf("check chain = %v", got)
	}
	if got := ruleTexts(t, fake, pinLearnChain); len(got) != 0 {
		t.Fatalf("the learn chain must start empty, got %v", got)
	}
	contain := ruleTexts(t, fake, containChain)
	if len(contain) < len(pinGuardRules) || !reflect.DeepEqual(contain[len(contain)-len(pinGuardRules):], pinGuardRules) {
		t.Fatalf("the guard rules must come after the containment drops, got %v", contain)
	}
}

func TestPinGuardRules_OnlyNewConnectionsFromFilteredDevices(t *testing.T) {
	lan, tunnel := pinGuardRules[0], pinGuardRules[1]
	for _, want := range []string{"ip saddr @authenticated_v4", "ip saddr != @bypass_v4", "ct state new", "vmap @dns_guard"} {
		if !strings.Contains(lan, want) {
			t.Errorf("guard rule %q is missing %q", lan, want)
		}
	}
	for _, want := range []string{"ip saddr @tunnel_pin_v4", "ct state new", "vmap @dns_guard"} {
		if !strings.Contains(tunnel, want) {
			t.Errorf("tunnel guard rule %q is missing %q", tunnel, want)
		}
	}
}

func TestPinCheckRules_RefuseOnlyForEnforcedDevicesAndNeverAnExpectedAddress(t *testing.T) {
	joined := strings.Join(pinCheckRules, "\n")
	for _, verdict := range []string{"drop", "accept"} {
		if strings.Contains(joined, verdict) {
			t.Errorf("the check must never %s:\n%s", verdict, joined)
		}
	}
	record, expected := -1, -1
	for i, rule := range pinCheckRules {
		switch {
		case strings.HasPrefix(rule, "update @dns_unpinned_v4"):
			record = i
		case rule == "ip daddr @dns_expected_v4 return":
			expected = i
		case strings.Contains(rule, "reject"):
			if !strings.HasPrefix(rule, "ip saddr @dns_enforce_v4 ") {
				t.Errorf("a reject for a device not set to block: %q", rule)
			}
			if record < 0 || expected < 0 {
				t.Errorf("a reject before the connection is recorded or the allow-list is checked: %q", rule)
			}
		}
	}
	if record < 0 || expected < 0 {
		t.Fatalf("missing the record or allow-list rule:\n%s", joined)
	}
	for _, want := range []string{"192.168.0.0/16", "tcp . 443", "udp . 443", "update @dns_pinned_v4",
		"reject with tcp reset", "reject with icmpx port-unreachable"} {
		if !strings.Contains(joined, want) {
			t.Errorf("check rules missing %q", want)
		}
	}
}

func TestApplyPinning_ReportInstallsTheLearnRuleAndGuard(t *testing.T) {
	fake, m := baselineFake(t)
	m.dnsRedirectPort = 5360
	if err := m.ApplyPinning(context.Background(), PinningReport, true); err != nil {
		t.Fatalf("ApplyPinning: %v", err)
	}
	learn := ruleTexts(t, fake, pinLearnChain)
	if len(learn) != 2 {
		t.Fatalf("learn chain = %v, want the LAN and tunnel rules", learn)
	}
	for i, set := range []string{"ip daddr @authenticated_v4", "ip daddr @tunnel_pin_v4"} {
		for _, want := range []string{set, "meta l4proto { tcp, udp } th sport 5360", "queue num 134 bypass"} {
			if !strings.Contains(learn[i], want) {
				t.Fatalf("learn rule %q is missing %q", learn[i], want)
			}
		}
	}
	want := map[string]string{"tcp": "jump " + pinCheckChain, "udp": "jump " + pinCheckChain}
	if got := guardElements(t, fake); !reflect.DeepEqual(got, want) {
		t.Fatalf("guard = %v, want %v", got, want)
	}
}

func TestApplyPinning_NoGuardWhileTheLearnerIsDown(t *testing.T) {
	fake, m := baselineFake(t)
	ctx := context.Background()
	if err := m.ApplyPinning(ctx, PinningReport, true); err != nil {
		t.Fatalf("ApplyPinning: %v", err)
	}
	if err := m.ApplyPinning(ctx, PinningReport, false); err != nil {
		t.Fatalf("ApplyPinning: %v", err)
	}
	if got := guardElements(t, fake); len(got) != 0 {
		t.Fatalf("a dead learner must switch the check off, guard = %v", got)
	}
	if got := ruleTexts(t, fake, pinLearnChain); len(got) != 2 {
		t.Fatalf("the learn rules stay (bypass makes them harmless), got %v", got)
	}
}

func TestApplyPinning_OffClearsEverything(t *testing.T) {
	fake, m := baselineFake(t)
	ctx := context.Background()
	if err := m.ApplyPinning(ctx, PinningReport, true); err != nil {
		t.Fatalf("ApplyPinning: %v", err)
	}
	for _, mode := range []string{PinningOff, "enforce-typo", ""} {
		if err := m.ApplyPinning(ctx, mode, true); err != nil {
			t.Fatalf("ApplyPinning(%q): %v", mode, err)
		}
		if got := guardElements(t, fake); len(got) != 0 {
			t.Fatalf("mode %q: guard = %v", mode, got)
		}
		if got := ruleTexts(t, fake, pinLearnChain); len(got) != 0 {
			t.Fatalf("mode %q: learn chain = %v", mode, got)
		}
	}
}

func TestApplyPinning_IsStableAcrossCycles(t *testing.T) {
	fake, m := baselineFake(t)
	ctx := context.Background()
	for i := 0; i < 3; i++ {
		if err := m.ApplyPinning(ctx, PinningReport, true); err != nil {
			t.Fatalf("ApplyPinning: %v", err)
		}
	}
	if got := ruleTexts(t, fake, pinLearnChain); len(got) != 2 {
		t.Fatalf("learn rules duplicated: %v", got)
	}
	if got := guardElements(t, fake); len(got) != 2 {
		t.Fatalf("guard = %v", got)
	}
	if !m.baselineIntact(ctx) {
		t.Fatal("ApplyPinning must leave the baseline intact (or RepairBaseline would reset it every cycle)")
	}
}

func TestPinAddresses_AddsDevicePairs(t *testing.T) {
	fake, m := baselineFake(t)
	ctx := context.Background()
	if err := m.PinAddresses(ctx, "192.168.1.30", []string{"104.18.34.202", "172.64.153.54"}); err != nil {
		t.Fatalf("PinAddresses: %v", err)
	}
	if err := m.PinAddresses(ctx, "192.168.1.30", nil); err != nil {
		t.Fatalf("PinAddresses(nil): %v", err)
	}
	elements, err := fake.ListElements(ctx, "set", pinnedSet)
	if err != nil {
		t.Fatalf("ListElements: %v", err)
	}
	var got []string
	for _, el := range elements {
		got = append(got, strings.Join(el.Key, " . "))
	}
	if len(got) != 2 || !strings.Contains(strings.Join(got, ","), "192.168.1.30 . 104.18.34.202") {
		t.Fatalf("pinned = %v", got)
	}
}

func TestPinAddresses_RestartsTheTimerOfAnAddressItAlreadyHas(t *testing.T) {
	fake, m := baselineFake(t)
	ctx := context.Background()
	for i := 0; i < 2; i++ {
		if err := m.PinAddresses(ctx, "192.168.1.30", []string{"104.18.34.202"}); err != nil {
			t.Fatalf("PinAddresses (round %d): %v", i, err)
		}
	}
	script := fake.LastTransaction.String()
	add := "add element inet optigate dns_pinned_v4 { 192.168.1.30 . 104.18.34.202 }"
	del := "delete element inet optigate dns_pinned_v4 { 192.168.1.30 . 104.18.34.202 }"
	first, middle, last := strings.Index(script, add), strings.Index(script, del), strings.LastIndex(script, add)
	if first < 0 || middle < first || last < middle {
		t.Fatalf("want add, delete, add (fresh timeout) in one transaction, got:\n%s", script)
	}
	elements, _ := fake.ListElements(ctx, "set", pinnedSet)
	if len(elements) != 1 {
		t.Fatalf("pinned = %v", elements)
	}
}

func TestPinFloor_IsADay(t *testing.T) {
	if PinFloor != 24*time.Hour {
		t.Fatalf("PinFloor = %s; the owner set 24h after the first report-only data", PinFloor)
	}
}

func TestRepairBaseline_RecreatesAMissingCheckChain(t *testing.T) {
	fake, m := baselineFake(t)
	ctx := context.Background()
	tx := fake.NewTransaction()
	tx.Flush(&knftables.Chain{Name: pinCheckChain})
	if err := fake.Run(ctx, tx); err != nil {
		t.Fatalf("flush: %v", err)
	}
	repaired, err := m.RepairBaseline(ctx)
	if err != nil || !repaired {
		t.Fatalf("RepairBaseline = %v, %v; want a repair", repaired, err)
	}
	if got := ruleTexts(t, fake, pinCheckChain); !reflect.DeepEqual(got, pinCheckRules) {
		t.Fatalf("check chain not restored: %v", got)
	}
}

// From `nft -j list set` on the smoke-test VM (nft 1.0.6), 2026-09-28.
const unpinnedJSONSample = `{"nftables": [{"metainfo": {"version": "1.0.6", "json_schema_version": 1}},
 {"set": {"family": "inet", "name": "dns_unpinned_v4", "table": "optigate",
  "type": ["ipv4_addr", "ipv4_addr", "inet_proto", "inet_service"], "size": 16384, "flags": ["timeout"], "timeout": 86400,
  "elem": [
   {"elem": {"val": {"concat": ["172.16.0.4", "1.1.1.1", 6, 80]}, "expires": 7198, "counter": {"packets": 5, "bytes": 338}}},
   {"elem": {"val": {"concat": ["172.16.0.4", "1.1.1.1", 6, 443]}, "expires": 7100, "counter": {"packets": 31, "bytes": 4018}}},
   {"elem": {"val": {"concat": ["192.168.1.30", "8.8.8.8", "udp", 443]}, "expires": 60, "counter": {"packets": 2, "bytes": 1}}},
   {"concat": ["192.168.1.31", "9.9.9.9", 6, 443]},
   {"elem": {"val": {"concat": ["192.168.1.32", "9.9.9.9", 1, 0]}, "expires": 1}},
   {"elem": {"val": "not a concat"}}
  ]}}]}`

func TestParseUnpinnedJSON(t *testing.T) {
	got, err := parseUnpinnedJSON([]byte(unpinnedJSONSample))
	if err != nil {
		t.Fatalf("parseUnpinnedJSON: %v", err)
	}
	want := []Unpinned{
		{Device: "172.16.0.4", Destination: "1.1.1.1", Proto: "tcp", Port: 443, Attempts: 31, ExpiresIn: 7100},
		{Device: "172.16.0.4", Destination: "1.1.1.1", Proto: "tcp", Port: 80, Attempts: 5, ExpiresIn: 7198},
		{Device: "192.168.1.30", Destination: "8.8.8.8", Proto: "udp", Port: 443, Attempts: 2, ExpiresIn: 60},
		{Device: "192.168.1.31", Destination: "9.9.9.9", Proto: "tcp", Port: 443},
	}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("got  %+v\nwant %+v", got, want)
	}
}

func TestReadUnpinned_UsesNftJSON(t *testing.T) {
	var args []string
	m := &Manager{nftJSON: func(_ context.Context, a ...string) ([]byte, error) {
		args = a
		return []byte(unpinnedJSONSample), nil
	}}
	got, err := m.ReadUnpinned(context.Background())
	if err != nil || len(got) != 4 {
		t.Fatalf("ReadUnpinned = %v, %v", got, err)
	}
	if strings.Join(args, " ") != "-j list set inet optigate dns_unpinned_v4" {
		t.Fatalf("nft args = %v", args)
	}
	m.nftJSON = func(context.Context, ...string) ([]byte, error) { return nil, errors.New("boom") }
	if _, err := m.ReadUnpinned(context.Background()); err == nil {
		t.Fatal("expected an error")
	}
}
