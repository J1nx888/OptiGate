package rules

import (
	"context"
	"net/netip"
	"slices"
	"strings"
	"testing"

	"sigs.k8s.io/knftables"

	"github.com/J1nx888/parental_proxy/phase3/gocommon/dockeruser"
	"github.com/J1nx888/parental_proxy/phase3/tunnel-manager/internal/tunnel"
)

func testNetwork(t *testing.T) tunnel.Network {
	t.Helper()

	n, err := tunnel.NewNetwork("wg0", "eth0", netip.MustParsePrefix("10.214.0.0/24"),
		netip.MustParseAddr("192.168.1.200"), 5354, 51820)
	if err != nil {
		t.Fatalf("NewNetwork: %v", err)
	}

	return n
}

type fakes struct {
	main, guard, filter *knftables.Fake
	firewall            *Firewall
}

// newFakes gives Docker's filter table a DOCKER-USER chain with one rule of
// Docker's own, as the daemon creates it.
func newFakes(t *testing.T) fakes {
	t.Helper()

	f := fakes{
		main:   knftables.NewFake(knftables.IPv4Family, MainTable),
		guard:  knftables.NewFake(knftables.IPv4Family, GuardTable),
		filter: knftables.NewFake(knftables.IPv4Family, "filter"),
	}

	tx := f.filter.NewTransaction()
	tx.Add(&knftables.Table{})
	tx.Add(&knftables.Chain{Name: dockeruser.Chain})
	tx.Add(&knftables.Rule{Chain: dockeruser.Chain, Rule: `iifname "docker0" accept`})

	if err := f.filter.Run(context.Background(), tx); err != nil {
		t.Fatalf("set up DOCKER-USER: %v", err)
	}

	f.firewall = NewFirewall(f.main, f.guard, f.filter)

	return f
}

func chainRules(t *testing.T, nft *knftables.Fake, chain string) []string {
	t.Helper()

	rules, err := nft.ListRules(context.Background(), chain)
	if err != nil {
		t.Fatalf("ListRules(%s): %v", chain, err)
	}

	texts := make([]string, len(rules))
	for i, rule := range rules {
		texts[i] = rule.Rule
	}

	return texts
}

func applied(t *testing.T) fakes {
	t.Helper()

	f := newFakes(t)
	if err := f.firewall.Apply(context.Background(), NewPlan(testNetwork(t), tunnel.Policy{}, tunnel.Home{}, tunnel.Dashboard{})); err != nil {
		t.Fatalf("Apply: %v", err)
	}

	return f
}

func TestATunnelSourceArrivingOnAnyOtherInterfaceThanTheTunnelOrLoopbackIsDropped(t *testing.T) {
	got := chainRules(t, applied(t).main, antiSpoofChain)

	want := `ip saddr 10.214.0.0/24 iifname != { "wg0", "lo" } counter drop`
	if len(got) != 1 || got[0] != want {
		t.Errorf("anti-spoofing = %q, want %q", got, want)
	}
}

func TestEveryRedirectAppliesOnlyToTrafficFromTheTunnel(t *testing.T) {
	got := chainRules(t, applied(t).main, redirectChain)

	if len(got) == 0 {
		t.Fatal("no redirects")
	}

	for _, rule := range got {
		if !strings.HasPrefix(rule, `iifname "wg0" `) {
			t.Errorf("redirect not limited to the tunnel: %q", rule)
		}
	}

	joined := strings.Join(got, "\n")
	for _, want := range []string{"udp dport 53 redirect to :5354", "tcp dport 53 redirect to :5354", "tcp dport 853 redirect to :5354"} {
		if !strings.Contains(joined, want) {
			t.Errorf("missing %q in\n%s", want, joined)
		}
	}
}

func TestTrafficToTheBoxItselfIsNeverSentToTheProxy(t *testing.T) {
	got := chainRules(t, applied(t).main, redirectChain)

	local, proxy := -1, -1
	for i, rule := range got {
		if strings.Contains(rule, "fib daddr type local return") {
			local = i
		}

		if proxy < 0 && strings.Contains(rule, "@"+SetBump) {
			proxy = i
		}
	}

	if local < 0 || proxy < 0 || local > proxy {
		t.Errorf("the local return must come before the bump redirects:\n%s", strings.Join(got, "\n"))
	}
}

