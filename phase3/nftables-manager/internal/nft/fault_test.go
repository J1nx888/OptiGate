package nft

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"strings"
	"testing"

	"sigs.k8s.io/knftables"

	"github.com/J1nx888/parental_proxy/phase3/gocommon/dockeruser"
	"github.com/J1nx888/parental_proxy/phase3/gocommon/ports"
	"github.com/J1nx888/parental_proxy/phase3/nftables-manager/internal/policy"
)

// baselineRules is the redirect ruleset a Manager with the default DNS
// port builds: what these tests count the prerouting chain against.
var baselineRules = (&Manager{}).baselineRules()

// Fault-injection coverage for the "partial nftables failure" scenario:
// knftables' own Run() is documented as atomic (all-or-nothing), so a
// failure can never leave the KERNEL in a partial state -- the real
// risk is this PROCESS erroring between ReadActual and ApplyDiffs,
// which the tests below confirm is propagated rather than panicking or
// silently swallowed, so the caller's reconciliation loop
// (cmd/pp-nftables-manager) can log it and simply retry next cycle
// against freshly-read actual state.

// listOnlyFake is a minimal Interface fake for ListElements-only error
// injection. It deliberately does NOT support a working
// NewTransaction/Add/Delete (see failingRun below for why that needs a
// real knftables.Fake instead) -- ReadActual never touches those, so
// this is enough for its tests.
type listOnlyFake struct {
	result map[string][]*knftables.Element
	err    error
}

func (f *listOnlyFake) NewTransaction() *knftables.Transaction                     { return nil }
func (f *listOnlyFake) Run(ctx context.Context, tx *knftables.Transaction) error   { return nil }
func (f *listOnlyFake) Check(ctx context.Context, tx *knftables.Transaction) error { return nil }
func (f *listOnlyFake) ListAll(ctx context.Context) (map[string][]string, error)   { return nil, nil }
func (f *listOnlyFake) List(ctx context.Context, objectType string) ([]string, error) {
	return nil, nil
}
func (f *listOnlyFake) ListRules(ctx context.Context, chain string) ([]*knftables.Rule, error) {
	return nil, nil
}
func (f *listOnlyFake) ListElements(ctx context.Context, objectType, name string) ([]*knftables.Element, error) {
	if f.err != nil {
		return nil, f.err
	}
	return f.result[name], nil
}
func (f *listOnlyFake) ListCounters(ctx context.Context) ([]*knftables.Counter, error) {
	return nil, nil
}

func TestReadActual_PropagatesListElementsError(t *testing.T) {
	m := &Manager{nft: &listOnlyFake{err: errors.New("kernel unreachable")}}
	if _, err := m.ReadActual(context.Background()); err == nil {
		t.Fatal("expected ReadActual to propagate the list error, got nil")
	}
}

func TestReadActual_ReturnsAllFiveSetsEvenWhenEmpty(t *testing.T) {
	m := &Manager{nft: &listOnlyFake{result: map[string][]*knftables.Element{}}}
	actual, err := m.ReadActual(context.Background())
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	for _, name := range allManagedSets {
		if _, ok := actual[name]; !ok {
			t.Errorf("expected actual to have an (empty) entry for %s", name)
		}
	}
}

func TestReadActual_SkipsElementsWithNoKey(t *testing.T) {
	// A defensive case: an Element with an empty Key must not panic on
	// el.Key[0].
	m := &Manager{nft: &listOnlyFake{result: map[string][]*knftables.Element{
		"authenticated_v4": {{Key: nil}, {Key: []string{"192.168.1.21"}}},
	}}}
	actual, err := m.ReadActual(context.Background())
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if got := actual[policy.SetAuthenticated]; len(got) != 1 || got[0] != "192.168.1.21" {
		t.Fatalf("expected only the well-formed element, got %v", got)
	}
}

// failingRun wraps a REAL knftables.Fake (sigs.k8s.io/knftables's own
// in-memory test double -- so NewTransaction/Add/Delete all work
// correctly against real internal table state) but forces Run() to
// fail. This is how ApplyDiffs' error-propagation path is tested: a
// hand-rolled bare fake's Transaction panics on Add/Delete
// (Transaction.validate() dereferences internal wiring that only a
// genuine Interface implementation -- Fake included -- sets up when
// NewTransaction() is called), so the Run-side failure has to be
// injected by wrapping a real, working Fake instead.
type failingRun struct {
	*knftables.Fake
	err error
}

func (f *failingRun) Run(ctx context.Context, tx *knftables.Transaction) error {
	return f.err
}

