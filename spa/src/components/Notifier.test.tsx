import { act, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { pushNotice } from '@/stores/noticeStore';
import { renderPage } from '@/test/renderWithProviders';

describe('Notifier', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it('translates the server code and hides a success after 6 s', () => {
    vi.useFakeTimers();
    renderPage(<div />);
    act(() => {
      pushNotice({ code: 'auth.logout.done', text: 'x', params: {}, level: 'success' });
    });
    expect(screen.getByText('Signed out.')).toBeInTheDocument();
    act(() => {
      vi.advanceTimersByTime(6500);
    });
    expect(screen.queryByText('Signed out.')).not.toBeInTheDocument();
  });

  it('keeps an error until it is dismissed', () => {
    vi.useFakeTimers();
    renderPage(<div />);
    act(() => {
      pushNotice({ code: 'no.such.code', text: 'It failed.', params: {}, level: 'error' });
    });
    act(() => {
      vi.advanceTimersByTime(60_000);
    });
    expect(screen.getByRole('alert')).toHaveTextContent('It failed.');
  });

  it('shows queued notices one at a time', () => {
    renderPage(<div />);
    act(() => {
      pushNotice({ code: 'a', text: 'First.', params: {}, level: 'success' });
      pushNotice({ code: 'b', text: 'Second.', params: {}, level: 'success' });
    });
    expect(screen.getByText('First.')).toBeInTheDocument();
    expect(screen.queryByText('Second.')).not.toBeInTheDocument();
  });
});