func TestTheConntrackMarkIsSetOnlyOnTheOneAcceptedForward(t *testing.T) {
	f := applied(t)

	for _, chain := range []string{antiSpoofChain, redirectChain, inputChain, masqueradeChain} {
		for _, rule := range chainRules(t, f.main, chain) {
			if strings.Contains(rule, "ct mark set") {
				t.Errorf("%s sets the conntrack mark: %q", chain, rule)
			}
		}
	}

	var marking []string
	for _, rule := range chainRules(t, f.main, forwardChain) {
		if strings.Contains(rule, "ct mark set") {
			marking = append(marking, rule)
		}
	}

	want := `iifname "wg0" oifname "eth0" ip saddr @t_allowed ip saddr != @t_blocked ct mark set 0x214 counter accept`
	if len(marking) != 1 || marking[0] != want {
		t.Errorf("marking rules = %q, want only %q", marking, want)
	}
}

func TestADecryptedPhoneIsRefusedHTTPSOnOtherPortsBeforeAnyForwardIsAccepted(t *testing.T) {
	rules := chainRules(t, applied(t).main, forwardChain)
	accept := slices.IndexFunc(rules, func(rule string) bool { return strings.Contains(rule, "ct mark set") })

	for _, want := range []string{
		`iifname "wg0" ip saddr @t_bump tcp dport { 2053, 2083, 2087, 2096, 8443 } counter reject with tcp reset`,
		`iifname "wg0" ip saddr @t_bump udp dport { 2053, 2083, 2087, 2096, 8443 } counter reject with icmp port-unreachable`,
	} {
		if refused := slices.Index(rules, want); refused < 0 || refused > accept {
			t.Errorf("%q is rule %d and the accept %d:\n%s", want, refused, accept, strings.Join(rules, "\n"))
		}
	}
}

func TestPrivateDestinationsAreDroppedBeforeAnyForwardIsAccepted(t *testing.T) {
	got := chainRules(t, applied(t).main, forwardChain)

	if !strings.Contains(got[0], "ip daddr {") || !strings.HasSuffix(got[0], "counter drop") {
		t.Fatalf("the first forward rule isn't the private-range drop: %q", got[0])
	}

	for _, private := range []string{"10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "169.254.0.0/16", "127.0.0.0/8"} {
		if !strings.Contains(got[0], private) {
			t.Errorf("%s is missing from the private-range drop: %q", private, got[0])
		}
	}
}

func TestEverythingElseFromTheTunnelIsDroppedInForwardAndInput(t *testing.T) {
	f := applied(t)

	for _, chain := range []string{forwardChain, inputChain} {
		rules := chainRules(t, f.main, chain)
		found := false

		for _, rule := range rules {
			if rule == `iifname "wg0" counter drop` {
				found = true
			}
		}

		if !found {
			t.Errorf("%s has no final drop for the tunnel:\n%s", chain, strings.Join(rules, "\n"))
		}
	}
}

func TestInputAcceptsOnlyTheResolverTheKidsPageAndPingAndMarksWhatItAccepts(t *testing.T) {
	got := chainRules(t, applied(t).main, inputChain)

	want := []string{
		`iifname "wg0" ip saddr @t_blocked ct status dnat meta l4proto tcp ct original proto-dst { 80, 443 } counter drop`,
		`iifname "wg0" ct state established,related meta mark set 0x214 accept`,
		`iifname "wg0" ip saddr @t_admin counter drop`,
		`iifname "wg0" ct status dnat meta mark set 0x214 accept`,
		`iifname "wg0" ip daddr { 10.214.0.1, 192.168.1.200 } tcp dport { 80, 443 } meta mark set 0x214 accept`,
		`iifname "wg0" icmp type echo-request meta mark set 0x214 accept`,
		`iifname "wg0" counter drop`,
	}

	if strings.Join(got, "\n") != strings.Join(want, "\n") {
		t.Errorf("input =\n%s\nwant\n%s", strings.Join(got, "\n"), strings.Join(want, "\n"))
	}
}

