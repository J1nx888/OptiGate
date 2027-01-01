package rules

import (
	"context"
	"fmt"

	"sigs.k8s.io/knftables"

	"github.com/J1nx888/parental_proxy/phase3/gocommon/dockeruser"
)

// Finds this service's one rule in Docker's shared chain; nftables-manager
// finds its own by a different comment.
const dockerUserComment = "optigate tunnel: allow marked connections (tunnel-manager)"

// Firewall applies a Plan to the kernel and removes it again.
type Firewall struct {
	main      knftables.Interface
	guard     knftables.Interface
	exception *dockeruser.Exception
	applied   *Plan
}

// NewFirewall takes the main table, the guard table and Docker's own
// `ip filter` table, which holds DOCKER-USER. Without that chain there is
// no Docker drop to make an exception to; the tunnel then forwards nothing
// more than the host's own policy allows.
func NewFirewall(main, guard, filter knftables.Interface) *Firewall {
	rule := fmt.Sprintf("ct mark %s counter accept", markValue())
	return &Firewall{main: main, guard: guard, exception: dockeruser.New(filter, rule, dockerUserComment)}
}

// OpenFirewall opens the three tables on the real kernel.
func OpenFirewall() (*Firewall, error) {
	main, err := knftables.New(knftables.IPv4Family, MainTable)
	if err != nil {
		return nil, fmt.Errorf("open %s: %w", MainTable, err)
	}

	guard, err := knftables.New(knftables.IPv4Family, GuardTable)
	if err != nil {
		return nil, fmt.Errorf("open %s: %w", GuardTable, err)
	}

	filter, err := knftables.New(knftables.IPv4Family, dockeruser.Table)
	if err != nil {
		return nil, fmt.Errorf("open docker's ip %s table: %w", dockeruser.Table, err)
	}

	return NewFirewall(main, guard, filter), nil
}

// Apply loads the guard, then the main table, then the forward exception.
// The tables are reloaded only when the plan changed or one of them is
// gone.
func (f *Firewall) Apply(ctx context.Context, plan Plan) error {
	if f.applied != nil && f.applied.Equal(plan) && f.present(ctx, f.guard) && f.present(ctx, f.main) {
		return f.exception.Ensure(ctx)
	}

	f.applied = nil

	guard := f.guard.NewTransaction()
	plan.WriteGuard(guard)

	if err := f.guard.Run(ctx, guard); err != nil {
		return fmt.Errorf("load %s: %w", GuardTable, err)
	}

	main := f.main.NewTransaction()
	plan.WriteMain(main)

	if err := f.main.Run(ctx, main); err != nil {
		return fmt.Errorf("load %s: %w", MainTable, err)
	}

	f.applied = &plan

	return f.exception.Ensure(ctx)
}

// Remove deletes the main table and the forward exception, and the guard
// last.
func (f *Firewall) Remove(ctx context.Context) error {
	f.applied = nil

	if err := f.deleteTable(ctx, f.main, MainTable); err != nil {
		return err
	}

	if err := f.exception.Remove(ctx); err != nil {
		return err
	}

	return f.deleteTable(ctx, f.guard, GuardTable)
}

func (f *Firewall) present(ctx context.Context, nft knftables.Interface) bool {
	chains, err := nft.List(ctx, "chains")

	return err == nil && len(chains) > 0
}

func (f *Firewall) deleteTable(ctx context.Context, nft knftables.Interface, name string) error {
	tx := nft.NewTransaction()
	tx.Delete(&knftables.Table{})

	if err := nft.Run(ctx, tx); err != nil && !knftables.IsNotFound(err) {
		return fmt.Errorf("delete %s: %w", name, err)
	}

	return nil
}
