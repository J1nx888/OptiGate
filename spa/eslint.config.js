// @ts-check
import js from '@eslint/js';
import { defineConfig, globalIgnores } from 'eslint/config';
import prettier from 'eslint-config-prettier';
import i18next from 'eslint-plugin-i18next';
import jsxA11y from 'eslint-plugin-jsx-a11y';
import reactHooks from 'eslint-plugin-react-hooks';
import reactRefresh from 'eslint-plugin-react-refresh';
import globals from 'globals';
import tseslint from 'typescript-eslint';

export default defineConfig([
  globalIgnores(['dist', 'coverage', 'playwright-report', 'test-results', 'blob-report', '.yarn']),

  // Type-aware rules for every TypeScript file.
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      js.configs.recommended,
      tseslint.configs.strictTypeChecked,
      tseslint.configs.stylisticTypeChecked,
    ],
    languageOptions: {
      ecmaVersion: 2023,
      globals: globals.browser,
      parserOptions: { projectService: true, tsconfigRootDir: import.meta.dirname },
    },
    plugins: { 'react-hooks': reactHooks, 'react-refresh': reactRefresh },
    rules: {
      'react-hooks/rules-of-hooks': 'error',
      'react-hooks/exhaustive-deps': 'error',
      'react-refresh/only-export-components': ['error', { allowConstantExport: true }],
      '@typescript-eslint/consistent-type-imports': 'error',
      // onClick={async () => ...} is fine in JSX; the promise is handled inside.
      '@typescript-eslint/no-misused-promises': [
        'error',
        { checksVoidReturn: { attributes: false } },
      ],
      '@typescript-eslint/restrict-template-expressions': ['error', { allowNumber: true }],
      // Same convention TypeScript's noUnusedParameters uses: a leading
      // underscore marks a deliberately unused name.
      '@typescript-eslint/no-unused-vars': [
        'error',
        { argsIgnorePattern: '^_', varsIgnorePattern: '^_' },
      ],
      'no-console': ['error', { allow: ['warn', 'error'] }],
    },
  },

  // Accessibility for components.
  { files: ['src/**/*.tsx'], extends: [jsxA11y.flatConfigs.recommended] },

  // Every user-visible string must come from i18next (decision D4). Tests may
  // use literal strings in their own JSX. 'jsx-only' checks JSX text AND
  // attribute values, so aria-label/title/placeholder/alt/label are caught;
  // the attributes below never carry UI text (styling, routing, form and
  // ARIA plumbing) and are skipped, values and all.
  {
    files: ['src/**/*.tsx'],
    ignores: ['src/**/*.test.tsx', 'src/test/**'],
    plugins: { i18next },
    rules: {
      'i18next/no-literal-string': [
        'error',
        {
          mode: 'jsx-only',
          'jsx-attributes': {
            exclude: [
              // the plugin's own defaults
              'className',
              'styleName',
              'style',
              'type',
              'key',
              'id',
              'width',
              'height',
              // MUI / layout
              'sx',
              'component',
              'variant',
              'color',
              'size',
              'severity',
              'edge',
              'anchor',
              'position',
              'placement',
              'orientation',
              'direction',
              'spacing',
              'align',
              'underline',
              'fontSize',
              // routing / links
              'to',
              'listPath',
              'href',
              'target',
              'rel',
              // forms
              'name',
              'autoComplete',
              'inputMode',
              'method',
              'htmlFor',
              'dateTime',
              // ARIA plumbing (ids and states, not text)
              'role',
              'aria-labelledby',
              'aria-describedby',
              'aria-controls',
              'aria-live',
              'aria-current',
              'data-.*',
              // storage keys (DataTable's remembered sort, RememberedAccordion)
              'tableId',
              // integration registry keys and item kinds (ItemLink)
              'integration',
              'kind',
              // table semantics
              'scope',
            ],
          },
        },
      ],
    },
  },

  // Plain JS config files (this one): no type-aware rules.
  {
    files: ['**/*.js'],
    extends: [js.configs.recommended],
    languageOptions: { globals: globals.node },
  },

  prettier,
]);
