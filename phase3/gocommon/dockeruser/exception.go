// Package dockeruser keeps one service's accept rule in Docker's
// DOCKER-USER chain.
//
// Every container here runs with network_mode: host, so Docker's own
// filtering does nothing for them, but its FORWARD chain still ends in a
// drop. An accept in another table doesn't override that: each base chain
// on the hook runs, and any drop is final. DOCKER-USER is the chain Docker
// creates for exactly this kind of exception, jumped to before that drop,
// and it never rewrites the chain's content.
//
// The chain is shared, so a service touches only its own rule, found by
// its comment; flushing the chain would remove other people's rules. A
// rule in Docker's table can't read another table's sets, so the
// service's own table marks the connections it allows with a conntrack
// mark, and the rule here accepts that mark.
package dockeruser

import (
	"context"
	"fmt"
	"log"

	"sigs.k8s.io/knftables"
)

// Chain is Docker's chain for rules of its users.
const Chain = "DOCKER-USER"

// Table is the `ip` table Docker keeps DOCKER-USER in.
const Table = "filter"

// Exception is one service's accept rule in DOCKER-USER. A nil Exception
// does nothing: a caller built without Docker's table, as in tests.
//
// With no DOCKER-USER chain, Docker's own firewall management is off
// (for example "iptables": false), so there is no drop to make an
// exception to; that is logged, and the chain is never created here.
type Exception struct {
	filter  knftables.Interface
	rule    string
	comment string
}

// New wraps filter, Docker's `ip filter` table (a fake in tests). comment
// must be unique to the service: it is how the rule is found again.
func New(filter knftables.Interface, rule, comment string) *Exception {
	return &Exception{filter: filter, rule: rule, comment: comment}
}

// Open is New on the real kernel's table. Requires CAP_NET_ADMIN.
func Open(rule, comment string) (*Exception, error) {
	filter, err := knftables.New(knftables.IPv4Family, Table)
	if err != nil {
		return nil, fmt.Errorf("open docker's ip %s table: %w", Table, err)
	}
	return New(filter, rule, comment), nil
}

// Ensure leaves exactly one copy of the rule, at the top of the chain.
func (e *Exception) Ensure(ctx context.Context) error {
	if e == nil {
		return nil
	}
	ours, err := e.ours(ctx)
	if err != nil {
		log.Printf("no %s chain (%v): %q isn't loaded; expected only if Docker's own firewall "+
			"management is off, otherwise forwarded traffic may be dropped", Chain, err, e.comment)
		return nil
	}
	if len(ours) == 1 {
		return nil
	}
	tx := e.filter.NewTransaction()
	deleteRules(tx, ours)
	tx.Insert(&knftables.Rule{Chain: Chain, Rule: e.rule, Comment: knftables.PtrTo(e.comment)})
	return e.filter.Run(ctx, tx)
}

// Remove deletes the rule, and nothing else in the chain.
func (e *Exception) Remove(ctx context.Context) error {
	if e == nil {
		return nil
	}
	ours, err := e.ours(ctx)
	if err != nil || len(ours) == 0 {
		return nil
	}
	tx := e.filter.NewTransaction()
	deleteRules(tx, ours)
	if err := e.filter.Run(ctx, tx); err != nil {
		return fmt.Errorf("remove the %s exception: %w", Chain, err)
	}
	return nil
}

// Present reports whether the rule is loaded. A missing chain counts as
// present: Ensure deliberately leaves it alone, so it isn't drift.
func (e *Exception) Present(ctx context.Context) bool {
	if e == nil {
		return true
	}
	ours, err := e.ours(ctx)
	return err != nil || len(ours) > 0
}

func (e *Exception) ours(ctx context.Context) ([]*knftables.Rule, error) {
	rules, err := e.filter.ListRules(ctx, Chain)
	if err != nil {
		return nil, err
	}
	var ours []*knftables.Rule
	for _, rule := range rules {
		if rule.Comment != nil && *rule.Comment == e.comment {
			ours = append(ours, rule)
		}
	}
	return ours, nil
}

func deleteRules(tx *knftables.Transaction, rules []*knftables.Rule) {
	for _, rule := range rules {
		tx.Delete(&knftables.Rule{Chain: Chain, Handle: rule.Handle})
	}
}