func TestAPausedDevicesOpenProxyConnectionsAreCutBeforeOpenOnesAreAccepted(t *testing.T) {
	rules := chainRules(t, applied(t).main, inputChain)

	cut := slices.IndexFunc(rules, func(rule string) bool {
		return strings.Contains(rule, "ip saddr @t_blocked") && strings.HasSuffix(rule, "drop")
	})
	open := slices.IndexFunc(rules, func(rule string) bool { return strings.Contains(rule, "established") })

	if cut < 0 || open < 0 || cut > open {
		t.Errorf("the cut is rule %d and the open connections' accept %d:\n%s", cut, open, strings.Join(rules, "\n"))
	}
}

func TestTheGuardDropsWhateverTheMainTableDidNotMark(t *testing.T) {
	got := chainRules(t, applied(t).guard, inputChain)

	want := `iifname "wg0" meta mark != 0x214 counter drop`
	if len(got) != 1 || got[0] != want {
		t.Errorf("guard = %q, want %q", got, want)
	}
}

func TestTheGuardOutlivesTheMainTable(t *testing.T) {
	f := applied(t)

	tx := f.main.NewTransaction()
	tx.Delete(&knftables.Table{})

	if err := f.main.Run(context.Background(), tx); err != nil {
		t.Fatalf("delete the main table: %v", err)
	}

	if got := chainRules(t, f.guard, inputChain); len(got) != 1 {
		t.Errorf("the guard went with the main table: %q", got)
	}
}

func TestApplyingTwiceLeavesTheSameRulesAndOneException(t *testing.T) {
	f := applied(t)
	first := f.main.Dump() + f.guard.Dump()

	if err := f.firewall.Apply(context.Background(), NewPlan(testNetwork(t), tunnel.Policy{}, tunnel.Home{}, tunnel.Dashboard{})); err != nil {
		t.Fatalf("second Apply: %v", err)
	}

	if second := f.main.Dump() + f.guard.Dump(); second != first {
		t.Errorf("a second Apply changed the rules:\n%s\n---\n%s", first, second)
	}

	exceptions := 0
	for _, rule := range chainRules(t, f.filter, dockeruser.Chain) {
		if rule == "ct mark 0x214 counter accept" {
			exceptions++
		}
	}

	if exceptions != 1 {
		t.Errorf("DOCKER-USER holds %d copies of the exception", exceptions)
	}
}

func TestRemoveLeavesNothingOfTheTunnelAndDockersOwnRule(t *testing.T) {
	f := applied(t)

	if err := f.firewall.Remove(context.Background()); err != nil {
		t.Fatalf("Remove: %v", err)
	}

	for name, nft := range map[string]*knftables.Fake{MainTable: f.main, GuardTable: f.guard} {
		if _, err := nft.List(context.Background(), "chains"); !knftables.IsNotFound(err) {
			t.Errorf("%s is still there (%v)", name, err)
		}
	}

	got := chainRules(t, f.filter, dockeruser.Chain)
	if len(got) != 1 || got[0] != `iifname "docker0" accept` {
		t.Errorf("DOCKER-USER = %q, want only Docker's own rule", got)
	}

	if err := f.firewall.Remove(context.Background()); err != nil {
		t.Errorf("a second Remove failed: %v", err)
	}
}

func TestWithoutADockerUserChainTheRulesStillLoad(t *testing.T) {
	firewall := NewFirewall(
		knftables.NewFake(knftables.IPv4Family, MainTable),
		knftables.NewFake(knftables.IPv4Family, GuardTable),
		knftables.NewFake(knftables.IPv4Family, "filter"),
	)

	if err := firewall.Apply(context.Background(), NewPlan(testNetwork(t), tunnel.Policy{}, tunnel.Home{}, tunnel.Dashboard{})); err != nil {
		t.Errorf("Apply without DOCKER-USER: %v", err)
	}

	if err := firewall.Remove(context.Background()); err != nil {
		t.Errorf("Remove without DOCKER-USER: %v", err)
	}
}

