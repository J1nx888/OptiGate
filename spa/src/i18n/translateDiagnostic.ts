import type { TFunction } from 'i18next';

import patterns from './diagnosticPatterns.json';
import { looseT } from './looseT';

interface DiagnosticPattern {
  id: string;
  source: string;
  pattern: string;
}

const COMPILED = (patterns as DiagnosticPattern[]).map((p) => ({
  id: p.id,
  regex: new RegExp(p.pattern),
}));

/** A diagnostic message written by another module or process (device
 *  warnings, IPv6 findings, host-tuning effects, sni-router problems, the
 *  Events messages built from them), localised through the lookup table in
 *  diagnosticPatterns.json (owner decision Q3, the internal planning notes §5d). Named
 *  groups become placeholders; a group called `message` is itself
 *  translated ("Cleared: <warning>"). Unknown text -- e.g. a raw exception
 *  message -- comes back unchanged. `t` must be the `health` namespace's. */
export function translateDiagnostic(t: TFunction<'health'>, message: string): string {
  for (const { id, regex } of COMPILED) {
    const match = regex.exec(message);
    if (!match) continue;
    const params: Record<string, string> = { ...match.groups };
    if (params.message !== undefined) params.message = translateDiagnostic(t, params.message);
    return looseT(t, `diagnostics.${id}`, message, params);
  }
  return message;
}

/** The IPv6 table's "Offers" cell is several "; "-separated parts. */
export function translateOffers(t: TFunction<'health'>, offers: string): string {
  return offers
    .split('; ')
    .map((part) => translateDiagnostic(t, part))
    .join('; ');
}
