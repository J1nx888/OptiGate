package policy

import "sort"

// Conflict records that an IP was requested in more than one policy
// set at once -- ambiguous input the caller (controller) should log
// and treat as a bug in its own desired-state computation, not
// something to silently paper over without a trace.
type Conflict struct {
	IP       string
	Sets     []SetName // every set that requested this IP, least to most restrictive
	Resolved SetName   // which set it was actually kept in
}

// ResolveConflicts returns a DesiredPolicy where every IP appears in at
// most one of the four mutually-exclusive sets (AllSetNames), keeping
// each conflicting IP only in its MOST RESTRICTIVE set (quarantine >
// unauthenticated > authenticated > bypass), plus the list of conflicts
// found so the caller can log them. An empty conflict list means the
// input was already well-formed.
//
// Most restrictive, because a conflict means two devices claim one IP
// (e.g. a stale duplicate binding) and the traffic arriving from that IP
// can belong to either. Keeping the least restrictive set (the original
// choice) let a kid's device inherit a stale ignored device's bypass --
// no DNS filtering, no Squid, bedtime lockout defeated (internal #46). The
// same IP listed twice in ONE set is a duplicate, not a conflict.
//
// desired.Bump is resolved separately and is NOT part of the four-way
// exclusivity above -- it composes with Authenticated rather than
// competing with it (see SetBump's doc comment). Its only precondition
// is that a bump-enabled device must also BE an authenticated one,
// since bump-tier is a refinement of authenticated access, not a
// standalone class. A bump IP that didn't
// resolve into Authenticated above (e.g. a device flagged bump_enabled
// while also ignored or quarantined -- a bug in the caller's own
// desired-state computation, not something that should happen) is
// dropped here rather than trusted blindly, with a Conflict recorded
// (Resolved left as the zero value, meaning "member of no set") so it
// isn't silently swallowed.
//
// Output ordering is deterministic (sorted by IP) so callers -- and
// this package's own tests -- can compare results without needing an
// order-insensitive comparison.
func ResolveConflicts(desired DesiredPolicy) (DesiredPolicy, []Conflict) {
	membership := make(map[string][]SetName)
	for _, name := range AllSetNames { // least to most restrictive
		for _, ip := range desired.ByName(name) {
			sets := membership[ip]
			if len(sets) > 0 && sets[len(sets)-1] == name {
				continue // the same IP twice in one set: a duplicate, not a conflict
			}
			membership[ip] = append(sets, name)
		}
	}

	ips := make([]string, 0, len(membership))
	for ip := range membership {
		ips = append(ips, ip)
	}
	sort.Strings(ips)

	resolved := DesiredPolicy{}
	var conflicts []Conflict
	for _, ip := range ips {
		sets := membership[ip]
		winner := sets[len(sets)-1] // built in AllSetNames order, so the last is the most restrictive
		if len(sets) > 1 {
			conflicts = append(conflicts, Conflict{
				IP:       ip,
				Sets:     append([]SetName(nil), sets...),
				Resolved: winner,
			})
		}
		resolved = appendIP(resolved, winner, ip)
	}

	resolved.Bump, conflicts = resolveRefinement(SetBump, desired.Bump, resolved.Authenticated, conflicts)
	// A tunnel address is no LAN device's: one also claimed by a LAN set is
	// left to the LAN set, which already decides what it may do.
	resolved.TunnelPin, conflicts = resolveTunnelPin(desired.TunnelPin, membership, conflicts)
	// Blocking applies to authenticated devices and tunnel addresses only:
	// the DNS-pinning check sees no other traffic (pinGuardRules).
	resolved.PinEnforce, conflicts = resolveRefinement(SetPinEnforce, desired.PinEnforce,
		append(append([]string(nil), resolved.Authenticated...), resolved.TunnelPin...), conflicts)
	resolved.PinExpected = dedupeSorted(desired.PinExpected)
	return resolved, conflicts
}

// resolveRefinement keeps only the IPs of a refinement set (SetBump,
// SetPinEnforce) that are also members of the
// (already-resolved) authenticated set, deduplicates, sorts, and
// records a Conflict for anything dropped. Split out from
// ResolveConflicts for the same reason diffSet is split out in
// reconcile.go: it's an independent piece of logic with its own
// precondition, not another branch of the four-way exclusivity above.
func resolveRefinement(name SetName, ips, authenticated []string, conflicts []Conflict) ([]string, []Conflict) {
	authenticatedSet := toSet(authenticated)
	seen := make(map[string]bool, len(ips))
	var kept []string
	for _, ip := range ips {
		if seen[ip] {
			continue
		}
		seen[ip] = true
		if !authenticatedSet[ip] {
			conflicts = append(conflicts, Conflict{IP: ip, Sets: []SetName{name}})
			continue
		}
		kept = append(kept, ip)
	}
	sort.Strings(kept)
	return kept, conflicts
}

// resolveTunnelPin keeps the tunnel addresses no exclusive set claims,
// deduplicated and sorted, recording a Conflict for each one dropped.
func resolveTunnelPin(ips []string, membership map[string][]SetName, conflicts []Conflict) ([]string, []Conflict) {
	var kept []string
	for _, ip := range dedupeSorted(ips) {
		if sets, claimed := membership[ip]; claimed {
			conflicts = append(conflicts, Conflict{
				IP:       ip,
				Sets:     append([]SetName{SetTunnelPin}, sets...),
				Resolved: sets[len(sets)-1],
			})
			continue
		}
		kept = append(kept, ip)
	}
	return kept, conflicts
}

// dedupeSorted is `values` without repeats, sorted.
func dedupeSorted(values []string) []string {
	seen := make(map[string]bool, len(values))
	var kept []string
	for _, v := range values {
		if !seen[v] {
			seen[v] = true
			kept = append(kept, v)
		}
	}
	sort.Strings(kept)
	return kept
}

func appendIP(d DesiredPolicy, name SetName, ip string) DesiredPolicy {
	switch name {
	case SetAuthenticated:
		d.Authenticated = append(d.Authenticated, ip)
	case SetUnauthenticated:
		d.Unauthenticated = append(d.Unauthenticated, ip)
	case SetBypass:
		d.Bypass = append(d.Bypass, ip)
	case SetQuarantine:
		d.Quarantine = append(d.Quarantine, ip)
	}
	return d
}
