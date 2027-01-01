import { describe, expect, it } from 'vitest';

import { matchesSearch, parseSearch } from './tableSearch';

// One Events row: source, severity, message.
const stall = ['arp_stall', 'error', 'ARP send counter for Tablet (192.168.1.200) stalled at 4'];
const other = ['arp_stall', 'recovery', 'ARP send counter for 192.168.1.201 resumed'];
const sync = ['technitium_sync', 'error', 'Technitium sync failed: 192.168.1.200 timed out'];

const match = (q: string, row: string[]) => matchesSearch(parseSearch(q), row);

describe('table search', () => {
  it('every word must match, each in any column (the owner case)', () => {
    expect(match('arp_stall 192.168.1.200', stall)).toBe(true);
    expect(match('arp_stall 192.168.1.200', other)).toBe(false);
    expect(match('arp_stall 192.168.1.200', sync)).toBe(false);
  });

  it('words need not be next to each other, and case does not matter', () => {
    expect(match('tablet STALLED', stall)).toBe(true);
  });

  it('OR (or |) gives either', () => {
    expect(match('192.168.1.200 OR 192.168.1.201', other)).toBe(true);
    expect(match('arp_stall .200 | arp_stall .201', sync)).toBe(false);
    expect(match('arp_stall .200 | arp_stall .201', other)).toBe(true);
    // Lower-case "or" is just a word.
    expect(match('192.168.1.200 or 192.168.1.201', other)).toBe(false);
  });

  it('quotes keep a phrase together', () => {
    expect(match('"send counter"', stall)).toBe(true);
    expect(match('"counter send"', stall)).toBe(false);
    expect(match('"send counter', stall)).toBe(true); // unclosed quote: still a phrase
  });

  it('a leading minus leaves rows out', () => {
    expect(match('192.168.1.200 -technitium_sync', stall)).toBe(true);
    expect(match('192.168.1.200 -technitium_sync', sync)).toBe(false);
    expect(match('-"sync failed"', sync)).toBe(false);
    expect(match('-', stall)).toBe(false); // a lone "-" is a word to find
  });

  it('empty or stray operators match everything', () => {
    expect(parseSearch('   ')).toEqual([]);
    expect(match('', sync)).toBe(true);
    expect(match('OR', sync)).toBe(true);
  });
});
