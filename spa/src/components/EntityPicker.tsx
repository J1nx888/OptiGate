import Autocomplete, { type AutocompleteRenderInputParams } from '@mui/material/Autocomplete';
import Chip from '@mui/material/Chip';
import TextField from '@mui/material/TextField';
import { useTranslation } from 'react-i18next';

export interface PickerOption<Id extends string | number = number> {
  id: Id;
  label: string;
}

interface CommonProps<Id extends string | number> {
  label: string;
  options: PickerOption<Id>[];
  placeholder?: string;
  emptyText?: string;
  disabled?: boolean;
  loading?: boolean;
}

interface MultiProps<Id extends string | number> extends CommonProps<Id> {
  multiple: true;
  value: Id[];
  onChange: (value: Id[]) => void;
}

interface SingleProps<Id extends string | number> extends CommonProps<Id> {
  multiple?: false;
  value: Id | null;
  onChange: (value: Id | null) => void;
}

/** Replaces the legacy data-combobox (multi / single / nav). MUI
 *  Autocomplete does type-to-filter, keyboard navigation, tags and "no
 *  options" text; fine for household-sized lists (add ListboxComponent
 *  virtualisation if a list ever passes ~500 entries). */
export function EntityPicker<Id extends string | number>(props: MultiProps<Id> | SingleProps<Id>) {
  const { t } = useTranslation();
  const byId = new Map(props.options.map((o) => [o.id, o]));
  const common = {
    options: props.options,
    getOptionLabel: (o: PickerOption<Id>) => o.label,
    // MUI keys options by label, and two devices can share one.
    getOptionKey: (o: PickerOption<Id>) => o.id,
    isOptionEqualToValue: (a: PickerOption<Id>, b: PickerOption<Id>) => a.id === b.id,
    noOptionsText: props.emptyText ?? t('picker.no_matches'),
    loading: props.loading ?? false,
    loadingText: t('status.loading'),
    disabled: props.disabled ?? false,
    renderInput: (params: AutocompleteRenderInputParams) => (
      <TextField {...params} label={props.label} placeholder={props.placeholder} />
    ),
  };

  if (props.multiple) {
    const selected = props.value
      .map((id) => byId.get(id))
      .filter((o): o is PickerOption<Id> => !!o);
    return (
      <Autocomplete
        {...common}
        multiple
        filterSelectedOptions
        value={selected}
        onChange={(_e, next) => {
          props.onChange(next.map((o) => o.id));
        }}
        renderValue={(values, getItemProps) =>
          values.map((option, index) => {
            const { key, ...itemProps } = getItemProps({ index });
            return <Chip key={key} label={option.label} size="small" {...itemProps} />;
          })
        }
      />
    );
  }
  return (
    <Autocomplete
      {...common}
      value={props.value === null ? null : (byId.get(props.value) ?? null)}
      onChange={(_e, next) => {
        props.onChange(next?.id ?? null);
      }}
    />
  );
}