func TestApplyDiffs_PropagatesTransactionError(t *testing.T) {
	m := &Manager{nft: &failingRun{
		Fake: knftables.NewFake(knftables.InetFamily, "optigate"),
		err:  errors.New("boom"),
	}}
	diffs := map[policy.SetName]policy.SetDiff{
		policy.SetAuthenticated: {Add: []string{"192.168.1.21"}},
	}
	if err := m.ApplyDiffs(context.Background(), diffs); err == nil {
		t.Fatal("expected ApplyDiffs to propagate the transaction error, got nil")
	}
}

func TestApplyDiffs_EmptyDiffsNeverCallsRun(t *testing.T) {
	// If ApplyDiffs called Run for an empty diff set, this would return
	// the deliberately-wrong error below -- passing proves it
	// short-circuited instead.
	m := &Manager{nft: &failingRun{
		Fake: knftables.NewFake(knftables.InetFamily, "optigate"),
		err:  errors.New("Run must not be called for an empty diff"),
	}}
	if err := m.ApplyDiffs(context.Background(), map[policy.SetName]policy.SetDiff{}); err != nil {
		t.Fatalf("expected no error for empty diffs, got %v", err)
	}
}

// TestEnsureBaselineThenApplyDiffs_AgainstFake is a genuine end-to-end
// check using knftables' own in-memory Fake -- no CAP_NET_ADMIN or real
// kernel needed, so it runs as a normal `go test`. This complements
// (doesn't replace) the live --cap-add=NET_ADMIN container
// verification recorded in this module's README and commit history --
// that proved the real kernel behaves this way; this proves the Go
// logic driving it does too, fast enough to run on every change.
func TestEnsureBaselineThenApplyDiffs_AgainstFake(t *testing.T) {
	fake := knftables.NewFake(knftables.InetFamily, "optigate")
	m := &Manager{nft: fake}
	ctx := context.Background()

	if err := m.EnsureBaseline(ctx); err != nil {
		t.Fatalf("EnsureBaseline: %v", err)
	}

	actual, err := m.ReadActual(ctx)
	if err != nil {
		t.Fatalf("ReadActual (initial): %v", err)
	}
	for _, name := range allManagedSets {
		if len(actual[name]) != 0 {
			t.Fatalf("expected set %s to start empty, got %v", name, actual[name])
		}
	}

	desired := policy.DesiredPolicy{
		Authenticated: []string{"192.168.1.21"},
		Bump:          []string{"192.168.1.21"}, // composes with Authenticated, not exclusive with it
	}
	resolved, conflicts := policy.ResolveConflicts(desired)
	if len(conflicts) != 0 {
		t.Fatalf("expected no conflicts, got %+v", conflicts)
	}
	diffs := policy.Reconcile(resolved, actual)
	if err := m.ApplyDiffs(ctx, diffs); err != nil {
		t.Fatalf("ApplyDiffs: %v", err)
	}

	actual2, err := m.ReadActual(ctx)
	if err != nil {
		t.Fatalf("ReadActual (after apply): %v", err)
	}
	if got := actual2[policy.SetAuthenticated]; len(got) != 1 || got[0] != "192.168.1.21" {
		t.Fatalf("expected 192.168.1.21 in authenticated_v4, got %v", got)
	}
	if got := actual2[policy.SetBump]; len(got) != 1 || got[0] != "192.168.1.21" {
		t.Fatalf("expected 192.168.1.21 in bump_v4 too (composes with authenticated_v4), got %v", got)
	}

	// Re-reconcile against unchanged desired state -- must be a no-op.
	if diffs2 := policy.Reconcile(resolved, actual2); len(diffs2) != 0 {
		t.Fatalf("expected no diffs on unchanged desired state, got %+v", diffs2)
	}
}

// TestEnsureBaseline_IsIdempotentAcrossRepeatedCalls covers the
// scenario EnsureBaseline's own doc comment calls out: this process
// restarting under systemd's Restart=on-failure must not duplicate the
// prerouting chain's redirect rules on every restart. Without the
// Flush() fix, a second EnsureBaseline call would append a second copy
// of every rule (knftables' Add() always appends a Rule rather than
// deduplicating it by content, unlike tables/sets/chains).
func TestEnsureBaseline_IsIdempotentAcrossRepeatedCalls(t *testing.T) {
	fake := knftables.NewFake(knftables.InetFamily, "optigate")
	m := &Manager{nft: fake}
	ctx := context.Background()

	if err := m.EnsureBaseline(ctx); err != nil {
		t.Fatalf("EnsureBaseline (first call): %v", err)
	}
	rulesAfterFirst, err := fake.ListRules(ctx, "prerouting")
	if err != nil {
		t.Fatalf("ListRules (after first call): %v", err)
	}
	if len(rulesAfterFirst) != len(baselineRules) {
		t.Fatalf("expected %d rules after the first EnsureBaseline, got %d",
			len(baselineRules), len(rulesAfterFirst))
	}

	if err := m.EnsureBaseline(ctx); err != nil {
		t.Fatalf("EnsureBaseline (second call, simulating a restart): %v", err)
	}
	rulesAfterSecond, err := fake.ListRules(ctx, "prerouting")
	if err != nil {
		t.Fatalf("ListRules (after second call): %v", err)
	}
	if len(rulesAfterSecond) != len(baselineRules) {
		t.Fatalf("expected still exactly %d rules after a second EnsureBaseline call (simulating "+
			"a process restart), got %d -- rules were duplicated instead of re-converged",
			len(baselineRules), len(rulesAfterSecond))
	}
}

