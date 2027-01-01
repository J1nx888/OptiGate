import Link from '@mui/material/Link';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import Table from '@mui/material/Table';
import TableBody from '@mui/material/TableBody';
import TableCell from '@mui/material/TableCell';
import TableHead from '@mui/material/TableHead';
import TableRow from '@mui/material/TableRow';
import TextField from '@mui/material/TextField';
import { useMutation } from '@tanstack/react-query';
import type { TFunction } from 'i18next';
import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';

import {
  filterListKeys,
  filterListsApi,
  type LocalRules,
  type LocalRulesResponse,
  type RulesCheck,
  type RulesDiagnostic,
  useLocalRulesQuery,
} from '@/api/endpoints/filterLists';
import { siteCheckKeys } from '@/api/endpoints/siteCheck';
import type { ApiError } from '@/api/errors';
import { BusyButton } from '@/components/BusyButton';
import { RhfTextField } from '@/components/form/RhfTextField';
import { MoreDetails } from '@/components/MoreDetails';
import { QueryState } from '@/components/QueryState';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';
import { formatNumber } from '@/i18n/formatNumber';
import { RuleFold } from '@/pages/rules/RuleFold';
import { pushNotice } from '@/stores/noticeStore';

import { RICH } from './shared';

/** The reference for the rule syntax the filter lists follow (common/filterlist_parser.py cites it). */
const SYNTAX_URL = 'https://adguard-dns.io/kb/general/dns-filtering-syntax/';
const BYTES_PER_KIB = 1024;
const INVALIDATE = [filterListKeys.all, siteCheckKeys.filtersSaved];
const FIELDS = ['rules_text'] as const;
// The line breaks Python's str.splitlines() knows, which the controller and the check count lines by
// (\r\n counts once).
const LINE_BREAKS = new Set([
  '\n',
  '\r',
  '\v',
  '\f',
  '\u001c',
  '\u001d',
  '\u001e',
  '\u0085',
  '\u2028',
  '\u2029',
]);

interface RulesForm {
  rules_text: string;
}

/** Filters tab: the household's own rules, and any other list without an address, written and
 *  checked here (docs/features/filter-lists.md, "Custom rules"). */
export function CustomRulesCard() {
  const { t } = useTranslation('settings');
  const lists = useLocalRulesQuery();
  const hint = {
    ...RICH,
    link: <Link href={SYNTAX_URL} target="_blank" rel="noopener noreferrer" />,
  };
  return (
    <RuleFold
      section="custom-rules"
      title={t('custom_rules.title')}
      summary={lists.data && <CustomRulesState items={lists.data.items} />}
    >
      <Stack spacing={1}>
        <Hint>{t('custom_rules.summary')}</Hint>
        <MoreDetails>
          <Hint>
            <Trans t={t} i18nKey="custom_rules.hint" components={hint} />
          </Hint>
        </MoreDetails>
        <QueryState query={lists}>{(data) => <ListPicker data={data} />}</QueryState>
      </Stack>
    </RuleFold>
  );
}

/** How many rules there are, and how many of them are in a list turned off. */
function CustomRulesState({ items }: { items: LocalRules[] }) {
  const { t } = useTranslation('settings');
  const rulesIn = (lists: LocalRules[]) => lists.reduce((sum, list) => sum + list.rules, 0);
  const on = rulesIn(items.filter((list) => list.enabled));
  const off = rulesIn(items.filter((list) => !list.enabled));
  if (off === 0) return <>{t('custom_rules.state', { count: on })}</>;
  if (on === 0) return <>{t('custom_rules.state_off', { count: off })}</>;
  return <>{t('custom_rules.state_some_off', { count: on, off })}</>;
}

/** Which list is edited: a choice only when there is more than one. */
function ListPicker({ data }: { data: LocalRulesResponse }) {
  const { t } = useTranslation('settings');
  const [chosen, setChosen] = useState<number | null>(null);
  const list = data.items.find((item) => item.id === chosen) ?? data.items[0];
  if (!list) return <Hint>{t('custom_rules.none')}</Hint>;
  return (
    <Stack spacing={1}>
      {data.items.length > 1 && (
        <TextField
          select
          size="small"
          label={t('custom_rules.list')}
          value={list.id}
          onChange={(e) => {
            setChosen(Number(e.target.value));
          }}
          sx={{ maxWidth: 360 }}
        >
          {data.items.map((item) => (
            <MenuItem key={item.id} value={item.id}>
              {item.name}
            </MenuItem>
          ))}
        </TextField>
      )}
      {!list.enabled && <Hint>{t('custom_rules.off', { name: list.name })}</Hint>}
      {/* Keyed by list: another list starts its own form; a refetch of this one keeps the typing. */}
      <RulesEditor key={list.id} list={list} limits={data} />
    </Stack>
  );
}

