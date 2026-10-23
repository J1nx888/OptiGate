import type { Namespace, TFunction } from 'i18next';

type LooseT = (key: string, options: Record<string, unknown>) => string;

/** For an open-ended server string that *might* have a translation (a mode
 *  name, a device-performance row label): an unknown value shows as-is
 *  instead of failing to compile (the internal planning notes §6). */
export function looseT<N extends Namespace>(
  t: TFunction<N>,
  key: string,
  fallback: string,
  options: Record<string, unknown> = {},
): string {
  return (t as unknown as LooseT)(key, { ...options, defaultValue: fallback });
}
