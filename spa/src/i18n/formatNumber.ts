import i18n from './index';

export function formatNumber(value: number): string {
  return new Intl.NumberFormat(i18n.language).format(value);
}