/** One list's text, with Check (what the DNS server will make of it) and Save. */
function RulesEditor({ list, limits }: { list: LocalRules; limits: LocalRulesResponse }) {
  const { t } = useTranslation('settings');
  const [result, setResult] = useState<RulesCheck | null>(null);
  const form = useForm<RulesForm>({
    values: { rules_text: list.rules_text },
    // Rules saved elsewhere show here too, but never in place of text being typed.
    resetOptions: { keepDirtyValues: true },
  });
  const fieldErrors = useServerFieldErrors(form.setError, FIELDS);
  const check = useMutation<RulesCheck, ApiError, string>({
    mutationFn: (text) => filterListsApi.checkRules({ listId: list.id, text }),
    onSuccess: setResult,
    onError: (error) => {
      if (!fieldErrors(error)) {
        pushNotice({ code: error.code, text: error.message, params: error.params, level: 'error' });
      }
    },
  });
  const save = useActionMutation({
    mutationFn: filterListsApi.saveRules,
    invalidate: INVALIDATE,
    onSuccess: (saved, vars) => {
      // Text typed while the save was on its way stays, still unsaved.
      if (form.getValues('rules_text') === vars.text) {
        form.reset({ rules_text: vars.text }, { keepDirtyValues: false });
      }
      setResult(saved.check);
    },
    onError: fieldErrors,
  });
  const rules = {
    validate: (text: string) => withinBounds(t, text, limits),
  };
  return (
    <Stack
      component="form"
      spacing={1}
      noValidate
      aria-label={t('custom_rules.form', { name: list.name })}
      onSubmit={(e) =>
        void form.handleSubmit((values) => {
          save.mutate({ listId: list.id, text: values.rules_text });
        })(e)
      }
    >
      <RhfTextField
        control={form.control}
        name="rules_text"
        rules={rules}
        multiline
        minRows={6}
        maxRows={24}
        label={t('custom_rules.label', { name: list.name })}
        placeholder={t('custom_rules.placeholder')}
        helperText={t('custom_rules.limits', {
          kib: formatNumber(limits.max_kib),
          lines: formatNumber(limits.max_lines),
        })}
        slotProps={{ htmlInput: { spellCheck: false, sx: { fontFamily: 'monospace' } } }}
      />
      <Stack direction="row" spacing={1}>
        <BusyButton
          variant="outlined"
          busy={check.isPending}
          busyLabel={t('custom_rules.checking')}
          onClick={() =>
            void form.handleSubmit((values) => {
              check.mutate(values.rules_text);
            })()
          }
        >
          {t('custom_rules.check')}
        </BusyButton>
        <BusyButton
          type="submit"
          variant="contained"
          busy={save.isPending}
          busyLabel={t('custom_rules.saving')}
        >
          {t('custom_rules.save')}
        </BusyButton>
      </Stack>
      {result && <CheckResult result={result} />}
    </Stack>
  );
}

/** The editor's bounds, as the server checks them, so a long text is refused before it is sent. */
function withinBounds(
  t: TFunction<'settings'>,
  text: string,
  limits: LocalRulesResponse,
): true | string {
  if (new TextEncoder().encode(text).length > limits.max_kib * BYTES_PER_KIB) {
    return t('custom_rules.too_big', { kib: formatNumber(limits.max_kib) });
  }
  if (lineCount(text) > limits.max_lines) {
    return t('custom_rules.too_many_lines', { lines: formatNumber(limits.max_lines) });
  }
  return true;
}

/** The text's lines as the server counts them (Python's splitlines): a last line break starts no line. */
function lineCount(text: string): number {
  let lines = 0;
  let open = false;
  for (let i = 0; i < text.length; i++) {
    const char = text.charAt(i);
    if (!LINE_BREAKS.has(char)) {
      open = true;
    } else if (!(char === '\n' && text.charAt(i - 1) === '\r')) {
      lines++;
      open = false;
    }
  }
  return open ? lines + 1 : lines;
}

/** A check's counts, then each line the DNS server won't apply, with why. */
function CheckResult({ result }: { result: RulesCheck }) {
  const { t } = useTranslation('settings');
  const title = t('custom_rules.result_title');
  return (
    <Stack spacing={1}>
      <Hint>
        {t('custom_rules.result', {
          rules: formatNumber(result.rules),
          skipped: formatNumber(result.skipped),
          excluded: formatNumber(result.excluded),
        })}
      </Hint>
      {result.diagnostics.length > 0 && (
        <Table size="small" aria-label={title} sx={{ maxWidth: 960 }}>
          <TableHead>
            <TableRow>
              <TableCell>{t('custom_rules.columns.line')}</TableCell>
              <TableCell>{t('custom_rules.columns.rule')}</TableCell>
              <TableCell>{t('custom_rules.columns.why')}</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {result.diagnostics.map((line) => (
              <TableRow key={line.number}>
                <TableCell>{line.number}</TableCell>
                <TableCell sx={{ fontFamily: 'monospace', wordBreak: 'break-all' }}>
                  {line.text}
                </TableCell>
                <TableCell>{reasonLabel(t, line)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {result.diagnostics_total > result.diagnostics.length && (
        <Hint>
          {t('custom_rules.more', {
            shown: formatNumber(result.diagnostics.length),
            total: formatNumber(result.diagnostics_total),
          })}
        </Hint>
      )}
    </Stack>
  );
}

/** The Filter lists card's label for a skip reason, or for a line an !#if left out. */
function reasonLabel(t: TFunction<'settings'>, line: RulesDiagnostic): string {
  return line.reason === 'excluded'
    ? t('filter_lists.excluded')
    : t(`filter_lists.skip_reasons.${line.reason}`);
}
