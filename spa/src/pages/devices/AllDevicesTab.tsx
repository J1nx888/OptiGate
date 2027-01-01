import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import FormControlLabel from '@mui/material/FormControlLabel';
import ToggleButton from '@mui/material/ToggleButton';
import ToggleButtonGroup from '@mui/material/ToggleButtonGroup';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { AssignmentOption, DevicesResponse } from '@/api/endpoints/devices';
import { DownloadButton } from '@/components/DownloadButton';
import { PaginationBar } from '@/components/PaginationBar';
import { SearchBox } from '@/components/SearchBox';
import { Hint, SectionCard } from '@/components/SectionCard';
import type { ListParams } from '@/hooks/useListParams';
import { useStateWhile } from '@/hooks/useStateWhile';

import { BulkActions } from './BulkActions';
import { DeviceRows } from './DeviceRows';
import { OWNER_PARAM } from './tabs';

const NO_TICKS: ReadonlySet<number> = new Set();

/** Every device OptiGate knows: whose it is, and whether it is online. */
export function AllDevicesTab({
  data,
  params,
  asOf,
}: {
  data: DevicesResponse;
  params: ListParams;
  asOf: number;
}) {
  const { t } = useTranslation('devices');
  const [selecting, setSelecting] = useState(false);
  const owner = params.get(OWNER_PARAM) ?? '';
  // Another list starts without ticks; the browser's Back changes it too.
  const list = JSON.stringify([owner, params.q, params.page, params.perPage]);
  const [ticked, setTicked] = useStateWhile(list, NO_TICKS);
  const { items, page } = data;
  const clear = () => {
    setTicked(NO_TICKS);
  };
  const chosen = items.map(({ id }) => id).filter((id) => ticked.has(id));
  const onTick = (id: number, on: boolean) => {
    setTicked((before) => new Set([...before].filter((each) => each !== id).concat(on ? id : [])));
  };

  return (
    <SectionCard
      title={t('list.title')}
      actions={
        <Button
          size="small"
          variant="outlined"
          aria-pressed={selecting}
          onClick={() => {
            clear();
            setSelecting(!selecting);
          }}
        >
          {t('list.select_several')}
        </Button>
      }
    >
      <SearchBox
        initial={params.q}
        placeholder={t('list.search')}
        onSearch={(q) => {
          params.update({ q });
        }}
      />
      <OwnerFilter
        options={data.assignment_options}
        value={owner}
        onChange={(next) => {
          params.update({ [OWNER_PARAM]: next });
        }}
      />
      {selecting && (
        <BulkActions ids={chosen} groups={data.groups} onDone={clear}>
          <FormControlLabel
            label={t('list.select_all')}
            control={
              <Checkbox
                size="small"
                checked={items.length > 0 && chosen.length === items.length}
                indeterminate={chosen.length > 0 && chosen.length < items.length}
                onChange={(e) => {
                  setTicked(e.target.checked ? new Set(items.map(({ id }) => id)) : NO_TICKS);
                }}
              />
            }
          />
        </BulkActions>
      )}
      {items.length > 0 ? (
        <DeviceRows
          devices={items}
          asOf={asOf}
          ticks={selecting ? { ids: ticked, onTick } : null}
        />
      ) : (
        <Hint>{t(data.any_devices_exist ? 'list.no_match' : 'list.empty')}</Hint>
      )}
      {page.total > Math.min(...page.per_page_options) && (
        <PaginationBar info={page} onChange={params.update} />
      )}
      <div>
        <DownloadButton href="/devices/export.csv" label={t('list.download')} />
      </div>
    </SectionCard>
  );
}

/** Whose devices show: everyone's, one child's, the groups' or no one's. */
function OwnerFilter({
  options,
  value,
  onChange,
}: {
  options: AssignmentOption[];
  value: string;
  onChange: (owner: string) => void;
}) {
  const { t } = useTranslation('devices');
  const choices = [
    { value: '', label: t('owner.everyone') },
    ...options
      .filter(({ kind }) => kind === 'user')
      .map(({ id, label }) => ({ value: id, label: label ?? '' })),
    { value: 'groups', label: t('owner.groups') },
    { value: 'none', label: t('owner.none') },
  ];
  return (
    <ToggleButtonGroup
      exclusive
      size="small"
      aria-label={t('owner.aria')}
      value={value}
      sx={{ flexWrap: 'wrap' }}
      onChange={(_event, next: string | null) => {
        if (next !== null) onChange(next);
      }}
    >
      {choices.map((choice) => (
        <ToggleButton key={choice.value} value={choice.value} sx={{ textTransform: 'none' }}>
          {choice.label}
        </ToggleButton>
      ))}
    </ToggleButtonGroup>
  );
}
