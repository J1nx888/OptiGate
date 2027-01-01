import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { visuallyHidden } from '@mui/utils';
import { useTranslation } from 'react-i18next';

import { type DevicesResponse, useDevicesQuery } from '@/api/endpoints/devices';
import { PageTabs } from '@/components/PageTabs';
import { QueryState } from '@/components/QueryState';
import { type ListParams, useListParams } from '@/hooks/useListParams';
import { WholeHouse } from '@/pages/home/WholeHouse';
import { DialogButton } from '@/pages/users/DialogButton';

import { AddDeviceForm } from './AddDeviceForm';
import { AllDevicesTab } from './AllDevicesTab';
import { AwayTab } from './away/AwayTab';
import { GroupsTab } from './GroupsTab';
import { NewDevicesCard } from './NewDevicesCard';
import { SpoofCard } from './SpoofCard';
import { DEVICES_TABS, type DevicesTab, OWNER_PARAM } from './tabs';
import { WithoutOwnerCard } from './WithoutOwnerCard';

/** Every device in the house, and which ones OptiGate filters (internal #771). */
export function DevicesPage() {
  const { t } = useTranslation('nav');
  const params = useListParams();
  const query = useDevicesQuery({
    q: params.q,
    owner: params.get(OWNER_PARAM) ?? '',
    page: params.page,
    per_page: params.perPage,
  });
  return (
    <>
      {/* The top bar shows it. */}
      <Typography component="h1" sx={visuallyHidden}>
        {t('devices')}
      </Typography>
      <QueryState query={query}>
        {(data) => <Household data={data} params={params} asOf={query.dataUpdatedAt} />}
      </QueryState>
    </>
  );
}

function Household({
  data,
  params,
  asOf,
}: {
  data: DevicesResponse;
  params: ListParams;
  asOf: number;
}) {
  const { t } = useTranslation(['devices', 'nav']);
  const tabs: Record<DevicesTab, { label: string; content: React.ReactNode }> = {
    devices: {
      label: t('nav:all_devices'),
      content: <AllDevicesTab data={data} params={params} asOf={asOf} />,
    },
    groups: { label: t('nav:device_groups'), content: <GroupsTab groups={data.groups} /> },
    away: { label: t('nav:away_from_home'), content: <AwayTab /> },
  };
  return (
    <>
      <Stack
        direction="row"
        useFlexGap
        sx={{ flexWrap: 'wrap', gap: 1, alignItems: 'center', mb: 2 }}
      >
        <WholeHouse pausedAt={data.household_paused_at} />
        <DialogButton label={t('add.title')}>
          {(close) => <AddDeviceForm options={data.assignment_options} onAdded={close} />}
        </DialogButton>
      </Stack>
      {data.spoof_quarantine.length > 0 && <SpoofCard rows={data.spoof_quarantine} />}
      {data.pending.length > 0 && (
        <NewDevicesCard devices={data.pending} options={data.assignment_options} asOf={asOf} />
      )}
      {data.without_owner.length > 0 && (
        <WithoutOwnerCard devices={data.without_owner} options={data.assignment_options} />
      )}
      <PageTabs label={t('nav:devices')} tabs={DEVICES_TABS.map((id) => ({ id, ...tabs[id] }))} />
    </>
  );
}