func TestAnUnchangedPlanIsNotReloadedButAMissingTableIs(t *testing.T) {
	f := applied(t)
	ctx := context.Background()

	marker := f.main.NewTransaction()
	marker.Add(&knftables.Set{Name: "untouched", Type: "ipv4_addr"})

	if err := f.main.Run(ctx, marker); err != nil {
		t.Fatalf("add a marker set: %v", err)
	}

	if err := f.firewall.Apply(ctx, NewPlan(testNetwork(t), tunnel.Policy{}, tunnel.Home{}, tunnel.Dashboard{})); err != nil {
		t.Fatalf("Apply: %v", err)
	}

	if !strings.Contains(f.main.Dump(), "untouched") {
		t.Fatal("an unchanged plan reloaded the main table")
	}

	gone := f.main.NewTransaction()
	gone.Delete(&knftables.Table{})

	if err := f.main.Run(ctx, gone); err != nil {
		t.Fatalf("delete the main table: %v", err)
	}

	if err := f.firewall.Apply(ctx, NewPlan(testNetwork(t), tunnel.Policy{}, tunnel.Home{}, tunnel.Dashboard{})); err != nil {
		t.Fatalf("Apply: %v", err)
	}

	if got := chainRules(t, f.main, inputChain); len(got) == 0 {
		t.Error("a deleted main table wasn't loaded again")
	}
}

func testPolicy(forwarding map[string]tunnel.Forwarding) tunnel.Policy {
	var peers []tunnel.Peer
	for address, f := range forwarding {
		peers = append(peers, tunnel.Peer{Address: netip.MustParseAddr(address), Forwarding: f})
	}

	return tunnel.NewPolicy(peers)
}

func setElements(t *testing.T, nft *knftables.Fake, set string) []string {
	t.Helper()

	elements, err := nft.ListElements(context.Background(), "set", set)
	if err != nil {
		t.Fatalf("ListElements(%s): %v", set, err)
	}

	keys := make([]string, len(elements))
	for i, element := range elements {
		keys[i] = strings.Join(element.Key, " ")
	}

	slices.Sort(keys)

	return keys
}

func TestEachPeerLandsInTheSetsOfItsPolicy(t *testing.T) {
	f := newFakes(t)
	policy := testPolicy(map[string]tunnel.Forwarding{
		"10.214.0.2": tunnel.Allowed,
		"10.214.0.3": tunnel.Bumped,
		"10.214.0.4": tunnel.Blocked,
	})

	if err := f.firewall.Apply(context.Background(), NewPlan(testNetwork(t), policy, tunnel.Home{}, tunnel.Dashboard{})); err != nil {
		t.Fatalf("Apply: %v", err)
	}

	want := map[string][]string{
		SetAllowed: {"10.214.0.2", "10.214.0.3"},
		SetBump:    {"10.214.0.3"},
		SetBlocked: {"10.214.0.4"},
	}

	for set, addrs := range want {
		if got := setElements(t, f.main, set); !slices.Equal(got, addrs) {
			t.Errorf("%s = %v, want %v", set, got, addrs)
		}
	}
}

