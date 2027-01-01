import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { type Location, Navigate, useLocation, useSearchParams } from 'react-router';

import { BackLink } from '@/components/BackLink';
import { PageTabs } from '@/components/PageTabs';

import { IntegrationCard } from './IntegrationCard';
import { firstTab, type IntegrationTab, TAB, TAB_PARAM } from './tabs';
import type { PageText } from './text';

/** The page of every integration (internal #771): what it is and how it is now,
 *  one way to add to it, then its parts. */
export function IntegrationPage({
  text,
  enabled,
  requests,
  opensOnWaiting = requests > 0,
  addForm,
  warning,
  tabs,
}: {
  text: PageText;
  enabled: boolean;
  /** Children's requests that wait. */
  requests: number;
  /** Something in its Waiting part needs an answer. */
  opensOnWaiting?: boolean;
  /** The form; it calls `close` once it has added something. */
  addForm: (close: () => void) => ReactNode;
  /** Something that stops it from working, shown whichever part is open. */
  warning?: ReactNode;
  tabs: Record<IntegrationTab, ReactNode>;
}) {
  const { t } = useTranslation('integrations');
  const { hash, state } = useLocation() as Location<unknown>;
  const [params] = useSearchParams();

  // In the address from the start, so answering the last request doesn't
  // move a parent to another part.
  if (!params.has(TAB_PARAM)) {
    const to = new URLSearchParams(params);
    to.set(TAB_PARAM, firstTab(enabled, opensOnWaiting));
    return <Navigate replace to={{ search: to.toString(), hash }} state={state} />;
  }

  return (
    <>
      <BackLink listPath="/integrations" listLabel={t('page.all')} />
      <IntegrationCard text={text} enabled={enabled} addForm={addForm} />
      {warning}
      <PageTabs
        label={t('page.parts')}
        tabs={[
          { id: TAB.waiting, label: t('page.waiting'), count: requests, content: tabs.waiting },
          { id: TAB.approved, label: text('page.approved'), content: tabs.approved },
          { id: TAB.children, label: t('page.children'), content: tabs.children },
          { id: TAB.setup, label: t('page.setup'), content: tabs.setup },
        ]}
      />
    </>
  );
}
