import type { AppLimit, ManagedApps, ManagedLimits } from '@/api/endpoints/awayFromHome';
import { repeatedNames } from '@/components/repeatedNames';
import type { NamedApp } from '@/pages/devices/AppName';
import { isWaitingApp } from '@/pages/devices/waitingApp';

/** What a parent chose for an app: `always` is one Android won't let
 *  OptiGate pause, so there is nothing to choose. */
export const RULE = {
  waiting: 'waiting',
  allowed: 'allowed',
  minutes: 'minutes',
  notAllowed: 'not_allowed',
  always: 'always',
} as const;

export type AppRule = (typeof RULE)[keyof typeof RULE];

/** One app of a child's, as their page lists it. */
export interface PhoneApp extends NamedApp {
  rule: AppRule;
  on_phone: boolean;
  /** The parent's own limit, if any; it stays while the app is not allowed. */
  limit: AppLimit | null;
  /** Minutes today on all the child's phones; null for an app only on the list. */
  used: number | null;
  approved: boolean;
  /** Turned down before install approvals went off, so it is again once they are on. */
  turnedDownBefore: boolean;
  /** Another app here has the same name, so it needs its package to tell it apart. */
  sharesName: boolean;
}

/** Waiting apps first, then the most used, then by name; those not on the phone last. */
const byInterest = (a: PhoneApp, b: PhoneApp) =>
  Number(b.rule === RULE.waiting) - Number(a.rule === RULE.waiting) ||
  Number(b.on_phone) - Number(a.on_phone) ||
  (b.used ?? 0) - (a.used ?? 0) ||
  a.label.localeCompare(b.label);

/** The phone's apps, and those a parent decided or limited that it doesn't have. */
export function phoneApps({ on, apps }: ManagedApps, limits: ManagedLimits): PhoneApp[] {
  const limitOf = new Map(limits.apps.map((limit) => [limit.package, limit]));
  const usedBy = new Map(limits.known.map((app) => [app.package, app.used]));
  const listed = new Set(apps.map((app) => app.package));

  const reported = apps.map((app): PhoneApp => {
    const limit = limitOf.get(app.package) ?? null;
    const turnedDown = app.decision === 'not_approved';
    const rule = (): AppRule => {
      if (!app.pausable) return RULE.always;
      if (on && turnedDown) return RULE.notAllowed;
      if (on && isWaitingApp(app)) return RULE.waiting;
      return limit ? RULE.minutes : RULE.allowed;
    };
    return {
      package: app.package,
      label: app.label,
      preloaded: app.preloaded,
      on_phone: app.on_phone,
      rule: rule(),
      limit,
      used: usedBy.get(app.package) ?? limit?.used ?? null,
      approved: app.decision === 'approved',
      turnedDownBefore: !on && turnedDown,
      sharesName: false,
    };
  });
  const onlyLimited = limits.apps
    .filter((limit) => !listed.has(limit.package))
    .map((limit): PhoneApp => ({
      package: limit.package,
      label: limit.label,
      preloaded: false,
      on_phone: false,
      rule: RULE.minutes,
      limit,
      used: limit.used,
      // Not on this phone's list, so there is nothing here to approve.
      approved: true,
      turnedDownBefore: false,
      sharesName: false,
    }));

  const all = [...reported, ...onlyLimited];
  const repeated = repeatedNames(all.map((app) => app.label));
  return all.map((app) => ({ ...app, sharesName: repeated.has(app.label) })).sort(byInterest);
}