func TestAChangedPolicyIsLoadedAndAnUnchangedOneIsNot(t *testing.T) {
	f := newFakes(t)
	ctx := context.Background()
	allowed := testPolicy(map[string]tunnel.Forwarding{"10.214.0.2": tunnel.Allowed})

	if err := f.firewall.Apply(ctx, NewPlan(testNetwork(t), allowed, tunnel.Home{}, tunnel.Dashboard{})); err != nil {
		t.Fatalf("Apply: %v", err)
	}

	if err := f.firewall.Apply(ctx, NewPlan(testNetwork(t), testPolicy(map[string]tunnel.Forwarding{"10.214.0.2": tunnel.Allowed}), tunnel.Home{}, tunnel.Dashboard{})); err != nil {
		t.Fatalf("Apply: %v", err)
	}

	blocked := testPolicy(map[string]tunnel.Forwarding{"10.214.0.2": tunnel.Blocked})
	if err := f.firewall.Apply(ctx, NewPlan(testNetwork(t), blocked, tunnel.Home{}, tunnel.Dashboard{})); err != nil {
		t.Fatalf("Apply: %v", err)
	}

	if got := setElements(t, f.main, SetAllowed); len(got) != 0 {
		t.Errorf("a blocked peer is still allowed: %v", got)
	}

	if got := setElements(t, f.main, SetBlocked); !slices.Equal(got, []string{"10.214.0.2"}) {
		t.Errorf("blocked = %v", got)
	}
}

func testHome(t *testing.T, port int, addrs ...string) tunnel.Home {
	t.Helper()

	return testHomeToward(t, port, netip.Addr{}, addrs...)
}

func testHomeToward(t *testing.T, port int, public netip.Addr, addrs ...string) tunnel.Home {
	t.Helper()

	parsed := make([]netip.Addr, len(addrs))
	for i, addr := range addrs {
		parsed[i] = netip.MustParseAddr(addr)
	}

	home, err := tunnel.NewHome(port, public, parsed)
	if err != nil {
		t.Fatalf("NewHome: %v", err)
	}

	return home
}

func TestAProtectedDeviceAtHomeSendsItsTunnelStraightToTheBox(t *testing.T) {
	f := newFakes(t)
	home := testHome(t, 51999, "192.168.1.200")

	if err := f.firewall.Apply(context.Background(), NewPlan(testNetwork(t), tunnel.Policy{}, home, tunnel.Dashboard{})); err != nil {
		t.Fatalf("Apply: %v", err)
	}

	if got := setElements(t, f.main, SetHome); !slices.Equal(got, []string{"192.168.1.200"}) {
		t.Errorf("%s = %v", SetHome, got)
	}

	want := []string{"ip saddr @t_home fib daddr type != local udp dport 51999 redirect to :51820"}
	if got := chainRules(t, f.main, atHomeChain); !slices.Equal(got, want) {
		t.Errorf("%s = %v, want %v", atHomeChain, got, want)
	}
}

func TestAKnownPublicAddressIsTakenFromAnySourceAtHome(t *testing.T) {
	f := newFakes(t)
	home := testHomeToward(t, 51820, netip.MustParseAddr("203.0.113.7"), "192.168.1.200")

	if err := f.firewall.Apply(context.Background(), NewPlan(testNetwork(t), tunnel.Policy{}, home, tunnel.Dashboard{})); err != nil {
		t.Fatalf("Apply: %v", err)
	}

	// Any source, not just t_home: a phone with a randomized MAC joins as a
	// new device whose own traffic isn't let out.
	want := []string{`iifname != "wg0" ip daddr 203.0.113.7 udp dport 51820 redirect to :51820`}
	if got := chainRules(t, f.main, atHomeChain); !slices.Equal(got, want) {
		t.Errorf("%s = %v, want %v", atHomeChain, got, want)
	}
}

func TestWithoutAPublicPortNothingIsRedirectedAtHome(t *testing.T) {
	f := newFakes(t)

	if err := f.firewall.Apply(context.Background(), NewPlan(testNetwork(t), tunnel.Policy{}, tunnel.Home{}, tunnel.Dashboard{})); err != nil {
		t.Fatalf("Apply: %v", err)
	}

	if got := chainRules(t, f.main, atHomeChain); len(got) != 0 {
		t.Errorf("%s = %v, want no rule", atHomeChain, got)
	}
}

