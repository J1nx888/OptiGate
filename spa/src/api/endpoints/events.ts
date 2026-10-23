import { useQuery } from '@tanstack/react-query';

import { api } from '../client';

export type EventSeverity = 'error' | 'info' | 'recovery';

export interface SystemEvent {
  id: number;
  ts: string;
  source: string;
  severity: EventSeverity;
  message: string;
}

export interface EventsResponse {
  items: SystemEvent[];
  limit: number;
}

export const eventKeys = { list: ['events'] as const };

export function useEventsQuery() {
  return useQuery({
    queryKey: eventKeys.list,
    queryFn: async () => (await api.get<EventsResponse>('/events')).data,
    refetchInterval: 60_000, // deliberate change D10-1 (the internal planning notes §8)
  });
}
