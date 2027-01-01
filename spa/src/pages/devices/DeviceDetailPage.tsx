import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useParams } from 'react-router';

import { type DeviceDetail, useDeviceQuery } from '@/api/endpoints/devices';
import { BackLink } from '@/components/BackLink';
import { isNotFound } from '@/components/notFound';
import { NotFoundNotice } from '@/components/NotFoundNotice';
import { QueryState } from '@/components/QueryState';
import { RememberedAccordion } from '@/components/RememberedAccordion';

import { AboutDeviceCard } from './AboutDeviceCard';
import { BlocksCard } from './BlocksCard';
import { DeviceCard } from './DeviceCard';
import { DeviceInfoTable } from './DeviceInfoTable';
import { EnrolmentDialog } from './ManagedPhone';
import { ManagedPhoneCards } from './ManagedPhoneCards';
import { useDeviceName } from './useDeviceName';

/** One device's page. */
export function DeviceDetailPage() {
  const { t } = useTranslation('devices');
  const deviceId = Number(useParams().deviceId);
  const query = useDeviceQuery(deviceId);
  return (
    <>
      <BackLink listPath="/devices" listLabel={t('back_all')} />
      {isNotFound(query) ? (
        <NotFoundNotice query={query} listPath="/devices" listLabel={t('back_all')} />
      ) : (
        <QueryState query={query}>
          {(d) => <DevicePage key={d.device.id} data={d} asOf={query.dataUpdatedAt} />}
        </QueryState>
      )}
    </>
  );
}

/** A phone the OptiGate app manages has its own layout under the top card
 *  (internal #684). The enrolment dialog stays open across the change to it, to
 *  say so. */
function DevicePage({ data, asOf }: { data: DeviceDetail; asOf: number }) {
  const [enrolling, setEnrolling] = useState(false);
  const d = data.device;
  const { peer, managed } = data.away;
  return (
    <>
      <DeviceCard data={data} asOf={asOf} />
      {peer && managed ? (
        <ManagedPhoneCards data={data} peer={peer} managed={managed} />
      ) : (
        <DeviceCards
          data={data}
          onEnrol={() => {
            setEnrolling(true);
          }}
        />
      )}
      {enrolling && (
        <EnrolmentDialog
          name={d.label ?? d.mac_address}
          deviceId={d.id}
          appReady={data.away.app_ready}
          onClose={() => {
            setEnrolling(false);
          }}
        />
      )}
    </>
  );
}

function DeviceCards({ data, onEnrol }: { data: DeviceDetail; onEnrol: () => void }) {
  const { t } = useTranslation('devices');
  const { device } = data;
  return (
    <>
      <BlocksCard
        target="device"
        id={device.id}
        name={useDeviceName()(device)}
        blocking={data}
        notFiltered={device.effective_ignored}
      />
      <AboutDeviceCard data={data} onEnrol={onEnrol} />
      <RememberedAccordion id="device-network" title={t('network_details')} heading="h2">
        <DeviceInfoTable device={device} />
      </RememberedAccordion>
    </>
  );
}