func TestADeviceComingHomeOrLeavingReloadsTheRules(t *testing.T) {
	f := newFakes(t)
	ctx := context.Background()

	if err := f.firewall.Apply(ctx, NewPlan(testNetwork(t), tunnel.Policy{}, testHome(t, 51820), tunnel.Dashboard{})); err != nil {
		t.Fatalf("Apply: %v", err)
	}

	if err := f.firewall.Apply(ctx, NewPlan(testNetwork(t), tunnel.Policy{}, testHome(t, 51820, "192.168.1.200"), tunnel.Dashboard{})); err != nil {
		t.Fatalf("Apply: %v", err)
	}

	if got := setElements(t, f.main, SetHome); !slices.Equal(got, []string{"192.168.1.200"}) {
		t.Errorf("%s = %v after a device got a home address", SetHome, got)
	}
}

func adminPlan(t *testing.T, bind string) Plan {
	t.Helper()

	return adminPlanOn(t, testNetwork(t), bind)
}

func adminPlanOn(t *testing.T, network tunnel.Network, bind string) Plan {
	t.Helper()

	dashboard, err := tunnel.NewDashboard(bind)
	if err != nil {
		t.Fatalf("NewDashboard: %v", err)
	}

	policy := tunnel.NewPolicy([]tunnel.Peer{
		{Address: netip.MustParseAddr("10.214.0.254"), Admin: true},
		{Address: netip.MustParseAddr("10.214.0.2"), Forwarding: tunnel.Allowed},
	})

	return NewPlan(network, policy, tunnel.Home{}, dashboard)
}

func appliedPlan(t *testing.T, plan Plan) fakes {
	t.Helper()

	f := newFakes(t)
	if err := f.firewall.Apply(context.Background(), plan); err != nil {
		t.Fatalf("Apply: %v", err)
	}

	return f
}

func TestAnAdminPhoneIsInTheAdminSetOnly(t *testing.T) {
	f := appliedPlan(t, adminPlan(t, "0.0.0.0"))

	if got := setElements(t, f.main, SetAdmin); !slices.Equal(got, []string{"10.214.0.254"}) {
		t.Errorf("%s = %v", SetAdmin, got)
	}

	for _, set := range []string{SetAllowed, SetBump, SetBlocked} {
		if slices.Contains(setElements(t, f.main, set), "10.214.0.254") {
			t.Errorf("the admin phone is in %s", set)
		}
	}
}

func TestAnAdminPhoneSkipsEveryRedirectBeforeAnyOtherRule(t *testing.T) {
	got := chainRules(t, appliedPlan(t, adminPlan(t, "0.0.0.0")).main, redirectChain)

	if len(got) == 0 || got[0] != `iifname "wg0" ip saddr @t_admin return` {
		t.Errorf("the first redirect rule isn't the admin phones' return:\n%s", strings.Join(got, "\n"))
	}
}

func TestOnEveryAddressAnAdminPhoneMayOpenOnlyTheDashboardOnTheHomeOrTunnelAddress(t *testing.T) {
	got := chainRules(t, appliedPlan(t, adminPlan(t, "0.0.0.0")).main, inputChain)

	want := []string{
		`iifname "wg0" ip saddr @t_blocked ct status dnat meta l4proto tcp ct original proto-dst { 80, 443 } counter drop`,
		`iifname "wg0" ct state established,related meta mark set 0x214 accept`,
		`iifname "wg0" ip saddr @t_admin ip daddr { 10.214.0.1, 192.168.1.200 } tcp dport 8787 meta mark set 0x214 accept`,
		`iifname "wg0" ip saddr @t_admin counter drop`,
	}
	if !slices.Equal(got[:4], want) {
		t.Errorf("input =\n%s\nwant it to start with\n%s", strings.Join(got, "\n"), strings.Join(want, "\n"))
	}
}

func TestOnOneHomeAddressTheDashboardConnectionIsForwardedThereAndNothingElse(t *testing.T) {
	f := appliedPlan(t, adminPlan(t, "192.168.1.200"))

	redirects := chainRules(t, f.main, redirectChain)
	wantRedirects := []string{
		`iifname "wg0" ip saddr @t_admin ip daddr 10.214.0.1 tcp dport 8787 dnat to 192.168.1.200:8787`,
		`iifname "wg0" ip saddr @t_admin return`,
	}
	if !slices.Equal(redirects[:2], wantRedirects) {
		t.Errorf("redirects =\n%s", strings.Join(redirects, "\n"))
	}

	input := chainRules(t, f.main, inputChain)
	if input[2] != `iifname "wg0" ip saddr @t_admin ip daddr { 192.168.1.200 } tcp dport 8787 meta mark set 0x214 accept` ||
		input[3] != `iifname "wg0" ip saddr @t_admin counter drop` {
		t.Errorf("input =\n%s", strings.Join(input, "\n"))
	}
}

