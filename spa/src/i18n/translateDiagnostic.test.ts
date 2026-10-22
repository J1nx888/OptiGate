import i18next from 'i18next';
import { describe, expect, it } from 'vitest';

import patterns from './diagnosticPatterns.json';
import health from './locales/en/health.json';
import i18n from './index';
import { translateDiagnostic, translateOffers } from './translateDiagnostic';

const t = i18n.getFixedT('en', 'health');

/** One real example per table entry (shapes from the producers named in
 *  diagnosticPatterns.json). In English every translation must reproduce
 *  its input exactly: a round-trip proves the placeholders line up. */
const EXAMPLES: Record<string, string> = {
  temp_alarm: 'coretemp Package id 0 is signalling a temperature alarm (80 °C)',
  temp_near_limit: 'acpitz temp1 is at 95.5 °C, near its 100 °C limit',
  disk_full: 'Disk / is 95% full',
  memory_low: 'Only 5% of memory is available',
  swap_used: 'Swap is 60% used',
  nic_slow:
    'Network link enp1s0 came up at 100 Mb/s half duplex -- usually a cable or port problem',
  nic_down: 'Network link enp1s0 is down',
  memory_errors_uncorrected: '1 uncorrected memory error(s) since boot -- the RAM may be failing',
  memory_errors_corrected: '3 corrected memory error(s) since boot',
  drive_state: "Drive nvme0 (Samsung SSD 980) is in state 'resetting'",
  row_cpu: '4 cores, 7.5% busy (1.2% handling network traffic), load 0.52 / 0.4 / 0.31',
  row_cpu_measuring: '4 cores, measuring, load 0.1 / 0.1 / 0.1',
  row_memory_swap: '390 MB of 7.6 GB available; swap 60% used',
  row_memory: '5.7 GB of 7.6 GB available',
  row_temp_limit: 'acpitz temp1: 95.5 °C (limit 100 °C)',
  row_temp: 'nvme: 40 °C',
  row_disk: '/: 95% used of 95.4 GB',
  row_network: 'enp1s0 up, 100 Mb/s half duplex; in 1.5 Mb/s, out 2.5 kb/s',
  row_network_measuring: 'enp1s0 down, -1 Mb/s unknown duplex; measuring',
  row_drive: 'nvme0 (Samsung SSD 980): live',
  row_throttle_none: 'none since boot',
  row_throttle: '3 time(s) since boot (core 2, package 1)',
  row_memory_errors: '3 corrected, 0 uncorrected since boot',
  row_uptime_days: '1 d 1 h',
  row_uptime_hours: '1 h 1 min',
  ipv6_internet_prefix:
    'fe80::1 (aa:bb:cc:dd:ee:ff) is offering IPv6 internet access (prefix 2001:db8::/64). OptiGate filters only IPv4, so a device that takes an IPv6 address can reach IPv6 sites around every block, schedule and category.',
  ipv6_internet_dhcpv6:
    'fe80::2 (aa:bb:cc:dd:ee:ff) is offering IPv6 internet access (addresses handed out by DHCPv6). OptiGate filters only IPv4, so a device that takes an IPv6 address can reach IPv6 sites around every block, schedule and category.',
  ipv6_dns:
    "fe80::3 (aa:bb:cc:dd:ee:ff) is announcing an IPv6 DNS server (2001:db8::53). Devices that use it look names up without AdGuard, so DNS blocking doesn't apply to them.",
  ipv6_local_no_route:
    'fe80::4 is announcing IPv6 with only local addresses (fd00:1::/64) and no route to the internet -- typical of a smart-home hub (Thread/Matter). Not a way around filtering on its own.',
  ipv6_local:
    'fe80::5 (aa:bb:cc:dd:ee:ff) is announcing IPv6 with only local addresses (fd00:2::/64) -- typical of a smart-home hub (Thread/Matter). Not a way around filtering on its own.',
  ipv6_no_addresses_no_route:
    'fe80::6 (aa:bb:cc:dd:ee:ff) is announcing IPv6 with no addresses and no route to the internet -- typical of a smart-home hub (Thread/Matter). Not a way around filtering on its own.',
  ipv6_no_addresses:
    'fe80::7 (aa:bb:cc:dd:ee:ff) is announcing IPv6 with no addresses -- typical of a smart-home hub (Thread/Matter). Not a way around filtering on its own.',
  offer_public: 'public addresses from 2001:db8::/64',
  offer_dhcpv6: 'addresses by DHCPv6',
  offer_local: 'local addresses from fd00:1::/64',
  offer_dns: 'DNS server 2001:db8::53',
  offer_route: 'a route to the internet',
  offer_no_route: 'no route to the internet',
  effect_conntrack_liberal: 'downloads start, then slowly stall (packets wrongly marked invalid)',
  effect_conntrack_checksum: 'packets wrongly marked invalid, so downloads stall',
  sni_login_not_picked_up:
    "sni-router hasn't picked up the login saved on the Settings page, so its stats page still uses the previous one. Restarting the sni-router container applies it.",
  sni_login_rejected_at_startup:
    "HAProxy rejected the login last saved on the Settings page, so sni-router started with no stats-page login at all (see 'docker logs optigate-sni-router'). Saving the admin password again writes a fresh copy.",
  sni_login_rejected:
    "HAProxy rejected the login last saved on the Settings page, so its stats page keeps the previous one (see 'docker logs optigate-sni-router'). Saving the admin password again writes a fresh copy.",
  event_cleared: 'Cleared: Disk / is 95% full',
  event_no_longer_seen:
    'No longer seen: fe80::6 (aa:bb:cc:dd:ee:ff) is announcing IPv6 with no addresses and no route to the internet -- typical of a smart-home hub (Thread/Matter). Not a way around filtering on its own.',
  event_throttled:
    'The CPU throttled itself for heat 2 more time(s) (core 2, package 1 since boot)',
  event_tuning_drift:
    'Host tuning drifted (1 setting(s)): net.netfilter.nf_conntrack_tcp_be_liberal is 0, should be 1. Re-apply with: sudo systemctl restart optigate-nic-tuning.service',
  event_tuning_ok: 'Host tuning is back to the expected values',
  event_poller_stopped:
    'Diagnostic poller stopped: no heartbeat for 3 minutes (systemctl status optigate-diagnostic-poller on the host)',
  event_poller_running: 'Diagnostic poller is running again',
};

