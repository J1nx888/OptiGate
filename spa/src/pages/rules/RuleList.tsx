import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { type ComponentProps, type ReactNode, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { ChangeSeveral, type SeveralActions } from './ChangeSeveral';
import { RuleTable } from './RuleTable';

/** A tab's rules, with its find box and "Change several", which adds the
 *  tick boxes and what can be done with the ticked rows. */
export function RuleList({
  find,
  canChange,
  changing,
  onChanging,
  actions,
  ...table
}: {
  /** Left out while there is nothing to find. */
  find?: ReactNode;
  /** False while there is no rule to change yet. */
  canChange: boolean;
  changing: boolean;
  onChanging: (changing: boolean) => void;
  actions: SeveralActions;
} & Omit<ComponentProps<typeof RuleTable>, 'selection'>) {
  const { t } = useTranslation('rules');
  const [selected, setSelected] = useState<Set<number | string>>(new Set());
  const clear = () => {
    setSelected(new Set());
  };
  return (
    <>
      <Stack
        direction="row"
        useFlexGap
        sx={{ flexWrap: 'wrap', gap: 1, alignItems: 'center', justifyContent: 'space-between' }}
      >
        {find}
        {(canChange || changing) && (
          <Button
            size="small"
            onClick={() => {
              clear();
              onChanging(!changing);
            }}
          >
            {changing ? t('several.stop') : t('several.start')}
          </Button>
        )}
      </Stack>
      {changing && (
        <ChangeSeveral ids={[...selected].map(Number)} onClear={clear} actions={actions} />
      )}
      <RuleTable {...table} {...(changing && { selection: { selected, onChange: setSelected } })} />
    </>
  );
}