// TestTeardown_RemovesTheTableEnsureBaselineCreated confirms Teardown
// actually removes what EnsureBaseline created -- without it, SIGTERM
// would leave the optigate table (and every baseline redirect rule in
// it) active in the kernel with the managing process gone. Checks at
// the same Fake-interface level TestEnsureBaseline_IsIdempotentAcrossRepeatedCalls
// already verifies creation at.
func TestTeardown_RemovesTheTableEnsureBaselineCreated(t *testing.T) {
	fake := knftables.NewFake(knftables.InetFamily, "optigate")
	m := &Manager{nft: fake}
	ctx := context.Background()

	if err := m.EnsureBaseline(ctx); err != nil {
		t.Fatalf("EnsureBaseline: %v", err)
	}
	if _, err := fake.ListRules(ctx, "prerouting"); err != nil {
		t.Fatalf("ListRules after EnsureBaseline should succeed (table should exist): %v", err)
	}

	if err := m.Teardown(ctx); err != nil {
		t.Fatalf("Teardown: %v", err)
	}

	if _, err := fake.ListRules(ctx, "prerouting"); err == nil {
		t.Fatal("expected ListRules to fail after Teardown (table should be gone), but it succeeded")
	} else if !knftables.IsNotFound(err) {
		t.Fatalf("expected a not-found error after Teardown, got: %v", err)
	}
}

// TestTeardown_ToleratesATableThatWasNeverCreated confirms Teardown is
// safe to call unconditionally -- e.g. this process exiting via SIGTERM
// before EnsureBaseline ever ran -- rather than requiring callers to
// track whether the baseline actually got established first.
func TestTeardown_ToleratesATableThatWasNeverCreated(t *testing.T) {
	fake := knftables.NewFake(knftables.InetFamily, "optigate")
	m := &Manager{nft: fake}

	if err := m.Teardown(context.Background()); err != nil {
		t.Fatalf("Teardown on a never-created table should be a no-op, not an error: %v", err)
	}
}

// TestBaselineRules_RedirectsDNSOverTLS guards against a DNS-tier
// bypass: without a port-853 rule, baselineRules only touches port 53,
// so a device with DNS-over-TLS enabled (e.g. Android's one-tap
// Settings > Private DNS) resolves every domain over an encrypted
// TCP/853 session this project never sees at all, bypassing every
// domain/category/schedule/SafeSearch rule. Checks at the Go-slice
// level so a future accidental removal of these two lines is caught
// here.
func TestBaselineRules_RedirectsDNSOverTLS(t *testing.T) {
	want := []string{
		fmt.Sprintf("ip saddr @authenticated_v4 tcp dport 853 redirect to :%d", ports.Resolver),
		fmt.Sprintf("ip saddr @unauthenticated_v4 tcp dport 853 redirect to :%d", ports.Resolver),
	}
	for _, w := range want {
		found := false
		for _, r := range baselineRules {
			if r == w {
				found = true
				break
			}
		}
		if !found {
			t.Errorf("expected baselineRules to contain %q (DNS-over-TLS redirect), it did not -- full ruleset: %v", w, baselineRules)
		}
	}
}

// TestEnsureBaseline_InstallsDNSOverTLSRedirect_AgainstFake is the
// stronger, end-to-end version of the test above: confirms
// EnsureBaseline actually installs both port-853 rules into the real
// prerouting chain (via knftables' own in-memory Fake), not just that
// the Go source slice happens to contain the right strings.
// TestBaselineRules_MarkForwardableTraffic guards the ct-mark rules
// documented on baselineRules and package dockeruser:
// without them, bypass_v4 and authenticated_v4 devices' ordinary
// (non-redirected) traffic has no way to signal "this connection is
// allowed to actually leave the box" to the separate DOCKER-USER
// exception rule, so it gets silently dropped by Docker's own FORWARD
// chain policy even though nftables-manager's own table never intended
// to block it.
func TestBaselineRules_MarkForwardableTraffic(t *testing.T) {
	want := []string{
		"ip saddr @bypass_v4 ct mark set 0x1 return",
		"ip saddr @authenticated_v4 ct mark set 0x1",
	}
	for _, w := range want {
		found := false
		for _, r := range baselineRules {
			if r == w {
				found = true
				break
			}
		}
		if !found {
			t.Errorf("expected baselineRules to contain %q (forwarding ct mark), it did not -- full ruleset: %v", w, baselineRules)
		}
	}
}

