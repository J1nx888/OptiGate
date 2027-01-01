import type { SafetyFinding, SafetyMark } from '@/api/endpoints/awayFromHome';

/** What a parent can say of an alert (internal #771), in the order offered. */
export const MARKS = {
  talked: { state: 'talked', false_alarm: false },
  reviewed: { state: 'reviewed', false_alarm: false },
  false_alarm: { state: 'dismissed', false_alarm: true },
} as const satisfies Record<string, SafetyMark>;

export type MarkName = keyof typeof MARKS;

export const MARK_NAMES = Object.keys(MARKS) as MarkName[];

/** What a parent said of it so far; null while it is new. One dismissed
 *  before "False alarm" replaced Dismiss has only that. */
export function markOf(alert: SafetyFinding): MarkName | 'dismissed' | null {
  if (alert.false_alarm) return 'false_alarm';
  return alert.state === 'new' ? null : alert.state;
}
