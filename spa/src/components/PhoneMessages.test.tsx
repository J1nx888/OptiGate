import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { beforeEach, describe, expect, it } from 'vitest';

import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { EveryoneMessagesCard, PersonMessagesCard, PhoneMessagesSection } from './PhoneMessages';

const notice = () =>
  HttpResponse.json(
    {
      notice: {
        code: 'managed.messages.sent',
        text: 'Message sent.',
        params: {},
        level: 'success',
      },
    },
    { status: 201 },
  );

const SENT = {
  id: 'b1',
  sender: 'Mom',
  text: 'Dinner is ready',
  sent_at: '2026-11-24T22:00:00Z',
  phones: [
    { device_id: 1, label: 'Alex phone', state: 'opened', delivered_at: null, opened_at: null },
    { device_id: 2, label: 'Alex tablet', state: 'sent', delivered_at: null, opened_at: null },
    { device_id: 3, label: 'Sam phone', state: 'blocked', delivered_at: null, opened_at: null },
  ],
};

describe('PhoneMessagesSection', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it('sends a quick message from the remembered sender', async () => {
    window.localStorage.setItem('optigate.message-sender', 'Dad');
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/devices/1/managed/messages', async ({ request }) => {
        sent.push(await request.json());
        return notice();
      }),
    );
    renderPage(<PhoneMessagesSection target={{ kind: 'device', id: 1 }} hint="Send one." />);

    expect(screen.getByLabelText('From')).toHaveValue('Dad');
    await userEvent.click(screen.getByRole('button', { name: 'Time to come home' }));
    await userEvent.click(screen.getByRole('button', { name: 'Send' }));

    await waitFor(() => {
      expect(sent).toEqual([{ sender: 'Dad', text: 'Time to come home' }]);
    });
    await waitFor(() => {
      expect(screen.getByLabelText('Message')).toHaveValue('');
    });
  });

  it('keeps what is typed while the message before it is being sent', async () => {
    window.localStorage.setItem('optigate.message-sender', 'Dad');
    let answer: () => void = () => undefined;
    const answered = new Promise<void>((resolve) => {
      answer = resolve;
    });
    server.use(
      http.post('/api/v1/devices/1/managed/messages', async () => {
        await answered;
        return notice();
      }),
    );
    renderPage(<PhoneMessagesSection target={{ kind: 'device', id: 1 }} hint="Send one." />);

    await userEvent.click(screen.getByRole('button', { name: 'Dinner is ready' }));
    await userEvent.click(screen.getByRole('button', { name: 'Send' }));
    await userEvent.type(screen.getByLabelText('Message'), ', wash your hands');
    answer();

    expect(await screen.findByText(/^Message sent\./)).toBeInTheDocument();
    expect(screen.getByLabelText('Message')).toHaveValue('Dinner is ready, wash your hands');
  });

  it('needs a sender and a text', async () => {
    renderPage(<PhoneMessagesSection target={{ kind: 'device', id: 1 }} hint="Send one." />);

    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
    await userEvent.type(screen.getByLabelText('Message'), 'Hello');
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
    await userEvent.type(screen.getByLabelText('From'), 'Mom');
    expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled();
    expect(window.localStorage.getItem('optigate.message-sender')).toBeNull();
  });

  it("shows each phone's state in a person's log", async () => {
    server.use(
      http.get('/api/v1/users/7/messages', () =>
        HttpResponse.json({ messages: [SENT], phones: 2 }),
      ),
    );
    renderPage(<PersonMessagesCard userId={7} name="Alex" />);

    expect(await screen.findByText('Message Alex')).toBeInTheDocument();
    expect(screen.getByText(/all 2 of Alex's phones/)).toBeInTheDocument();
    expect(screen.getByText('Alex phone: Opened or dismissed')).toBeInTheDocument();
    expect(screen.getByText('Alex tablet: Waiting for the phone')).toBeInTheDocument();
    expect(
      screen.getByText('Sam phone: Not shown: notifications are off on the phone'),
    ).toBeInTheDocument();
  });

  it('hides the person and household cards without a phone to reach', async () => {
    const { container } = renderPage(
      <>
        <PersonMessagesCard userId={7} name="Alex" />
        <EveryoneMessagesCard />
      </>,
    );

    await waitFor(() => {
      expect(container).toBeEmptyDOMElement();
    });
  });

  it('sends to every phone', async () => {
    const sent: unknown[] = [];
    server.use(
      http.get('/api/v1/managed/messages', () => HttpResponse.json({ messages: [], phones: 3 })),
      http.post('/api/v1/managed/messages', async ({ request }) => {
        sent.push(await request.json());
        return notice();
      }),
    );
    renderPage(<EveryoneMessagesCard />);

    expect(await screen.findByText(/all 3 phones/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Dinner is ready' }));
    await userEvent.type(screen.getByLabelText('From'), 'Mom');
    await userEvent.click(screen.getByRole('button', { name: 'Send' }));

    await waitFor(() => {
      expect(sent).toEqual([{ sender: 'Mom', text: 'Dinner is ready' }]);
    });
  });
});
