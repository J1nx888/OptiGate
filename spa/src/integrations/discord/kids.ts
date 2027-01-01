import type { KidsCard } from '@/integrations/kids';

import { ConnectCard } from './ConnectCard';

/** Connect Discord on the Kids Dashboard (internal #140 step B6). */
export const KIDS: KidsCard = { key: 'discord', Card: ConnectCard };
