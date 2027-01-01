import { useTranslation } from 'react-i18next';
import { useParams } from 'react-router';

import { type GroupDetail, useGroupQuery } from '@/api/endpoints/devices';
import { BackLink } from '@/components/BackLink';
import { isNotFound } from '@/components/notFound';
import { NotFoundNotice } from '@/components/NotFoundNotice';
import { QueryState } from '@/components/QueryState';
import { TargetSitesCard } from '@/pages/users/TargetSitesCard';

import { AboutGroupCard } from './AboutGroupCard';
import { BlocksCard } from './BlocksCard';
import { GroupCard } from './GroupCard';
import { GroupDevicesCard } from './GroupDevicesCard';
import { devicesPath } from './tabs';

/** One group's page. */
export function GroupDetailPage() {
  const { t } = useTranslation('devices');
  const query = useGroupQuery(Number(useParams().groupId));
  const list = { listPath: devicesPath('groups'), listLabel: t('back_groups') };
  return (
    <>
      <BackLink {...list} />
      {isNotFound(query) ? (
        <NotFoundNotice query={query} {...list} />
      ) : (
        <QueryState query={query}>
          {(data) => <GroupCards key={data.group.id} data={data} asOf={query.dataUpdatedAt} />}
        </QueryState>
      )}
    </>
  );
}

function GroupCards({ data, asOf }: { data: GroupDetail; asOf: number }) {
  const { id, name, ignored } = data.group;
  return (
    <>
      <GroupCard data={data} />
      <GroupDevicesCard data={data} asOf={asOf} />
      <TargetSitesCard target={{ kind: 'group', id, name }} />
      <BlocksCard target="group" id={id} name={name} blocking={data} notFiltered={ignored} />
      <AboutGroupCard group={data.group} />
    </>
  );
}
