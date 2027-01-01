import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';

import type { SafetyFinding, SafetyFindingDetail, SafetyMark } from '@/api/endpoints/awayFromHome';
import { server } from '@/test/msw/server';

/** A made-up alert as the list has it, for the tests. */
export const listed = (over: Partial<SafetyFinding> = {}): SafetyFinding => ({
  id: 8,
  device_id: 1,
  device: "Ava's phone",
  user_id: 5,
  person: 'Ava',
  kind: 'other_flag',
  category: 'weapons',
  confidence: 'possible',
  found_at: '2026-12-20T14:00:00Z',
  received_at: '2026-12-20T14:00:02Z',
  state: 'new',
  false_alarm: false,
  opened: false,
  self_harm: over.category === 'self_harm',
  found_in: 'picture',
  party: null,
  has_photo: false,
  ...over,
});

/** A text with Riley. */
export const textAlert = (over: Partial<SafetyFinding> = {}): SafetyFinding =>
  listed({ category: 'bullying', found_in: 'text', party: 'Riley', ...over });

type Opened = Partial<Pick<SafetyFindingDetail, 'record' | 'photo' | 'heard'>>;

const notice = (code: string) => ({ code, text: '', params: {}, level: 'success' });
const ALERT = '/api/v1/devices/:device/managed/safety/alerts/:id';

/** A box that holds these alerts, and does what it is asked. `opened` is what
 *  each has once opened, by its id. Returns every request but the lists. */
export function serveAlerts(initial: SafetyFinding[], opened: Record<number, Opened> = {}) {
  const asked: string[] = [];
  let alerts = initial;
  const change = (id: number, over: Partial<SafetyFinding>) => {
    alerts = alerts.map((alert) => (alert.id === id ? { ...alert, ...over } : alert));
  };

  server.use(
    http.get('/api/v1/safety-alerts', () => HttpResponse.json({ alerts })),
    http.get('/api/v1/lookups/entities', () =>
      HttpResponse.json({
        users: [
          { id: 5, label: 'Ava', username: 'ava' },
          { id: 6, label: 'Ben', username: 'ben' },
        ],
        groups: [],
        devices: [],
      }),
    ),
    http.post(`${ALERT}/open`, ({ params }) => {
      const id = Number(params.id);
      asked.push(`open ${String(id)}`);
      change(id, { opened: true });
      const alert = alerts.find((one) => one.id === id);
      return HttpResponse.json({ alert: { ...alert, record: {}, photo: null, ...opened[id] } });
    }),
    http.put('/api/v1/safety-alerts/marks', async ({ request }) => {
      const { ids, ...mark } = (await request.json()) as { ids: number[] } & SafetyMark;
      asked.push(`mark ${ids.join(',')} ${mark.state}${mark.false_alarm ? ' false alarm' : ''}`);
      for (const id of ids) change(id, { ...mark, opened: true });
      return HttpResponse.json({ notice: notice('managed.safety.alert_updated') });
    }),
    http.delete(`${ALERT}/photo`, ({ params }) => {
      asked.push(`delete photo ${String(params.id)}`);
      change(Number(params.id), { has_photo: false, state: 'reviewed' });
      return HttpResponse.json({ notice: notice('managed.safety.photo_deleted') });
    }),
    http.delete(ALERT, ({ params }) => {
      asked.push(`delete ${String(params.id)}`);
      alerts = alerts.filter((alert) => alert.id !== Number(params.id));
      return HttpResponse.json({ notice: notice('managed.safety.alert_deleted') });
    }),
    http.post('/api/v1/devices/:device/managed/safety/alerts/clear', async ({ request }) => {
      const { ids } = (await request.json()) as { ids: number[] };
      asked.push(`clear ${ids.join(',')}`);
      alerts = alerts.filter((alert) => !ids.includes(alert.id));
      return HttpResponse.json({ notice: notice('managed.safety.alerts_cleared') });
    }),
  );
  return asked;
}

/** Opens the only alert on the page, and gives what it shows. */
export async function openOnly(): Promise<HTMLElement> {
  await userEvent.click(await screen.findByRole('button', { name: 'Open' }));
  return screen.findByRole('region');
}
