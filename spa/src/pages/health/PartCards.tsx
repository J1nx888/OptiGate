import type { ReactNode } from 'react';

import {
  type AreaKey,
  type AreaStatus,
  type HealthHostView,
  type HealthInterceptionView,
  useHealthQuery,
} from '@/api/endpoints/health';
import { QueryState } from '@/components/QueryState';

import { CategoryListsCard } from './CategoryListsCard';
import { DnsPinningCard } from './DnsPinningCard';
import { DnsServerCard } from './DnsServerCard';
import {
  ArpStallsCard,
  DevicePerformanceCard,
  HostTuningCard,
  Ipv6Card,
  PollerCard,
} from './HostCards';
import { InterceptionNotRunningCard, SubsystemCards } from './InterceptionCards';
import { NicCard } from './NicCard';
import { ReportLogCard } from './ReportLogCard';
import { SafetyCheckerCard } from './SafetyCheckerCard';

const INTERCEPTION_CARDS: Partial<Record<AreaKey, (view: HealthInterceptionView) => ReactNode>> = {
  filtering: (view) =>
    view.interception ? (
      <SubsystemCards interception={view.interception} view={view} />
    ) : (
      <InterceptionNotRunningCard />
    ),
  dns: (view) => <DnsServerCard dns={view.dns} />,
  dns_pinning: (view) => <DnsPinningCard pin={view.dns_pinning} />,
  arp_stalls: (view) => <ArpStallsCard arp={view.arp_stalls} />,
  report_log: (view) => <ReportLogCard log={view.report_log} />,
  category_lists: (view) => <CategoryListsCard lists={view.category_lists} />,
};

const networkCard = (view: HealthHostView) => (
  <NicCard
    nic={view.nic}
    live={view.nic_live}
    collectorRunning={view.diagnostic_poller.state === 'running'}
  />
);

const HOST_CARDS: Partial<Record<AreaKey, (view: HealthHostView) => ReactNode>> = {
  nic: networkCard,
  nic_live: networkCard,
  poller: (view) => <PollerCard poller={view.diagnostic_poller} />,
  device: (view) => (
    <DevicePerformanceCard device={view.device_performance} thresholds={view.thresholds} />
  ),
  ipv6: (view) => <Ipv6Card ipv6={view.ipv6} />,
  tuning: (view) => <HostTuningCard tuning={view.host_tuning} />,
  safety_checker: (view) => <SafetyCheckerCard checker={view.safety_checker} />,
};

function InterceptionPart({ area }: { area: AreaKey }) {
  const query = useHealthQuery('interception');
  return <QueryState query={query}>{(view) => INTERCEPTION_CARDS[area]?.(view)}</QueryState>;
}

function HostPart({ area }: { area: AreaKey }) {
  const query = useHealthQuery('host');
  return <QueryState query={query}>{(view) => HOST_CARDS[area]?.(view)}</QueryState>;
}

/** Everything technical about one part of the box. Asked for only when a
 *  parent opens it. */
export function PartCards({ area, page }: Pick<AreaStatus, 'area' | 'page'>) {
  return page === 'host' ? <HostPart area={area} /> : <InterceptionPart area={area} />;
}