// TestEnsureBaseline_PrunesLegacyRenamedTable covers the cleanup for a
// pre-rename version of this binary leaving an `inet parental_proxy`
// table in the kernel, registered at the same prerouting/dstnat hook as
// the current `inet optigate` table, with stale device-set membership
// that would silently shadow the live policy. EnsureBaseline must
// delete every legacyTableNames table before building the current one.
func TestEnsureBaseline_PrunesLegacyRenamedTable(t *testing.T) {
	ctx := context.Background()
	optigateFake := knftables.NewFake(knftables.InetFamily, "optigate")
	legacyFake := knftables.NewFake(knftables.InetFamily, "parental_proxy")

	// Stand up the legacy table the way the old binary would have.
	seed := legacyFake.NewTransaction()
	seed.Add(&knftables.Table{})
	seed.Add(&knftables.Chain{Name: "prerouting"})
	if err := legacyFake.Run(ctx, seed); err != nil {
		t.Fatalf("seeding legacy table: %v", err)
	}
	if chains, err := legacyFake.List(ctx, "chains"); err != nil || len(chains) == 0 {
		t.Fatalf("legacy table should exist before prune (chains=%v err=%v)", chains, err)
	}

	m := &Manager{nft: optigateFake, legacyNfts: map[string]knftables.Interface{"parental_proxy": legacyFake}}
	if err := m.EnsureBaseline(ctx); err != nil {
		t.Fatalf("EnsureBaseline: %v", err)
	}

	if _, err := legacyFake.List(ctx, "chains"); err == nil || !knftables.IsNotFound(err) {
		t.Errorf("legacy table inet parental_proxy should be gone after EnsureBaseline, got err=%v", err)
	}
	if _, err := optigateFake.List(ctx, "chains"); err != nil {
		t.Errorf("current table inet optigate should exist after EnsureBaseline, got err=%v", err)
	}

	// Second call is a no-op, not an error (legacy table already gone).
	if err := m.EnsureBaseline(ctx); err != nil {
		t.Errorf("second EnsureBaseline after prune should not error: %v", err)
	}
}

// TestBaselineRules_DropsQUICForBumpDevices guards against an
// HTTPS-interception bypass: a browser that switches to HTTP-3 over
// QUIC (udp/443) after its first TCP request and never comes back would
// have every per-domain/per-path/per-show rule Squid enforces silently
// skipped. baselineRules must drop udp/443 for bump_v4 so the browser
// falls back to tcp/443 (which the redirect rule then bumps). Scoped to
// bump_v4 only -- a DNS-tier device's QUIC is fine.
func TestBaselineRules_DropsQUICForBumpDevices(t *testing.T) {
	const want = "ip saddr @bump_v4 udp dport 443 drop"
	found := false
	for _, r := range baselineRules {
		if r == want {
			found = true
		}
		if strings.Contains(r, "udp dport 443") && strings.Contains(r, "drop") && !strings.Contains(r, "@bump_v4") {
			t.Errorf("udp/443 drop leaked onto a non-bump_v4 rule: %q", r)
		}
	}
	if !found {
		t.Errorf("expected baselineRules to contain %q, it did not -- full ruleset: %v", want, baselineRules)
	}
}

// TestBaselineRules_QUICDropComesAfterSelfIPReturn confirms the udp/443
// self-IP carve-out (present only when selfIP is set) precedes the
// udp/443 drop, exactly as the tcp rules are ordered -- a drop is
// terminal, so a "return" for traffic to the box's own address is
// useless after it.
func TestBaselineRules_QUICDropComesAfterSelfIPReturn(t *testing.T) {
	m := &Manager{selfIP: "192.168.1.200"}
	rules := m.baselineRules()
	returnIdx, dropIdx := -1, -1
	for i, r := range rules {
		switch r {
		case "ip saddr @bump_v4 ip daddr 192.168.1.200 udp dport 443 return":
			returnIdx = i
		case "ip saddr @bump_v4 udp dport 443 drop":
			dropIdx = i
		}
	}
	if returnIdx == -1 || dropIdx == -1 {
		t.Fatalf("expected both the udp/443 self-IP return and the udp/443 drop -- full ruleset: %v", rules)
	}
	if returnIdx >= dropIdx {
		t.Errorf("udp/443 self-IP return (index %d) must come before the udp/443 drop (index %d)", returnIdx, dropIdx)
	}
}

