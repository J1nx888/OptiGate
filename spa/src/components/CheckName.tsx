import Alert, { type AlertColor } from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import CircularProgress from '@mui/material/CircularProgress';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogTitle from '@mui/material/DialogTitle';
import List from '@mui/material/List';
import ListItem from '@mui/material/ListItem';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import type { TFunction } from 'i18next';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import {
  type DnsExplanation,
  EXPLAIN_QUERY_TYPES,
  type ExplainInput,
  type ExplainItem,
  type ExplainKind,
  type ExplainQueryType,
  type ExplainRole,
  type ExplainWho,
  type ListEntryItem,
  type ListLineItem,
  type NamedRef,
  useDnsExplanation,
} from '@/api/endpoints/dnsExplain';
import { type EntityOption, useEntityLookups } from '@/api/endpoints/lookups';
import { ApiError } from '@/api/errors';
import { looseT } from '@/i18n/looseT';
import { useServerText } from '@/i18n/useServerText';

import { Hint } from './SectionCard';

/** A check to start with, from a Activity row: its name, and its device (with the row's label)
 *  or address. */
export interface CheckNameStart {
  name: string;
  who: ExplainWho;
  deviceName: string | null;
}

const DEVICE = 'device:';
const ADDRESS = 'address';
const UNKNOWN = 'unknown';
const DEFAULT_QTYPE: ExplainQueryType = 'A';

// How each kind of decision is shown.
const SEVERITY: Record<ExplainKind, AlertColor> = {
  allow: 'success',
  bypass: 'success',
  block: 'error',
  nodata: 'warning',
  nxdomain: 'error',
  servfail: 'error',
  local: 'info',
  safesearch: 'info',
  refused: 'error',
  rewrite: 'info',
};

// Decisions that let the name resolve: checks on the answer can still change what the device gets.
const RESOLVES = new Set<ExplainKind>(['allow', 'bypass', 'safesearch']);

// The items that made the decision; the others are notes on what else matched.
const DECIDING = new Set<ExplainRole>(['decided', 'also']);

interface Check {
  input: ExplainInput;
  attempt: number;
}

/** The Report's Why?: the same check in a dialog, run at once for the row's name and device. */
export function CheckNameDialog({
  start,
  onClose,
}: {
  start: CheckNameStart | null;
  onClose: () => void;
}) {
  const { t } = useTranslation('settings');
  return (
    <Dialog
      open={start !== null}
      onClose={onClose}
      fullWidth
      maxWidth="md"
      aria-labelledby="check-name-title"
    >
      <DialogTitle id="check-name-title">{t('check_name.title')}</DialogTitle>
      <DialogContent>
        {start && <CheckName key={JSON.stringify(start)} start={start} />}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{t('check_name.close')}</Button>
      </DialogActions>
    </Dialog>
  );
}

/** What the DNS server decides for a name, and why (docs/features/check-a-name.md):
 *  the form and the explanation of its last check; a start is checked as it opens. */
