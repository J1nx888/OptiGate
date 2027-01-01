import { defineConfig, devices } from '@playwright/test';

// Another port lets two checkouts run their specs at the same time.
const PORT = Number(process.env.E2E_PORT ?? 8799);

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false, // one shared backend database
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['github'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: `http://127.0.0.1:${PORT}/app/`,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    // No sliding or fading (the theme honours this, src/theme/theme.ts), so
    // an action never lands on something that is still moving (internal #161).
    contextOptions: { reducedMotion: 'reduce' },
  },
  projects: [
    { name: 'setup', testMatch: /global\.setup\.ts/ },
    {
      name: 'desktop',
      use: { ...devices['Desktop Chrome'], storageState: 'e2e/.auth/admin.json' },
      dependencies: ['setup'],
    },
    {
      name: 'phone',
      use: { ...devices['Pixel 7'], storageState: 'e2e/.auth/admin.json' },
      dependencies: ['setup'],
    },
  ],
  webServer: {
    // Builds the SPA, then serves it with the real Flask app (throwaway DB).
    command: 'yarn build && python ../dashboard/e2e_server.py',
    url: `http://127.0.0.1:${PORT}/app/`,
    // Never someone else's: a server left running, or another checkout's,
    // would serve its own build and an old database.
    reuseExistingServer: false,
    timeout: 180_000,
    env: { E2E_PORT: String(PORT), E2E_SEED: 'watch' },
  },
});