// TestBaselineRules_OmitsSelfIPExceptionWhenNotConfigured confirms a
// Manager with no selfIP (every existing test's plain Manager{}, and the
// package-level `baselineRules` var itself) gets no destination-IP-scoped
// rules at all -- the self-IP exception must never apply itself
// silently just because a Manager exists.
func TestBaselineRules_OmitsSelfIPExceptionWhenNotConfigured(t *testing.T) {
	m := &Manager{}
	for _, r := range m.baselineRules() {
		if strings.Contains(r, "ip daddr") {
			t.Errorf("expected no destination-IP-scoped rule with selfIP unset, found %q", r)
		}
	}
}

// TestBaselineRules_InstallsSelfIPExceptionForBumpV4Only confirms: with
// selfIP configured, both bump_v4 redirect ports (80 and 443) get a
// matching "ip daddr <selfIP> ... return" exception, and -- just as
// important -- neither authenticated_v4 nor unauthenticated_v4 gets any
// destination-IP-scoped rule at all, since they don't share bump_v4's
// specific Squid-redirect problem this exists for. quarantine_v4 has its
// own exception, covered by the TestQuarantineRules tests.
func TestBaselineRules_InstallsSelfIPExceptionForBumpV4Only(t *testing.T) {
	m := &Manager{selfIP: "192.168.1.200"}
	rules := m.baselineRules()

	want := []string{
		"ip saddr @bump_v4 ip daddr 192.168.1.200 tcp dport 80 return",
		"ip saddr @bump_v4 ip daddr 192.168.1.200 tcp dport 443 return",
	}
	for _, w := range want {
		found := false
		for _, r := range rules {
			if r == w {
				found = true
				break
			}
		}
		if !found {
			t.Errorf("expected baselineRules to contain %q, it did not -- full ruleset: %v", w, rules)
		}
	}
	for _, r := range rules {
		if strings.Contains(r, "ip daddr") && !strings.Contains(r, "@bump_v4") && !strings.Contains(r, "@quarantine_v4") {
			t.Errorf("self-IP exception leaked onto a rule for another set: %q", r)
		}
	}
}

// TestQuarantineRules_ReachOnlyThePagesAndDNS pins the whole of what a
// quarantined device may do (internal #174): the box's own tcp 80 and 443,
// plain DNS redirected to Technitium, and nothing else. A rule added here
// widens what a paused device can reach, so the list is exact.
func TestQuarantineRules_ReachOnlyThePagesAndDNS(t *testing.T) {
	m := &Manager{selfIP: "192.168.1.200", dnsRedirectPort: 5354}
	want := []string{
		"ip saddr @quarantine_v4 ip daddr 192.168.1.200 tcp dport 80 return",
		"ip saddr @quarantine_v4 ip daddr 192.168.1.200 tcp dport 443 return",
		"ip saddr @quarantine_v4 udp dport 53 redirect to :5354",
		"ip saddr @quarantine_v4 tcp dport 53 redirect to :5354",
		"ip saddr @quarantine_v4 counter drop",
	}

	var got []string
	for _, r := range m.baselineRules() {
		if strings.Contains(r, "ip saddr @quarantine_v4") {
			got = append(got, r)
		}
	}

	if strings.Join(got, "\n") != strings.Join(want, "\n") {
		t.Errorf("quarantine_v4 rules:\n got %q\nwant %q", got, want)
	}
}

// TestQuarantineRules_DropIsTheLastRule: the drop is terminal, so an
// exception after it never fires, and a rule for another set after it
// would be skipped for no reason a reader could see.
func TestQuarantineRules_DropIsTheLastRule(t *testing.T) {
	for _, m := range []*Manager{{}, {selfIP: "192.168.1.200"}} {
		rules := m.baselineRules()
		if last := rules[len(rules)-1]; last != "ip saddr @quarantine_v4 counter drop" {
			t.Errorf("selfIP %q: last prerouting rule is %q, want the quarantine drop", m.selfIP, last)
		}
	}
}

// TestQuarantineRules_NothingOpensWithoutSelfIP: with no known address
// for the box there is no page to reach, so a quarantined device keeps
// the old behaviour exactly: one rule, the drop, and no DNS.
func TestQuarantineRules_NothingOpensWithoutSelfIP(t *testing.T) {
	var got []string
	for _, r := range (&Manager{}).baselineRules() {
		if strings.Contains(r, "@quarantine_v4") && !strings.Contains(r, "!= @quarantine_v4") {
			got = append(got, r)
		}
	}

	if len(got) != 1 || got[0] != "ip saddr @quarantine_v4 counter drop" {
		t.Errorf("without selfIP, quarantine_v4 rules = %q, want only the drop", got)
	}
}

// TestQuarantineRules_NeverTheAdminPortOrAForwardMark: 8787 is the
// admin interface, and `ct mark set 0x1` is what lets a connection be
// forwarded (see dockerUserRule). Neither may ever appear on
// a quarantine_v4 rule.
func TestQuarantineRules_NeverTheAdminPortOrAForwardMark(t *testing.T) {
	for _, r := range (&Manager{selfIP: "192.168.1.200"}).baselineRules() {
		if !strings.Contains(r, "ip saddr @quarantine_v4") {
			continue
		}
		if strings.Contains(r, "8787") || strings.Contains(r, "ct mark") || strings.Contains(r, "accept") {
			t.Errorf("quarantine_v4 rule opens more than the pages and DNS: %q", r)
		}
	}
}

