import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { renderPage } from '@/test/renderWithProviders';

import { SafetyCheckerCard } from './SafetyCheckerCard';

const LOGS = 'sudo docker logs --tail 50 optigate-safety-worker';
const SETUP = 'sudo ./setup.sh';

describe('SafetyCheckerCard', () => {
  it.each([
    ['running', 'running', []],
    ['stopped', 'not running', [LOGS, SETUP]],
    ['left_out', 'not installed', [SETUP]],
  ] as const)('shows a %s checker with the commands it needs', (state, badge, commands) => {
    renderPage(<SafetyCheckerCard checker={{ state, phones: [] }} />);

    expect(screen.getByText(badge)).toBeInTheDocument();
    const shown = [LOGS, SETUP].filter((command) => screen.queryByText(command) !== null);
    expect(shown).toEqual(commands);
  });
});
