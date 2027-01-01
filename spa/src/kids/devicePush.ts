import type { AlertsSubscription } from './api';

/** The push-only worker (dashboard/static/kids/push-worker.js). Its scope
 *  leaves out the page itself, so it never controls the page. */
export const PUSH_WORKER = '/kids/push-worker.js';
const PUSH_SCOPE = '/kids/';
const INSTALLED_QUERY = '(display-mode: standalone)';

/** This browser's push subscription for the Kids Dashboard (internal #265). */
export class DevicePush {
  constructor(
    private readonly browser: {
      navigator: Navigator;
      Notification?: typeof Notification;
      PushManager?: unknown;
      matchMedia: (query: string) => MediaQueryList;
    } = window,
  ) {}

  get supported(): boolean {
    return (
      'serviceWorker' in this.browser.navigator &&
      this.browser.PushManager !== undefined &&
      this.browser.Notification !== undefined
    );
  }

  get blocked(): boolean {
    return this.browser.Notification?.permission === 'denied';
  }

  private get container(): ServiceWorkerContainer {
    return this.browser.navigator.serviceWorker;
  }

  async current(): Promise<PushSubscription | null> {
    const registration = await this.container.getRegistration(PUSH_SCOPE);

    return registration ? registration.pushManager.getSubscription() : null;
  }

  /** Asks the browser, registers the worker and subscribes with the box's key. */
  async turnOn(publicKey: string): Promise<AlertsSubscription | null> {
    const notifications = this.browser.Notification;

    if (!notifications || (await notifications.requestPermission()) !== 'granted') return null;

    const registration = await this.activeRegistration();
    const key = DevicePush.decodeKey(publicKey);
    let subscription: PushSubscription;

    try {
      subscription = await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: key,
      });
    } catch {
      // Subscribed earlier with a key the box no longer has.
      await (await registration.pushManager.getSubscription())?.unsubscribe();
      subscription = await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: key,
      });
    }

    const json = subscription.toJSON();

    return {
      endpoint: json.endpoint ?? subscription.endpoint,
      keys: { p256dh: json.keys?.p256dh ?? '', auth: json.keys?.auth ?? '' },
      installed: this.browser.matchMedia(INSTALLED_QUERY).matches,
    };
  }

  /** Unsubscribes; the endpoint the box should forget, if there was one. */
  async turnOff(): Promise<string | null> {
    const subscription = await this.current();

    if (!subscription) return null;

    await subscription.unsubscribe();

    return subscription.endpoint;
  }

  /** With alerts off for the household, no worker is left behind. */
  async forget(): Promise<void> {
    if (!this.supported) return;

    await (await this.container.getRegistration(PUSH_SCOPE))?.unregister();
  }

  private async activeRegistration(): Promise<ServiceWorkerRegistration> {
    const registration = await this.container.register(PUSH_WORKER, { scope: PUSH_SCOPE });
    const worker = registration.installing ?? registration.waiting ?? registration.active;

    if (worker && worker.state !== 'activated') {
      await new Promise<void>((resolve, reject) => {
        worker.addEventListener('statechange', () => {
          if (worker.state === 'activated') resolve();
          if (worker.state === 'redundant') reject(new Error('the worker did not start'));
        });
      });
    }

    return registration;
  }

  static decodeKey(base64url: string): Uint8Array<ArrayBuffer> {
    const base64 = base64url.replace(/-/g, '+').replace(/_/g, '/');
    const binary = atob(base64 + '='.repeat((4 - (base64.length % 4)) % 4));

    return Uint8Array.from(binary, (character) => character.charCodeAt(0));
  }
}