// TestBaselineRules_SelfIPExceptionComesBeforeTheRedirectItGuards is a
// regression test for the one detail that actually makes the fix work:
// nftables evaluates a base chain's rules in order and a redirect is a
// terminating verdict, so the "return" exception is USELESS if it
// doesn't appear before "redirect to :3129"/":3130" in the slice --
// EnsureBaseline adds rules to the kernel in exactly this order (see
// its own doc comment), so slice order here IS kernel rule order.
func TestBaselineRules_SelfIPExceptionComesBeforeTheRedirectItGuards(t *testing.T) {
	m := &Manager{selfIP: "192.168.1.200"}
	rules := m.baselineRules()

	exceptionIdx, redirect80Idx, redirect443Idx := -1, -1, -1
	for i, r := range rules {
		switch r {
		case "ip saddr @bump_v4 ip daddr 192.168.1.200 tcp dport 80 return":
			exceptionIdx = i
		case "ip saddr @bump_v4 tcp dport 80 redirect to :3129":
			redirect80Idx = i
		case "ip saddr @bump_v4 tcp dport 443 redirect to :3130":
			redirect443Idx = i
		}
	}
	if exceptionIdx == -1 || redirect80Idx == -1 || redirect443Idx == -1 {
		t.Fatalf("one of the expected rules was missing entirely -- full ruleset: %v", rules)
	}
	if exceptionIdx >= redirect80Idx || exceptionIdx >= redirect443Idx {
		t.Errorf("self-IP exception (index %d) must come before both bump_v4 redirects "+
			"(80 at %d, 443 at %d) or it can never fire", exceptionIdx, redirect80Idx, redirect443Idx)
	}
}

// TestEnsureDockerUserException_NilManagerIsANoOp covers a Manager built
// directly (every test above does this, and any future caller that only
// needs the "optigate" side) rather than via New() -- dockerUser
// is nil in that case, and EnsureBaseline must not panic calling into it.
func TestEnsureDockerUserException_NilManagerIsANoOp(t *testing.T) {
	fake := knftables.NewFake(knftables.InetFamily, "optigate")
	m := &Manager{nft: fake}
	if err := m.EnsureBaseline(context.Background()); err != nil {
		t.Fatalf("EnsureBaseline with a nil dockerUser: %v", err)
	}
}

// TestEnsureDockerUserException_MissingChainIsANoOp covers the case
// documented on dockeruser.Exception: DOCKER-USER not existing at
// all (most likely because Docker's own iptables/nftables management is
// disabled) must be logged, not treated as a fatal error -- there's no
// drop policy to work around in that case.
func TestEnsureDockerUserException_MissingChainIsANoOp(t *testing.T) {
	fake := knftables.NewFake(knftables.InetFamily, "optigate")
	dockerFake := knftables.NewFake(knftables.IPv4Family, "filter")
	// Deliberately never add a DOCKER-USER chain to dockerFake.
	m := &Manager{nft: fake, dockerUser: dockeruser.New(dockerFake, dockerUserRule, dockerUserComment)}
	if err := m.EnsureBaseline(context.Background()); err != nil {
		t.Fatalf("EnsureBaseline with no DOCKER-USER chain present: %v", err)
	}
}

// TestEnsureDockerUserException_InsertsExactlyOneAcceptRule_AgainstFake
// is the real end-to-end check: given a DOCKER-USER chain that already
// exists (simulating what Docker itself creates at daemon startup,
// independent of this project), EnsureBaseline must insert exactly one
// rule accepting ct-marked traffic, tagged with dockerUserComment so a
// later call can find and replace it.
func TestEnsureDockerUserException_InsertsExactlyOneAcceptRule_AgainstFake(t *testing.T) {
	fake := knftables.NewFake(knftables.InetFamily, "optigate")
	dockerFake := knftables.NewFake(knftables.IPv4Family, "filter")
	ctx := context.Background()

	// Simulate Docker having already created its own chain (and, as
	// Docker itself would, some rule of its own already in it -- this
	// project must never touch that rule).
	setupTx := dockerFake.NewTransaction()
	setupTx.Add(&knftables.Table{})
	setupTx.Add(&knftables.Chain{Name: "DOCKER-USER"})
	setupTx.Add(&knftables.Rule{Chain: "DOCKER-USER", Rule: "iifname \"docker0\" accept"})
	if err := dockerFake.Run(ctx, setupTx); err != nil {
		t.Fatalf("simulating Docker's own DOCKER-USER setup: %v", err)
	}

	m := &Manager{nft: fake, dockerUser: dockeruser.New(dockerFake, dockerUserRule, dockerUserComment)}
	if err := m.EnsureBaseline(ctx); err != nil {
		t.Fatalf("EnsureBaseline: %v", err)
	}

	rules, err := dockerFake.ListRules(ctx, "DOCKER-USER")
	if err != nil {
		t.Fatalf("ListRules: %v", err)
	}
	if len(rules) != 2 {
		t.Fatalf("expected 2 rules in DOCKER-USER (Docker's own + ours), got %d: %+v", len(rules), rules)
	}
	var ours, dockersOwnStillPresent bool
	for _, r := range rules {
		if r.Rule == "ct mark 0x1 counter accept" && r.Comment != nil && *r.Comment == dockerUserComment {
			ours = true
		}
		if r.Rule == "iifname \"docker0\" accept" {
			dockersOwnStillPresent = true
		}
	}
	if !ours {
		t.Errorf("expected our ct-mark accept rule in DOCKER-USER, got %+v", rules)
	}
	if !dockersOwnStillPresent {
		t.Errorf("expected Docker's own pre-existing rule to survive untouched, got %+v", rules)
	}
}

