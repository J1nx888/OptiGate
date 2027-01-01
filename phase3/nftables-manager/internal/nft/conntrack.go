package nft

import (
	"context"
	"fmt"
	"os/exec"
	"sort"
	"strings"

	"github.com/J1nx888/parental_proxy/phase3/nftables-manager/internal/policy"
)

// FlushConntrackForSource deletes every kernel conntrack entry whose
// ORIGINAL source address is ip.
//
// baselineRules' `ct mark set 0x1` (bypass_v4/authenticated_v4 only) is
// set once, on a connection's first packet, and persists for that
// connection's entire lifetime (ct mark, not meta mark, specifically so
// DOCKER-USER's forwarding-accept rule keeps seeing it at the FORWARD
// hook long after prerouting -- see that function's own doc comment for
// why). That means reclassifying a device to something MORE restrictive
// (unauthenticated_v4/quarantine_v4) does not by itself revoke an
// already-accepted connection -- only a NEW connection is evaluated
// fresh against the device's current classification. This function
// closes that gap by dropping the device's existing conntrack state so
// its next packet is forced to re-evaluate.
//
// Shells out to conntrack-tools' own `conntrack` CLI -- a different
// kernel subsystem and tool than `nft` (which knftables itself already
// shells out to): nftables' rule engine has no equivalent "delete an
// already-tracked connection" primitive of its own.
func FlushConntrackForSource(ctx context.Context, ip string) error {
	return deleteConntrack(ctx, "-s", ip)
}

// deleteConntrack runs `conntrack -D <args>`.
func deleteConntrack(ctx context.Context, args ...string) error {
	args = append([]string{"-D"}, args...)
	output, err := exec.CommandContext(ctx, "conntrack", args...).CombinedOutput()
	if err == nil {
		return nil
	}
	// conntrack-tools has no distinct exit code for "ran fine, but
	// nothing matched" versus a real failure -- both are a nonzero exit,
	// and this exact stderr text is the only way to tell them apart.
	// "Nothing matched" is the common, expected case (most
	// reclassifications are a device that was never holding an
	// already-accepted connection open in the first place) and must NOT
	// be treated as an error.
	if strings.Contains(strings.ToLower(string(output)), "0 flow entries have been deleted") {
		return nil
	}
	return fmt.Errorf("conntrack %s: %s: %w", strings.Join(args, " "), strings.TrimSpace(string(output)), err)
}

// FlushConntrackForReclassifiedDevices deletes conntrack entries for
// every IP whose filtering just got stricter in this reconcile round --
// see FlushConntrackForSource's own doc comment for the full story:
// moved INTO SetUnauthenticated or SetQuarantine, newly added to SetBump
// (its tcp/80+443 now go to Squid/sni-router and udp/443 is dropped), or
// moved from SetBypass to SetAuthenticated (its DNS/DoT now redirected).
// NAT rules only see a connection's first packet, so without a flush an
// already-open session in those last two cases -- e.g. DoT to a public
// resolver -- kept bypassing the new rules for its lifetime (internal #93).
// Deliberately does not flush a plain SetAuthenticated or SetBypass
// addition: a device becoming LESS restricted needs no flush, and it
// would only add a disruptive, pointless reconnect.
//
// Best-effort and non-fatal by design: the caller (reconcileOnce) logs
// each returned error as a warning and keeps going, exactly like it
// already does for policy conflicts. A failed flush is meaningfully
// LESS severe than a failed ApplyDiffs -- the nftables rules (already
// applied, atomically, before this ever runs) already correctly deny
// this device's NEW connections regardless of whether this flush
// succeeds; a failure here only means one already-open connection
// predating the reclassification keeps working a little longer than it
// should, never a new bypass of anything this project's own rules
// control.
func (m *Manager) FlushConntrackForReclassifiedDevices(ctx context.Context, diffs map[policy.SetName]policy.SetDiff) []error {
	tightened := map[string]policy.SetName{}
	for _, name := range []policy.SetName{policy.SetUnauthenticated, policy.SetQuarantine, policy.SetBump} {
		for _, ip := range diffs[name].Add {
			tightened[ip] = name
		}
	}
	leftBypass := map[string]bool{}
	for _, ip := range diffs[policy.SetBypass].Remove {
		leftBypass[ip] = true
	}
	for _, ip := range diffs[policy.SetAuthenticated].Add {
		if _, ok := tightened[ip]; !ok && leftBypass[ip] {
			tightened[ip] = policy.SetAuthenticated
		}
	}

	ips := make([]string, 0, len(tightened))
	for ip := range tightened {
		ips = append(ips, ip)
	}
	sort.Strings(ips)

	var errs []error
	for _, ip := range ips {
		if err := FlushConntrackForSource(ctx, ip); err != nil {
			errs = append(errs, fmt.Errorf("flush conntrack for %s (newly %s): %w", ip, tightened[ip], err))
		}
	}
	return errs
}