export function CheckName({ start }: { start: CheckNameStart | null }) {
  const { t } = useTranslation('settings');
  const devices = useEntityLookups().data?.devices ?? [];
  const [name, setName] = useState(start?.name ?? '');
  const [qtype, setQtype] = useState<ExplainQueryType>(DEFAULT_QTYPE);
  const [asker, setAsker] = useState(start ? askerOf(start.who) : UNKNOWN);
  const [address, setAddress] = useState(start ? addressOf(start.who) : '');
  const [check, setCheck] = useState<Check | null>(
    start
      ? { input: { name: start.name, qtype: DEFAULT_QTYPE, who: start.who }, attempt: 0 }
      : null,
  );
  const ready = name.trim() !== '' && (asker !== ADDRESS || address.trim() !== '');

  return (
    <Stack spacing={2}>
      <Stack
        component="form"
        noValidate
        aria-label={t('check_name.title')}
        direction={{ xs: 'column', md: 'row' }}
        spacing={1}
        onSubmit={(e) => {
          e.preventDefault();
          const input = { name: name.trim(), qtype, who: whoOf(asker, address) };
          setCheck((last) => ({ input, attempt: (last?.attempt ?? 0) + 1 }));
        }}
      >
        <TextField
          size="small"
          label={t('check_name.name')}
          value={name}
          onChange={(e) => {
            setName(e.target.value);
          }}
          sx={{ flex: 1, minWidth: { md: 240 } }}
        />
        <TextField
          select
          size="small"
          label={t('check_name.qtype')}
          value={qtype}
          onChange={(e) => {
            setQtype(e.target.value as ExplainQueryType);
          }}
          sx={{ minWidth: 110 }}
        >
          {EXPLAIN_QUERY_TYPES.map((type) => (
            <MenuItem key={type} value={type}>
              {type}
            </MenuItem>
          ))}
        </TextField>
        <TextField
          select
          size="small"
          label={t('check_name.asked_by')}
          value={asker}
          onChange={(e) => {
            setAsker(e.target.value);
          }}
          sx={{ minWidth: 240 }}
        >
          {withStartDevice(devices, start).map((device) => (
            <MenuItem key={device.id} value={deviceValue(device.id)}>
              {device.label}
            </MenuItem>
          ))}
          <MenuItem value={ADDRESS}>{t('check_name.who_address')}</MenuItem>
          <MenuItem value={UNKNOWN}>{t('check_name.who_unknown')}</MenuItem>
        </TextField>
        {asker === ADDRESS && (
          <TextField
            size="small"
            label={t('check_name.address')}
            value={address}
            onChange={(e) => {
              setAddress(e.target.value);
            }}
          />
        )}
        <div>
          <Button type="submit" variant="contained" disabled={!ready}>
            {t('check_name.check')}
          </Button>
        </div>
      </Stack>
      {check && <CheckResult check={check} />}
    </Stack>
  );
}

function CheckResult({ check }: { check: Check }) {
  const { t } = useTranslation('settings');
  const serverText = useServerText();
  const query = useDnsExplanation(check.input, check.attempt);
  if (query.isPending) {
    return <CircularProgress size={24} aria-label={t('check_name.checking')} />;
  }
  if (query.isError) {
    return <Alert severity="error">{serverText(ApiError.from(query.error))}</Alert>;
  }
  return <Explanation explanation={query.data} />;
}

/** The decision, the step that made it, who asked, then what decided it and what else matched. */
function Explanation({ explanation }: { explanation: DnsExplanation }) {
  const { t } = useTranslation('settings');
  const { decision, client } = explanation;
  const deciding = explanation.items.filter((item) => DECIDING.has(item.role));
  const notes = explanation.items.filter((item) => !DECIDING.has(item.role));
  return (
    <Box component="section" aria-label={t('check_name.aria')}>
      <Alert severity={SEVERITY[decision.kind]} sx={{ mb: 1 }}>
        <Typography component="h3" variant="subtitle1">
          {t(`check_name.kind.${decision.kind}`)}
        </Typography>
        {looseT(t, `check_name.step.${String(decision.step)}`, '')}
        {answerOf(t, explanation).map((line) => (
          <div key={line}>{line}</div>
        ))}
      </Alert>
      <Hint>
        {client.unknown
          ? t('check_name.for_unknown', { qtype: explanation.qtype })
          : t('check_name.for', {
              who: client.device_name ?? client.ip,
              ip: client.ip,
              qtype: explanation.qtype,
            })}
      </Hint>
      {deciding.length > 0 && (
        <>
          <Typography component="h4" variant="subtitle2" sx={{ mt: 1 }}>
            {t('check_name.decided')}
          </Typography>
          <ItemList items={deciding} />
        </>
      )}
      {notes.length > 0 && (
        <>
          <Typography component="h4" variant="subtitle2" sx={{ mt: 1 }}>
            {t('check_name.notes')}
          </Typography>
          <ItemList items={notes} />
        </>
      )}
      {explanation.truncated > 0 && (
        <Hint>{t('check_name.truncated', { count: explanation.truncated })}</Hint>
      )}
      {RESOLVES.has(decision.kind) && <Hint sx={{ mt: 1 }}>{t('check_name.answer_note')}</Hint>}
    </Box>
  );
}

function ItemList({ items }: { items: ExplainItem[] }) {
  return (
    <List dense disablePadding>
      {items.map((item, index) => (
        <ListItem key={index} disableGutters sx={{ display: 'block' }}>
          <ItemText item={item} />
        </ListItem>
      ))}
    </List>
  );
}