// TestEnsureDockerUserException_IsIdempotentAcrossRepeatedCalls mirrors
// TestEnsureBaseline_IsIdempotentAcrossRepeatedCalls for the DOCKER-USER
// side: a restart must replace our one rule, not accumulate a duplicate
// copy of it every time, while still never touching anyone else's rules
// in that shared chain.
func TestEnsureDockerUserException_IsIdempotentAcrossRepeatedCalls(t *testing.T) {
	fake := knftables.NewFake(knftables.InetFamily, "optigate")
	dockerFake := knftables.NewFake(knftables.IPv4Family, "filter")
	ctx := context.Background()

	setupTx := dockerFake.NewTransaction()
	setupTx.Add(&knftables.Table{})
	setupTx.Add(&knftables.Chain{Name: "DOCKER-USER"})
	if err := dockerFake.Run(ctx, setupTx); err != nil {
		t.Fatalf("simulating Docker's own DOCKER-USER setup: %v", err)
	}

	m := &Manager{nft: fake, dockerUser: dockeruser.New(dockerFake, dockerUserRule, dockerUserComment)}
	if err := m.EnsureBaseline(ctx); err != nil {
		t.Fatalf("EnsureBaseline (first call): %v", err)
	}
	if err := m.EnsureBaseline(ctx); err != nil {
		t.Fatalf("EnsureBaseline (second call, simulating a restart): %v", err)
	}

	rules, err := dockerFake.ListRules(ctx, "DOCKER-USER")
	if err != nil {
		t.Fatalf("ListRules: %v", err)
	}
	if len(rules) != 1 {
		t.Fatalf("expected exactly 1 rule after two EnsureBaseline calls, got %d (duplicated instead of replaced): %+v", len(rules), rules)
	}
}

func TestEnsureBaseline_InstallsDNSOverTLSRedirect_AgainstFake(t *testing.T) {
	fake := knftables.NewFake(knftables.InetFamily, "optigate")
	m := &Manager{nft: fake}
	ctx := context.Background()

	if err := m.EnsureBaseline(ctx); err != nil {
		t.Fatalf("EnsureBaseline: %v", err)
	}

	rules, err := fake.ListRules(ctx, "prerouting")
	if err != nil {
		t.Fatalf("ListRules: %v", err)
	}

	wantAuth := fmt.Sprintf("ip saddr @authenticated_v4 tcp dport 853 redirect to :%d", ports.Resolver)
	wantUnauth := fmt.Sprintf("ip saddr @unauthenticated_v4 tcp dport 853 redirect to :%d", ports.Resolver)
	var gotAuth, gotUnauth bool
	for _, r := range rules {
		switch r.Rule {
		case wantAuth:
			gotAuth = true
		case wantUnauth:
			gotUnauth = true
		}
	}
	if !gotAuth {
		t.Errorf("expected the real prerouting chain to contain %q after EnsureBaseline, it did not", wantAuth)
	}
	if !gotUnauth {
		t.Errorf("expected the real prerouting chain to contain %q after EnsureBaseline, it did not", wantUnauth)
	}
}

