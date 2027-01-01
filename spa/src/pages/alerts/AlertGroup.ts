import type { SafetyFinding, SafetyMedium } from '@/api/endpoints/awayFromHome';

const DAY_MS = 24 * 60 * 60 * 1000;
const RELATED_WITHIN_MS = 3 * DAY_MS;

const foundMs = (alert: SafetyFinding) => Date.parse(alert.found_at);

/** The alerts a parent deals with as one (internal #771; owner, 2026-12-22): the
 *  same child, type and contact, found within 3 days of its newest. One of
 *  self-harm is always on its own. */
export class AlertGroup {
  /** Newest first, never empty. */
  readonly alerts: readonly SafetyFinding[];

  /** Stays the same while alerts join or leave it. */
  readonly key: string;

  private constructor(key: string, alerts: readonly SafetyFinding[]) {
    this.key = key;
    this.alerts = alerts;
  }

  /** Self-harm first, then the newest first. */
  static of(alerts: readonly SafetyFinding[]): AlertGroup[] {
    const related = new Map<string, SafetyFinding[][]>();

    for (const alert of alerts.toSorted((a, b) => foundMs(b) - foundMs(a))) {
      const subject = AlertGroup.subjectOf(alert);
      const windows = related.get(subject) ?? [];
      const latest = windows.at(-1);
      const newest = latest?.[0];

      if (latest && newest && foundMs(newest) - foundMs(alert) <= RELATED_WITHIN_MS) {
        latest.push(alert);
      } else {
        windows.push([alert]);
      }
      related.set(subject, windows);
    }

    return [...related]
      .flatMap(([subject, windows]) =>
        windows.map((window, index) => new AlertGroup(`${subject} ${String(index)}`, window)),
      )
      .toSorted(
        (a, b) => Number(b.selfHarm) - Number(a.selfHarm) || foundMs(b.newest) - foundMs(a.newest),
      );
  }

  private static subjectOf(alert: SafetyFinding): string {
    if (alert.self_harm) return `alert ${String(alert.id)}`;
    const whose =
      alert.user_id === null
        ? `device ${String(alert.device_id)}`
        : `child ${String(alert.user_id)}`;
    return JSON.stringify([whose, alert.kind, alert.category, alert.party]);
  }

  get newest(): SafetyFinding {
    const [newest] = this.alerts;
    if (!newest) throw new Error('a group has an alert');
    return newest;
  }

  get oldest(): SafetyFinding {
    return this.alerts.at(-1) ?? this.newest;
  }

  get selfHarm(): boolean {
    return this.newest.self_harm;
  }

  /** The child's name; their phone's when it is nobody's. */
  get name(): string {
    return this.newest.person ?? this.newest.device;
  }

  /** The phones they were found on. */
  get devices(): string[] {
    return [...new Set(this.alerts.map((alert) => alert.device))];
  }

  get media(): SafetyMedium[] {
    return [...new Set(this.alerts.flatMap((alert) => alert.found_in ?? []))];
  }

  get withPicture(): SafetyFinding[] {
    return this.alerts.filter((alert) => alert.has_photo);
  }

  find(alertId: number | undefined): SafetyFinding | undefined {
    return this.alerts.find((alert) => alert.id === alertId);
  }
}
