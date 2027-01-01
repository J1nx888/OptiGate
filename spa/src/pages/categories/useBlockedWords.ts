import { useTranslation } from 'react-i18next';

import type { Scope } from '@/api/endpoints/allowlist';
import type { CategoryListRow } from '@/api/endpoints/categories';
import { scopeText } from '@/components/scope';
import { useWho } from '@/pages/rules/useWho';

const NOBODY: Scope = { is_global: false, users: [], groups: [], devices: [] };

const isSet = (scope: Scope) =>
  scope.is_global || scope.users.length + scope.groups.length + scope.devices.length > 0;

/** Everyone named by any of `scopes`, each once. */
function together(scopes: Scope[]): Scope {
  const names = (kind: 'users' | 'groups' | 'devices') => [
    ...new Set(scopes.flatMap((scope) => scope[kind])),
  ];
  return {
    is_global: scopes.some((scope) => scope.is_global),
    users: names('users'),
    groups: names('groups'),
    devices: names('devices'),
  };
}

/** When a category is blocked, and for whom: "Blocked during School" for
 *  "Ava, Ben". Blocked in more than one way, for different people, each
 *  way names its own: "Always blocked for Ben. Blocked during School for
 *  Ava." */
export function useBlockedWords() {
  const { t } = useTranslation(['categories', 'rules']);
  const who = useWho();

  const reasons = (c: CategoryListRow) => {
    const always = { text: t('words.always'), scope: c.applies_to };
    // Blocked for everyone at all times: a schedule adds nothing.
    if (c.applies_to.is_global) return [always];
    const during = c.schedules.map((schedule) => ({
      text: t('words.during', { schedule: schedule.name }),
      scope: schedule.applies_to,
    }));
    return isSet(c.applies_to) ? [always, ...during] : during;
  };

  return (c: CategoryListRow): { says: string; who: string } => {
    if (!c.service_enabled) return { says: t('words.off'), who: who(NOBODY) };
    const found = reasons(c);
    if (!found.length) return { says: t('words.never'), who: who(NOBODY) };

    const targets = found.map((reason) => who(reason.scope));
    const allTheSame = new Set(targets).size === 1;
    const says = found.map((reason) =>
      allTheSame
        ? reason.text
        : t('words.for', {
            blocked: reason.text,
            who: scopeText(reason.scope, t('rules:everyone_inline'), t('rules:no_one_inline')),
          }),
    );
    return {
      says: [...says, ...(c.domain_count ? [] : [t('words.empty')])].join('. '),
      who: who(together(found.map((reason) => reason.scope))),
    };
  };
}