// TestRepairBaseline_RebuildsAWipedTableAndLeavesAnIntactOneAlone covers
// internal #48: the baseline was only ever created at startup, so a table wiped
// by something outside this process stayed gone.
func TestRepairBaseline_RebuildsAWipedTableAndLeavesAnIntactOneAlone(t *testing.T) {
	fake := knftables.NewFake(knftables.InetFamily, "optigate")
	m := &Manager{nft: fake}
	ctx := context.Background()
	if err := m.EnsureBaseline(ctx); err != nil {
		t.Fatalf("EnsureBaseline: %v", err)
	}

	repaired, err := m.RepairBaseline(ctx)
	if err != nil || repaired {
		t.Fatalf("an intact baseline must be left alone, got repaired=%v err=%v", repaired, err)
	}

	tx := fake.NewTransaction()
	tx.Delete(&knftables.Table{})
	if err := fake.Run(ctx, tx); err != nil {
		t.Fatalf("delete table: %v", err)
	}

	repaired, err = m.RepairBaseline(ctx)
	if err != nil || !repaired {
		t.Fatalf("a wiped table must be rebuilt, got repaired=%v err=%v", repaired, err)
	}
	rules, err := fake.ListRules(ctx, "prerouting")
	if err != nil || len(rules) != len(m.baselineRules()) {
		t.Fatalf("expected %d prerouting rules after repair, got %d (err %v)", len(m.baselineRules()), len(rules), err)
	}
}

// TestEnsureBaseline_ContainsUnauthenticatedAndQuarantinedForwarding covers
// internal #59: forward containment must not depend on Docker's FORWARD policy.
func TestEnsureBaseline_ContainsUnauthenticatedAndQuarantinedForwarding(t *testing.T) {
	fake := knftables.NewFake(knftables.InetFamily, "optigate")
	m := &Manager{nft: fake}
	ctx := context.Background()
	if err := m.EnsureBaseline(ctx); err != nil {
		t.Fatalf("EnsureBaseline: %v", err)
	}
	rules, err := fake.ListRules(ctx, containChain)
	if err != nil {
		t.Fatalf("ListRules(%s): %v", containChain, err)
	}
	got := make([]string, 0, len(rules))
	for _, r := range rules {
		got = append(got, r.Rule)
	}
	for _, want := range []string{
		"ip saddr @unauthenticated_v4 counter drop",
		"ip saddr @quarantine_v4 counter drop",
		"ip saddr @unseen_v4 ct mark != 0x1 counter drop",
	} {
		found := false
		for _, g := range got {
			if g == want {
				found = true
			}
		}
		if !found {
			t.Fatalf("expected forward containment rule %q, got %v", want, got)
		}
	}
}

// internal #823: a site's HTTPS on another port reached the internet with no
// rule applied. Only decrypted devices are refused it, and never to the
// home's own addresses.
func TestContainRules_RefuseDecryptedDevicesHTTPSOnOtherPorts(t *testing.T) {
	var got []string
	for _, rule := range containRules {
		if strings.Contains(rule, "@bump_v4") {
			got = append(got, rule)
		}
	}

	want := []string{
		"ip saddr @bump_v4 ip daddr != @lan_v4 tcp dport { 2053, 2083, 2087, 2096, 8443 } counter reject with tcp reset",
		"ip saddr @bump_v4 ip daddr != @lan_v4 udp dport { 2053, 2083, 2087, 2096, 8443 } counter reject with icmpx port-unreachable",
	}
	if !slices.Equal(got, want) {
		t.Errorf("got %q, want %q", got, want)
	}
}

// internal #463: the sets are interval sets without auto-merge, so a network
// replaced by an overlapping one within one poll is refused unless the
// old element goes first. Every Remove, in every set, must come before
// any Add in the one transaction.
func TestApplyDiffs_QueuesEveryRemoveBeforeAnyAdd(t *testing.T) {
	fake := knftables.NewFake(knftables.InetFamily, "optigate")
	m := &Manager{nft: fake}
	ctx := context.Background()
	if err := m.EnsureBaseline(ctx); err != nil {
		t.Fatalf("EnsureBaseline: %v", err)
	}
	seed := map[policy.SetName]policy.SetDiff{
		policy.SetPinExpected:   {Add: []string{"10.1.0.0/16"}},
		policy.SetAuthenticated: {Add: []string{"192.168.1.21"}},
	}
	if err := m.ApplyDiffs(ctx, seed); err != nil {
		t.Fatalf("ApplyDiffs (seed): %v", err)
	}

	diffs := map[policy.SetName]policy.SetDiff{
		policy.SetPinExpected:   {Add: []string{"10.0.0.0/8"}, Remove: []string{"10.1.0.0/16"}},
		policy.SetAuthenticated: {Add: []string{"192.168.1.22"}, Remove: []string{"192.168.1.21"}},
	}
	if err := m.ApplyDiffs(ctx, diffs); err != nil {
		t.Fatalf("ApplyDiffs: %v", err)
	}
	script := fake.LastTransaction.String()
	lastDelete, firstAdd := strings.LastIndex(script, "delete element"), strings.Index(script, "add element")
	if lastDelete < 0 || firstAdd < 0 || lastDelete > firstAdd {
		t.Fatalf("want every delete before any add, got:\n%s", script)
	}
}
