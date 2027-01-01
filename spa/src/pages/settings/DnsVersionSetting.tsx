import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogContentText from '@mui/material/DialogContentText';
import DialogTitle from '@mui/material/DialogTitle';
import FormControlLabel from '@mui/material/FormControlLabel';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';

import {
  BUNDLED,
  type DnsVersionRow,
  type DnsVersionsView,
  dnsVersionKeys,
  dnsVersionsApi,
  useDnsVersionsQuery,
} from '@/api/endpoints/dnsVersions';
import { StatusChip, type StatusTone } from '@/components/badges';
import { useRemote } from '@/auth/useRemote';
import { AtHomeOnlyNote } from '@/components/AtHomeOnly';
import { BusyButton } from '@/components/BusyButton';
import { type Column, DataTable } from '@/components/DataTable';
import { MoreDetails } from '@/components/MoreDetails';
import { QueryState } from '@/components/QueryState';
import { Hint } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';

import { RICH } from './shared';

const INVALIDATE = [dnsVersionKeys.all];
const FINAL_TONE: Partial<Record<string, StatusTone>> = {
  done: 'allowed',
  failed: 'blocked',
  rolled_back: 'pending',
};
const NOTEWORTHY_SWITCH = ['rolled_back', 'failed', 'needs_build'];

/** What one release is: bundled, running, built on this box, and how its download is trusted. */
function RowChips({ row }: { row: DnsVersionRow }) {
  const { t } = useTranslation('settings');
  return (
    <Stack direction="row" spacing={0.5} sx={{ flexWrap: 'wrap', rowGap: 0.5 }}>
      {row.bundled && <StatusChip tone="neutral" label={t('dns_versions.chips.bundled')} />}
      {row.running && <StatusChip tone="allowed" label={t('dns_versions.chips.running')} />}
      {row.built && <StatusChip tone="neutral" label={t('dns_versions.chips.built')} />}
      {row.known && <StatusChip tone="allowed" label={t('dns_versions.chips.known')} />}
      {row.source === 'source' && (
        <StatusChip tone="neutral" label={t('dns_versions.chips.source')} />
      )}
      {row.source === 'archive' && row.trust === 'recorded' && (
        <StatusChip tone="neutral" label={t('dns_versions.chips.recorded')} />
      )}
      {row.source === 'archive' && row.trust === 'first_use' && (
        <StatusChip tone="pending" label={t('dns_versions.chips.first_use')} />
      )}
      {row.problem === 'tag_moved' && (
        <StatusChip
          tone="blocked"
          label={t('dns_versions.chips.tag_moved')}
          title={t('dns_versions.tag_moved_title')}
        />
      )}
    </Stack>
  );
}

function RunningLine({ data }: { data: DnsVersionsView }) {
  const { t } = useTranslation('settings');
  const running = data.running;
  if (!running) return <Hint>{t('dns_versions.running_unknown')}</Hint>;
  return (
    <Typography sx={{ my: 1 }}>
      {running.version === BUNDLED ? (
        <Trans
          t={t}
          i18nKey="dns_versions.running"
          values={{ version: running.number ?? t('dns_versions.unknown') }}
          components={RICH}
        />
      ) : (
        <Trans
          t={t}
          i18nKey="dns_versions.running_built"
          values={{
            version: running.number ?? t('dns_versions.unknown'),
            bundled: data.bundled_version ?? t('dns_versions.unknown'),
          }}
          components={RICH}
        />
      )}
    </Typography>
  );
}

/** The switch in progress or the last one; else a start-up rollback Technitium reported. */
function JobLine({ data }: { data: DnsVersionsView }) {
  const { t } = useTranslation('settings');
  const job = data.job;
  if (job) {
    return (
      <Stack spacing={0.5} sx={{ my: 1 }}>
        <Stack direction="row" spacing={1} sx={{ alignItems: 'baseline', flexWrap: 'wrap' }}>
          <StatusChip
            tone={FINAL_TONE[job.phase] ?? 'pending'}
            label={t(`dns_versions.phases.${job.phase}`)}
          />
          <Typography component="span">
            {t('dns_versions.job', { version: job.version, detail: job.detail })}
          </Typography>
        </Stack>
        {job.log_tail.length > 0 && (
          <MoreDetails>
            <Hint>{t('dns_versions.log')}</Hint>
            <pre style={{ margin: 0, whiteSpace: 'pre-wrap' }}>{job.log_tail.join('\n')}</pre>
          </MoreDetails>
        )}
      </Stack>
    );
  }
  const last = data.last_switch;
  if (last && NOTEWORTHY_SWITCH.includes(last.state)) {
    return <Hint>{t('dns_versions.last_switch', { detail: last.detail })}</Hint>;
  }
  return null;
}

