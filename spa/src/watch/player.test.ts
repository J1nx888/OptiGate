import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  type PlayerCallbacks,
  type PlayerKind,
  PROGRESS_MS,
  type ReportPlay,
  runPlayer,
  type WatchPlayer,
} from './player';

// A made-up service's player: what it shows can be changed under it.
let shown = '';
let callbacks: PlayerCallbacks | null = null;
const destroyed = vi.fn();
let fails = false;

const fake: WatchPlayer = {
  shownId: () => shown,
  currentTime: () => 12,
  show: (id) => {
    shown = id;
  },
  destroy: destroyed,
};

const exampleKind: PlayerKind = {
  load: () => (fails ? Promise.reject(new Error('offline')) : Promise.resolve()),
  create: (_mount, item, given) => {
    shown = item.id;
    callbacks = given;
    return fake;
  },
};

const report = vi.fn<ReportPlay>();
const failed = vi.fn();

const closed = vi.fn();

function start(options = {}) {
  return runPlayer(
    exampleKind,
    document.createElement('div'),
    { id: 'show1', start: 0 },
    report,
    failed,
    options,
  );
}

async function started(options = {}) {
  const stop = start(options);
  await vi.waitFor(() => {
    expect(callbacks).not.toBeNull();
  });
  return stop;
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
  shown = '';
  callbacks = null;
  fails = false;
  report.mockReset();
  failed.mockReset();
  destroyed.mockReset();
  closed.mockReset();
});

afterEach(() => {
  vi.useRealTimers();
});

describe('runPlayer', () => {
  it('reports play, progress while playing, and end', async () => {
    await started();
    callbacks?.onState(fake, 'playing');
    vi.advanceTimersByTime(PROGRESS_MS * 2);
    callbacks?.onState(fake, 'ended');
    vi.advanceTimersByTime(PROGRESS_MS);
    expect(report.mock.calls.map((call) => call[1])).toEqual([
      'play',
      'progress',
      'progress',
      'end',
    ]);
    expect(report).toHaveBeenCalledWith('show1', 'play', 12);
  });

  it('reports anything else shown as unapproved and switches back', async () => {
    await started();
    shown = 'other';
    callbacks?.onState(fake, 'playing');
    expect(report).toHaveBeenCalledWith('other', 'unapproved', null);
    expect(shown).toBe('show1');
    expect(report).toHaveBeenCalledTimes(1);
  });

  it('with onClosed, closes instead of switching back', async () => {
    const run = await started({ onClosed: closed });
    callbacks?.onState(fake, 'playing');
    shown = 'other';
    callbacks?.onState(fake, 'other');
    expect(report).toHaveBeenLastCalledWith('other', 'unapproved', null);
    expect(shown).toBe('other');
    expect(destroyed).toHaveBeenCalledTimes(1);
    expect(closed).toHaveBeenCalledTimes(1);
    // Closed: no progress, nothing more reported, no second destroy.
    vi.advanceTimersByTime(PROGRESS_MS * 2);
    callbacks?.onState(fake, 'playing');
    run();
    expect(report.mock.calls.map((call) => call[1])).toEqual(['play', 'unapproved']);
    expect(destroyed).toHaveBeenCalledTimes(1);
  });

  it('with onEnded, takes the player away when it ends, after reporting the end', async () => {
    const ended = vi.fn();
    const run = await started({ onClosed: closed, onEnded: ended });
    callbacks?.onState(fake, 'playing');
    callbacks?.onState(fake, 'ended');
    expect(report.mock.calls.map((call) => call[1])).toEqual(['play', 'end']);
    expect(destroyed).toHaveBeenCalledTimes(1);
    expect(ended).toHaveBeenCalledTimes(1);
    // Whatever it would go on to is never looked at or reported.
    shown = 'next';
    callbacks?.onState(fake, 'playing');
    run.check();
    run();
    expect(report).toHaveBeenCalledTimes(2);
    expect(closed).not.toHaveBeenCalled();
    expect(destroyed).toHaveBeenCalledTimes(1);
  });

  it('with onClosed, a player that shows nothing once playing is closed too', async () => {
    const run = await started({ onClosed: closed });
    shown = '';
    // Before it plays, its script may not know yet.
    callbacks?.onState(fake, 'other');
    run.check();
    expect(closed).not.toHaveBeenCalled();
    callbacks?.onState(fake, 'playing');
    expect(report).toHaveBeenCalledWith('', 'unapproved', null);
    expect(closed).toHaveBeenCalled();
  });

  it('checks on demand, but only once the player has reported a state', async () => {
    const run = await started({ onClosed: closed });
    shown = 'raided';
    run.check();
    expect(closed).not.toHaveBeenCalled();
    shown = 'show1';
    callbacks?.onState(fake, 'other');
    run.check();
    expect(closed).not.toHaveBeenCalled();
    shown = 'raided';
    run.check();
    expect(report).toHaveBeenCalledWith('raided', 'unapproved', null);
    expect(closed).toHaveBeenCalledTimes(1);
  });

  it('reports a pause when stopped or the page is hidden while playing', async () => {
    const stop = await started();
    callbacks?.onState(fake, 'playing');
    window.dispatchEvent(new Event('pagehide'));
    stop();
    window.dispatchEvent(new Event('pagehide'));
    expect(report.mock.calls.map((call) => call[1])).toEqual(['play', 'pause', 'pause']);
    expect(destroyed).toHaveBeenCalled();
  });

  it('says so when the player script cannot load', async () => {
    fails = true;
    start();
    await vi.waitFor(() => {
      expect(failed).toHaveBeenCalled();
    });
  });

  it('makes no player when stopped before the script loads', async () => {
    const stop = start();
    stop();
    await Promise.resolve();
    await Promise.resolve();
    expect(callbacks).toBeNull();
  });
});
