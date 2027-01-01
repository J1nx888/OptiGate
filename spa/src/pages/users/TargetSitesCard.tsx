import Button from '@mui/material/Button';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import type { Scope } from '@/api/endpoints/allowlist';
import {
  type SitesOf,
  type SitesTarget,
  type TargetSite,
  usersApi,
  useTargetSitesQuery,
} from '@/api/endpoints/users';
import { PaginationBar } from '@/components/PaginationBar';
import { QueryState } from '@/components/QueryState';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { AddSiteForm } from '@/pages/domains/AddSiteForm';
import { DOMAIN_INVALIDATE } from '@/pages/domains/shared';
import { useSiteRow } from '@/pages/domains/useSiteRow';
import { ListRow, ListRows } from '@/components/rows/ListRow';
import { RuleListCard } from '@/pages/rules/RuleListCard';
import type { RuleRow } from '@/pages/rules/RuleTable';
import { withFrom } from '@/schedules/links';

import { ChangeRow } from '@/components/rows/ChangeRow';

/** The child or group whose sites they are. */
type Target = SitesTarget & { name: string };

const encoded = ({ kind, id }: Target) => `${kind}:${String(id)}`;

/** The sites a child or a group can open: those named for them, then
 *  everyone's. */
export function TargetSitesCard({ target }: { target: Target }) {
  const { t } = useTranslation(['users', 'domains']);
  const { kind, id, name } = target;
  return (
    <RuleListCard
      title={t(`sites.title.${kind}`, { name })}
      addLabel={t('domains:add.title')}
      addForm={(close) => <AddSiteForm owner={{ kind, id }} onAdded={close} />}
    >
      <Hint>{t('sites.hint', { name })}</Hint>
      <SiteRows target={target} who="named" />
      <EveryonesSites target={target} />
    </RuleListCard>
  );
}

/** Everyone's sites: how many, and which when asked. */
function EveryonesSites({ target }: { target: Target }) {
  const { t } = useTranslation('users');
  const total = useTargetSitesQuery(target, 'everyone', 1, undefined).data?.page.total;
  if (!total) return null;
  return (
    <ListRows label={t('sites.everyone_aria')}>
      <ChangeRow title={t('sites.everyone', { count: total })} action={t('sites.show')}>
        <SiteRows target={target} who="everyone" />
      </ChangeRow>
    </ListRows>
  );
}

function SiteRows({ target, who }: { target: Target; who: SitesOf }) {
  const { t } = useTranslation('users');
  const siteRow = useSiteRow();
  const [page, setPage] = useState(1);
  const [perPage, setPerPage] = useState<number | undefined>(undefined);
  const query = useTargetSitesQuery(target, who, page, perPage);
  return (
    <QueryState query={query}>
      {({ items, page: info }) => (
        <>
          {items.length ? (
            <ListRows label={t(`sites.lists.${who}`, { name: target.name })}>
              {items.map((site) => {
                const row = siteRow(site);
                return <Site key={row.id} target={target} site={site} row={row} />;
              })}
            </ListRows>
          ) : (
            <Hint>{t('sites.empty', { name: target.name })}</Hint>
          )}
          {info.total > Math.min(...info.per_page_options) && (
            <PaginationBar
              info={info}
              onChange={(change) => {
                if ('page' in change) {
                  setPage(change.page);
                } else {
                  setPerPage(change.per_page);
                  setPage(1);
                }
              }}
            />
          )}
        </>
      )}
    </QueryState>
  );
}

/** One site. It can be taken away here only when that is all it takes: any
 *  other is opened, to change it on its own page. */
function Site({ target, site, row }: { target: Target; site: TargetSite; row: RuleRow }) {
  const { t } = useTranslation('users');
  const devices = site.via.flatMap((via) => (via.kind === 'device' ? [via.device_name] : []));
  const byName = site.via.some((via) => via.kind === 'assigned');
  const removable =
    site.type === 'site' && !site.applies_to.is_global && byName && devices.length === 0;
  return (
    <ListRow
      actions={
        removable ? (
          <RemoveSite target={target} siteId={site.id} title={row.title} />
        ) : (
          <Button
            size="small"
            variant="outlined"
            component={RouterLink}
            to={withFrom(row.to, encoded(target))}
            aria-label={t('sites.open_aria', { site: row.title })}
          >
            {t('sites.open')}
          </Button>
        )
      }
    >
      {row.name}
      <Hint component="div">
        {row.says}
        {!site.applies_to.is_global && (
          <WhoFor scope={site.applies_to} devices={devices} byName={byName} />
        )}
      </Hint>
    </ListRow>
  );
}

/** Everyone a site is for, and what one of the child's or group's devices changes. */
function WhoFor({
  scope,
  devices,
  byName,
}: {
  scope: Scope;
  /** The child's or group's devices that are named. */
  devices: string[];
  byName: boolean;
}) {
  const { t } = useTranslation('users');
  const all = [...scope.users, ...scope.groups, ...scope.devices];
  const who = all.join(', ');
  const listed = devices.join(', ');
  return (
    <>
      <div>{t('sites.who', { who, count: all.length })}</div>
      {!byName && all.length > devices.length && (
        <div>{t('sites.only_on', { devices: listed })}</div>
      )}
      {byName && devices.length > 0 && <div>{t('sites.also_on', { devices: listed })}</div>}
    </>
  );
}

function RemoveSite({ target, siteId, title }: { target: Target; siteId: number; title: string }) {
  const { t } = useTranslation('users');
  const confirm = useConfirm();
  const remove = useActionMutation({
    mutationFn: usersApi.removeSite,
    invalidate: DOMAIN_INVALIDATE,
  });
  const { kind, name } = target;
  return (
    <Button
      size="small"
      variant="outlined"
      color="error"
      disabled={remove.isPending}
      aria-label={t(`sites.take_off_aria.${kind}`, { site: title })}
      onClick={async () => {
        const ok = await confirm({
          body: t('sites.confirm_remove', { name, site: title }),
          confirmLabel: t(`sites.take_off.${kind}`),
        });
        if (ok) remove.mutate({ target, siteId });
      }}
    >
      {t(`sites.take_off.${kind}`)}
    </Button>
  );
}