function CheckLine({
  data,
  busy,
  onCheck,
}: {
  data: DnsVersionsView;
  busy: boolean;
  onCheck: () => void;
}) {
  const { t } = useTranslation('settings');
  return (
    <Stack spacing={1} sx={{ mt: 1 }}>
      <Hint>
        {data.checked_at ? (
          <Trans
            t={t}
            i18nKey="dns_versions.checked"
            components={{ time: <Timestamp value={data.checked_at} /> }}
          />
        ) : (
          t('dns_versions.never_checked')
        )}
      </Hint>
      {data.check_error && (
        <Hint>{t('dns_versions.check_error', { error: data.check_error })}</Hint>
      )}
      <div>
        <BusyButton
          variant="outlined"
          size="small"
          busy={busy}
          busyLabel={t('dns_versions.checking')}
          onClick={onCheck}
        >
          {t('dns_versions.check')}
        </BusyButton>
      </div>
    </Stack>
  );
}

/** The switch confirmation: what happens to DNS and, for any release but the
 *  bundled one, Build from source (off by default; the owner's rule). */
function SwitchDialog({
  row,
  onClose,
  onSwitch,
}: {
  row: DnsVersionRow | null;
  onClose: () => void;
  onSwitch: (row: DnsVersionRow, fromSource: boolean) => void;
}) {
  const { t } = useTranslation(['settings', 'common']);
  const [fromSource, setFromSource] = useState(false);
  return (
    <Dialog open={row !== null} onClose={onClose} aria-labelledby="dns-version-switch-title">
      {row && (
        <>
          <DialogTitle id="dns-version-switch-title">
            {t('dns_versions.confirm_title', { version: row.version })}
          </DialogTitle>
          <DialogContent>
            <DialogContentText>{t('dns_versions.confirm')}</DialogContentText>
            {!row.bundled && (
              <>
                <FormControlLabel
                  sx={{ mt: 1 }}
                  control={
                    <Checkbox
                      checked={fromSource}
                      onChange={(e) => {
                        setFromSource(e.target.checked);
                      }}
                    />
                  }
                  label={t('dns_versions.from_source')}
                />
                <Hint>{t('dns_versions.from_source_hint')}</Hint>
              </>
            )}
          </DialogContent>
          <DialogActions>
            <Button onClick={onClose}>{t('common:actions.cancel')}</Button>
            <Button
              variant="contained"
              onClick={() => {
                onSwitch(row, fromSource && !row.bundled);
              }}
            >
              {t('dns_versions.confirm_ok')}
            </Button>
          </DialogActions>
        </>
      )}
    </Dialog>
  );
}

/** The Technitium release OptiGate's DNS server runs, the releases it
 *  can switch to, and the switch in progress. The controller does the work. */
export function DnsVersionSetting() {
  const { t } = useTranslation(['settings', 'common']);
  const query = useDnsVersionsQuery();
  const [switching, setSwitching] = useState<DnsVersionRow | null>(null);
  const switchTo = useActionMutation({
    mutationFn: ({ version, fromSource }: { version: string; fromSource: boolean }) =>
      dnsVersionsApi.switchTo(version, fromSource),
    invalidate: INVALIDATE,
  });
  const check = useActionMutation({ mutationFn: dnsVersionsApi.check, invalidate: INVALIDATE });
  const remote = useRemote();

  const columns = (data: DnsVersionsView): Column<DnsVersionRow>[] => [
    {
      id: 'version',
      header: t('dns_versions.columns.version'),
      cell: (row) => <code>{row.version}</code>,
    },
    {
      id: 'status',
      header: t('dns_versions.columns.status'),
      cell: (row) => <RowChips row={row} />,
    },
    {
      id: 'action',
      header: '',
      cell: (row) =>
        row.running || row.problem ? null : (
          <Button
            size="small"
            disabled={data.busy || !data.controller_up || switchTo.isPending || remote}
            onClick={() => {
              setSwitching(row);
            }}
          >
            {row.bundled ? t('dns_versions.use_bundled') : t('dns_versions.switch')}
          </Button>
        ),
    },
  ];

  return (
    <>
      <Hint>{t('dns_versions.summary')}</Hint>
      <AtHomeOnlyNote />
      <MoreDetails>
        <Hint>{t('dns_versions.hint')}</Hint>
      </MoreDetails>
      <QueryState query={query}>
        {(data) => (
          <>
            <RunningLine data={data} />
            <JobLine data={data} />
            {!data.controller_up && <Hint>{t('dns_versions.controller_off')}</Hint>}
            <DataTable
              tableId="dnsVersionsTable"
              ariaLabel={t('dns_versions.aria')}
              columns={columns(data)}
              rows={data.versions}
              getRowId={(row) => row.version}
              emptyText={t('dns_versions.empty')}
            />
            <CheckLine
              data={data}
              busy={check.isPending}
              onCheck={() => {
                check.mutate();
              }}
            />
          </>
        )}
      </QueryState>
      <SwitchDialog
        key={switching?.version ?? 'closed'}
        row={switching}
        onClose={() => {
          setSwitching(null);
        }}
        onSwitch={(row, fromSource) => {
          setSwitching(null);
          switchTo.mutate({ version: row.bundled ? BUNDLED : row.version, fromSource });
        }}
      />
    </>
  );
}