/** Which entry wins first for each example (proves the table's order). */
function firstMatch(message: string): string | undefined {
  return patterns.find((p) => new RegExp(p.pattern).test(message))?.id;
}

describe('translateDiagnostic', () => {
  it('has an example for every entry, and every entry has an English text', () => {
    expect(Object.keys(EXAMPLES).sort()).toEqual(patterns.map((p) => p.id).sort());
    expect(Object.keys(health.diagnostics).sort()).toEqual(patterns.map((p) => p.id).sort());
    expect(new Set(patterns.map((p) => p.id)).size).toBe(patterns.length);
  });

  it.each(Object.entries(EXAMPLES))('%s round-trips in English', (id, message) => {
    expect(firstMatch(message)).toBe(id);
    expect(translateDiagnostic(t, message)).toBe(message);
  });

  it('leaves an unknown message (e.g. a raw error) unchanged', () => {
    const raw = 'dial tcp 127.0.0.1:9999: connect: connection refused';
    expect(translateDiagnostic(t, raw)).toBe(raw);
  });

  it('translates a nested message through its wrapper', () => {
    // Its own instance: the app itself only allows English.
    const other = i18next.createInstance();
    void other.init({
      lng: 'xx',
      initAsync: false,
      interpolation: { escapeValue: false },
      resources: {
        xx: {
          health: {
            diagnostics: {
              event_cleared: 'Behoben: {{message}}',
              disk_full: 'Platte {{mount}} ist zu {{percent}} % voll',
            },
          },
        },
      },
    });
    const tx = other.getFixedT('xx', 'health');
    expect(translateDiagnostic(tx, 'Cleared: Disk / is 95% full')).toBe(
      'Behoben: Platte / ist zu 95 % voll',
    );
  });

  it('translates the IPv6 offers cell part by part', () => {
    const offers =
      'public addresses from 2001:db8::/64; addresses by DHCPv6; a route to the internet';
    expect(translateOffers(t, offers)).toBe(offers);
  });
});