func TestOnAnotherHomeAddressBothDashboardAddressesAreForwardedThere(t *testing.T) {
	f := appliedPlan(t, adminPlan(t, "192.168.1.201"))

	redirects := chainRules(t, f.main, redirectChain)
	want := []string{
		`iifname "wg0" ip saddr @t_admin ip daddr 10.214.0.1 tcp dport 8787 dnat to 192.168.1.201:8787`,
		`iifname "wg0" ip saddr @t_admin ip daddr 192.168.1.200 tcp dport 8787 dnat to 192.168.1.201:8787`,
		`iifname "wg0" ip saddr @t_admin return`,
	}
	if !slices.Equal(redirects[:3], want) {
		t.Errorf("redirects =\n%s", strings.Join(redirects, "\n"))
	}

	input := chainRules(t, f.main, inputChain)
	if input[2] != `iifname "wg0" ip saddr @t_admin ip daddr { 192.168.1.201 } tcp dport 8787 meta mark set 0x214 accept` {
		t.Errorf("input =\n%s", strings.Join(input, "\n"))
	}
}

func TestWithoutAHomeAddressAnAdminPhoneOpensTheDashboardOnTheTunnelAddressOnly(t *testing.T) {
	network, err := tunnel.NewNetwork("wg0", "eth0", netip.MustParsePrefix("10.214.0.0/24"), netip.Addr{}, 5354, 51820)
	if err != nil {
		t.Fatalf("NewNetwork: %v", err)
	}

	input := chainRules(t, appliedPlan(t, adminPlanOn(t, network, "0.0.0.0")).main, inputChain)
	if input[2] != `iifname "wg0" ip saddr @t_admin ip daddr { 10.214.0.1 } tcp dport 8787 meta mark set 0x214 accept` {
		t.Errorf("input =\n%s", strings.Join(input, "\n"))
	}
}

func TestOnLoopbackAnAdminPhoneReachesNothing(t *testing.T) {
	f := appliedPlan(t, adminPlan(t, "127.0.0.1"))

	for _, chain := range []string{redirectChain, inputChain} {
		for _, rule := range chainRules(t, f.main, chain) {
			if strings.Contains(rule, "8787") {
				t.Errorf("%s still opens the dashboard: %q", chain, rule)
			}
		}
	}

	input := chainRules(t, f.main, inputChain)
	if input[2] != `iifname "wg0" ip saddr @t_admin counter drop` {
		t.Errorf("input =\n%s", strings.Join(input, "\n"))
	}
}

func TestAnAdminPhoneIsNeverForwarded(t *testing.T) {
	got := chainRules(t, appliedPlan(t, adminPlan(t, "0.0.0.0")).main, forwardChain)

	if got[1] != `iifname "wg0" ip saddr @t_admin counter drop` {
		t.Errorf("forward =\n%s", strings.Join(got, "\n"))
	}
}

func TestAChildsPeerNeverGetsTheDashboard(t *testing.T) {
	f := appliedPlan(t, adminPlan(t, "0.0.0.0"))

	for _, rule := range chainRules(t, f.main, inputChain) {
		if strings.Contains(rule, "8787") && !strings.Contains(rule, "@"+SetAdmin) {
			t.Errorf("a rule opens the dashboard to every peer: %q", rule)
		}
	}
}

func TestADifferentDashboardAddressReloadsTheRules(t *testing.T) {
	if adminPlan(t, "0.0.0.0").Equal(adminPlan(t, "192.168.1.200")) {
		t.Error("plans with different dashboard addresses are equal")
	}
}