function ItemText({ item }: { item: ExplainItem }) {
  const { t } = useTranslation('settings');
  return (
    <>
      <Typography variant="body2">
        <strong>{t(`check_name.role.${item.role}`)}</strong> {describe(t, item)}
        {(item.source === 'list_entry' || item.source === 'list_line') && item.by_list && (
          <> {t('check_name.by_list', { list: item.by_list.name ?? String(item.by_list.id) })}</>
        )}
      </Typography>
      {(item.source === 'list_entry' || item.source === 'list_line') && <Lines item={item} />}
    </>
  );
}

/** The list lines a filter-list rule came from, or why they can't be shown. */
function Lines({ item }: { item: ListEntryItem | ListLineItem }) {
  const { t } = useTranslation('settings');
  if (item.lines_status === 'changed') return <Hint>{t('check_name.lines_changed')}</Hint>;
  if (item.lines_status === 'unavailable') return <Hint>{t('check_name.lines_unavailable')}</Hint>;
  if (item.lines.length === 0) return <Hint>{t('check_name.lines_none')}</Hint>;
  return (
    <Box
      component="pre"
      sx={{ m: 0, pl: 2, fontSize: '0.85em', whiteSpace: 'pre-wrap', wordBreak: 'break-all' }}
    >
      {item.lines.map((line) => (
        <div key={line.number}>
          {t('check_name.line', { number: line.number, text: line.text })}
        </div>
      ))}
    </Box>
  );
}

/** What the device is answered with, beyond the decision's kind: the block page, an address,
 *  an alias. */
function answerOf(t: TFunction<'settings'>, { decision }: DnsExplanation): string[] {
  const lines: string[] = [];
  if (decision.block_page) lines.push(t('check_name.answer.block_page'));
  if (decision.address) lines.push(t('check_name.answer.address', { address: decision.address }));
  if (decision.target) lines.push(t('check_name.answer.target', { target: decision.target }));
  for (const record of decision.records) lines.push(t('check_name.answer.record', { record }));
  return lines;
}

function describe(t: TFunction<'settings'>, item: ExplainItem): string {
  switch (item.source) {
    case 'rule':
      return t('check_name.rule', {
        feature: t(`check_name.feature.${item.feature}`),
        match: t(`check_name.match.${item.match.kind}`, { value: item.match.value }),
      });
    case 'category':
      return t('check_name.category', { name: nameOf(item.category), entry: item.entry });
    case 'list_entry':
      return t('check_name.list_entry', { list: nameOf(item.list), entry: item.entry });
    case 'list_line':
      return item.options.length > 0
        ? t('check_name.list_line_options', {
            list: nameOf(item.list),
            pattern: item.text,
            options: item.options
              .map((option) => looseT(t, `check_name.option.${option}`, option))
              .join(', '),
          })
        : t('check_name.list_line', { list: nameOf(item.list), pattern: item.text });
    case 'local_name':
      return t('check_name.local_name', { entry: item.entry });
    case 'safesearch':
      return t('check_name.safesearch', { engine: item.engine, host: item.host });
  }
}

function nameOf(ref: NamedRef): string {
  return ref.name ?? `#${String(ref.id)}`;
}

function deviceValue(id: number): string {
  return `${DEVICE}${String(id)}`;
}

function askerOf(who: ExplainWho): string {
  if ('device' in who) return deviceValue(who.device);
  return who.client === UNKNOWN ? UNKNOWN : ADDRESS;
}

function addressOf(who: ExplainWho): string {
  return 'client' in who && who.client !== UNKNOWN ? who.client : '';
}

function whoOf(asker: string, address: string): ExplainWho {
  if (asker.startsWith(DEVICE)) return { device: Number(asker.slice(DEVICE.length)) };
  return { client: asker === ADDRESS ? address.trim() : UNKNOWN };
}

/** The household's devices, with a Activity row's device first when the list doesn't have it
 *  (yet). */
function withStartDevice(devices: EntityOption[], start: CheckNameStart | null): EntityOption[] {
  if (!start || !('device' in start.who)) return devices;
  const id = start.who.device;
  if (devices.some((device) => device.id === id)) return devices;
  return [{ id, label: start.deviceName ?? `#${String(id)}` }, ...devices];
}
