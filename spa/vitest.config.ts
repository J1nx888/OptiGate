import { defineConfig, mergeConfig } from 'vitest/config';

import viteConfig from './vite.config.ts';

export default mergeConfig(
  viteConfig,
  defineConfig({
    test: {
      environment: 'jsdom',
      // window.location matches the router basename.
      environmentOptions: { jsdom: { url: 'http://localhost/app/' } },
      setupFiles: ['./src/test/setup.ts'],
      include: ['src/**/*.test.{ts,tsx}'],
      restoreMocks: true,
      // Page tests drive MUI forms with userEvent; under coverage
      // instrumentation and a full parallel run, a few took over the 5 s
      // default (step 17). A real hang still fails.
      testTimeout: 15_000,
      // CI's runners share one machine's CPUs with pytest and the app
      // build; one worker per CPU there pushed page tests past the timeout.
      maxWorkers: process.env.CI ? '50%' : undefined,
      coverage: {
        provider: 'v8',
        include: ['src/**/*.{ts,tsx}'],
        exclude: [
          'src/**/*.test.{ts,tsx}',
          'src/test/**',
          'src/main.tsx',
          'src/watch/main.tsx',
          'src/kids/main.tsx',
          'src/**/*.d.ts',
        ],
        // the internal planning notes §3f: the shared building blocks; raised as pages
        // land. Pages are held to "every parity item tested" instead.
        thresholds: {
          'src/components/**': { lines: 70, branches: 60 },
          'src/hooks/**': { lines: 70, branches: 60 },
          'src/datetime/**': { lines: 70, branches: 60 },
          'src/auth/**': { lines: 70, branches: 60 },
          // The kid-facing Watch app (the internal planning notes).
          'src/watch/**': { lines: 70, branches: 60 },
          // The Kids Dashboard (the internal design notes).
          'src/kids/**': { lines: 70, branches: 60 },
        },
      },
    },
  }),
);
