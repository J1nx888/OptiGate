import type { Scope } from '@/api/endpoints/allowlist';

/** Who an Always Allow entry or group applies to: "Everyone", the names,
 *  or "Not granted to anyone yet" (the classic _scope_label). */
export function scopeText(scope: Scope, everyone: string, nobody: string): string {
  if (scope.is_global) return everyone;
  const names = [...scope.users, ...scope.groups, ...scope.devices];
  return names.length ? names.join(', ') : nobody;
}
