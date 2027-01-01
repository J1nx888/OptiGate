import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { server } from '@/test/msw/server';
import { NewerAnswer } from '@/test/NewerAnswer';
import { renderPage } from '@/test/renderWithProviders';

import { BedtimeAppsSection } from './BedtimeApps';

const BEDTIME = '/api/v1/devices/1/managed/bedtime-apps';

describe('BedtimeAppsSection', () => {
  it('saves the apps that keep working at bedtime', async () => {
    let body: unknown = null;
    server.use(
      http.put(BEDTIME, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({
          notice: {
            code: 'screen_time.bedtime_saved',
            text: 'Saved.',
            params: {},
            level: 'success',
          },
        });
      }),
    );
    renderPage(
      <BedtimeAppsSection
        deviceId={1}
        person="Alex"
        bedtime={{
          apps: [{ package: 'com.example.music', label: 'Music' }],
          known: [{ package: 'com.example.game', label: 'A Game' }],
        }}
      />,
    );

    const group = screen.getByRole('group', { name: 'Bedtime apps for Alex' });
    expect(within(group).getByRole('checkbox', { name: 'Music' })).toBeChecked();
    expect(screen.getByRole('button', { name: 'Save apps' })).toBeDisabled();
    await userEvent.click(within(group).getByRole('checkbox', { name: 'A Game' }));
    await userEvent.click(screen.getByRole('button', { name: 'Save apps' }));

    await waitFor(() => {
      expect(body).toEqual({ packages: ['com.example.music', 'com.example.game'] });
    });
  });

  it('shows apps chosen elsewhere meanwhile', async () => {
    const music = { package: 'com.example.music', label: 'Music' };
    renderPage(
      <NewerAnswer first={{ apps: [], known: [music] }} next={{ apps: [music], known: [music] }}>
        {(bedtime) => <BedtimeAppsSection deviceId={1} person="Alex" bedtime={bedtime} />}
      </NewerAnswer>,
    );
    await userEvent.click(screen.getByRole('button', { name: 'newer answer' }));
    expect(screen.getByRole('checkbox', { name: 'Music' })).toBeChecked();
    expect(screen.getByRole('button', { name: 'Save apps' })).toBeDisabled();
  });

  it('says when no phone has reported apps', () => {
    renderPage(<BedtimeAppsSection deviceId={1} person="Alex" bedtime={{ apps: [], known: [] }} />);

    expect(screen.getByText('No managed phone has reported its apps yet.')).toBeInTheDocument();
  });
});
