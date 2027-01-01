import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it, vi } from 'vitest';

import { server } from '@/test/msw/server';
import { renderWatch } from '@/test/renderWatch';

import { AlertsBar } from './AlertsBar';
import type { AlertsOffer } from './api';
import { DevicePush, PUSH_WORKER } from './devicePush';

const KEY =
  'BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4';
const ENDPOINT = 'https://fcm.googleapis.com/fcm/send/abc';
const OFFERED: AlertsOffer = { offered: true, public_key: KEY, subscribed: false };

interface FakeSubscription {
  endpoint: string;
  unsubscribe: () => Promise<boolean>;
  toJSON: () => object;
}

/** The browser's push APIs, as DevicePush uses them. */
class FakeBrowser {
  permission: NotificationPermission = 'default';
  answer: NotificationPermission = 'granted';
  registered = false;
  subscription: FakeSubscription | null = null;
  readonly unsubscribed = vi.fn();
  readonly unregistered = vi.fn();
  readonly subscribe = vi.fn((_options: PushSubscriptionOptionsInit) => {
    this.subscription = {
      endpoint: ENDPOINT,
      unsubscribe: () => {
        this.unsubscribed();
        this.subscription = null;
        return Promise.resolve(true);
      },
      toJSON: () => ({ endpoint: ENDPOINT, keys: { p256dh: 'p256dh-key', auth: 'auth-key' } }),
    };
    return Promise.resolve(this.subscription);
  });
  readonly register = vi.fn((_url: string, _options: RegistrationOptions) => {
    this.registered = true;
    return Promise.resolve(this.registration);
  });

  private readonly registration = {
    installing: null,
    waiting: null,
    active: { state: 'activated' },
    pushManager: {
      subscribe: this.subscribe,
      getSubscription: () => Promise.resolve(this.subscription),
    },
    unregister: () => {
      this.unregistered();
      this.registered = false;
      return Promise.resolve(true);
    },
  };

  requestPermission(): Promise<NotificationPermission> {
    this.permission = this.answer;
    return Promise.resolve(this.answer);
  }

  device(supported = true): DevicePush {
    return new DevicePush({
      navigator: {
        serviceWorker: {
          register: this.register,
          getRegistration: () => Promise.resolve(this.registered ? this.registration : undefined),
        },
      } as unknown as Navigator,
      Notification: this as unknown as typeof Notification,
      PushManager: supported ? {} : undefined,
      matchMedia: () => ({ matches: true }) as MediaQueryList,
    });
  }
}

function catchPosts() {
  const posts: { url: string; body: unknown }[] = [];
  server.use(
    http.post('/kids/api/v1/alerts', async ({ request }) => {
      posts.push({ url: 'add', body: await request.json() });
      return HttpResponse.json({ ok: true }, { status: 201 });
    }),
    http.post('/kids/api/v1/alerts/remove', async ({ request }) => {
      posts.push({ url: 'remove', body: await request.json() });
      return HttpResponse.json({ ok: true });
    }),
    http.get('/kids/api/v1/home', () => HttpResponse.json({ known: false })),
  );
  return posts;
}

describe('AlertsBar', () => {
  it('shows nothing and leaves no worker behind when alerts are not offered', async () => {
    const browser = new FakeBrowser();
    browser.registered = true;
    const { container } = renderWatch(
      <AlertsBar
        offer={{ offered: false, public_key: null, subscribed: false }}
        device={browser.device()}
      />,
    );

    await waitFor(() => {
      expect(browser.unregistered).toHaveBeenCalled();
    });
    expect(container).toBeEmptyDOMElement();
  });

  it('shows nothing in a browser that cannot receive alerts', async () => {
    const browser = new FakeBrowser();
    const { container } = renderWatch(<AlertsBar offer={OFFERED} device={browser.device(false)} />);

    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(container).toBeEmptyDOMElement();
  });

  it('turns alerts on with the box key and tells the box about this browser', async () => {
    const posts = catchPosts();
    const browser = new FakeBrowser();
    renderWatch(<AlertsBar offer={OFFERED} device={browser.device()} />);

    await userEvent.click(await screen.findByRole('button', { name: 'Alerts off' }));
    expect(
      screen.getByText('Get a notification when a parent says yes. Only on this device.'),
    ).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: 'Turn on alerts' }));

    await waitFor(() => {
      expect(posts).toHaveLength(1);
    });
    expect(browser.register).toHaveBeenCalledWith(PUSH_WORKER, { scope: '/kids/' });
    expect(browser.subscribe).toHaveBeenCalledWith({
      userVisibleOnly: true,
      applicationServerKey: DevicePush.decodeKey(KEY),
    });
    expect(posts[0]).toEqual({
      url: 'add',
      body: {
        endpoint: ENDPOINT,
        keys: { p256dh: 'p256dh-key', auth: 'auth-key' },
        installed: true,
      },
    });
  });

  it('sends nothing when the child says no to the browser prompt', async () => {
    const posts = catchPosts();
    const browser = new FakeBrowser();
    browser.answer = 'denied';
    renderWatch(<AlertsBar offer={OFFERED} device={browser.device()} />);

    await userEvent.click(await screen.findByRole('button', { name: 'Alerts off' }));
    await userEvent.click(screen.getByRole('button', { name: 'Turn on alerts' }));

    expect(
      await screen.findByText(
        "Notifications are blocked for this site. Allow them in the browser's site settings.",
      ),
    ).toBeVisible();
    expect(browser.register).not.toHaveBeenCalled();
    expect(posts).toEqual([]);
  });

  it('turns alerts off and tells the box to forget this browser', async () => {
    const posts = catchPosts();
    const browser = new FakeBrowser();
    browser.registered = true;
    browser.permission = 'granted';
    await browser.subscribe({});
    renderWatch(<AlertsBar offer={{ ...OFFERED, subscribed: true }} device={browser.device()} />);

    await userEvent.click(await screen.findByRole('button', { name: 'Alerts on' }));
    expect(screen.getByText('Alerts are on for this device.')).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: 'Turn off' }));

    await waitFor(() => {
      expect(posts).toEqual([{ url: 'remove', body: { endpoint: ENDPOINT } }]);
    });
    expect(browser.unsubscribed).toHaveBeenCalled();
  });

  it('shows alerts as off when a parent removed this device from the box', async () => {
    const browser = new FakeBrowser();
    browser.registered = true;
    browser.permission = 'granted';
    await browser.subscribe({});
    renderWatch(<AlertsBar offer={OFFERED} device={browser.device()} />);

    expect(await screen.findByRole('button', { name: 'Alerts off' })).toBeVisible();
  });

  it('says how to allow notifications when the browser blocks them', async () => {
    const browser = new FakeBrowser();
    browser.permission = 'denied';
    renderWatch(<AlertsBar offer={OFFERED} device={browser.device()} />);

    await userEvent.click(await screen.findByRole('button', { name: 'Alerts off' }));

    expect(
      screen.getByText(
        "Notifications are blocked for this site. Allow them in the browser's site settings.",
      ),
    ).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Turn on alerts' })).not.toBeInTheDocument();
  });

  it('decodes the box key from base64url', () => {
    expect(Array.from(DevicePush.decodeKey('AQID_-8'))).toEqual([1, 2, 3, 255, 239]);
  });
});
