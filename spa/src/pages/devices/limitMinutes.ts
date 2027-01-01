import { MAX_MINUTES } from '@/api/endpoints/awayFromHome';

/** '' is no limit; anything else must be whole minutes in a day. */
export const parseMinutes = (text: string): number | null | undefined => {
  if (text.trim() === '') return null;
  const minutes = Number(text);
  return Number.isInteger(minutes) && minutes >= 0 && minutes <= MAX_MINUTES ? minutes : undefined;
};

export const asText = (minutes: number | null) => (minutes === null ? '' : String(minutes));
