import type { TwitchRequest } from './api';

/** The requests as a parent answers them: past broadcasts a child asked
 *  for together (internal #332 step 8) are one entry, any other its own. */
export function inBatches(requests: TwitchRequest[]): TwitchRequest[][] {
  const batches = new Map<string, TwitchRequest[]>();
  const entries: TwitchRequest[][] = [];
  for (const request of requests) {
    const batch = request.batch_id ? batches.get(request.batch_id) : undefined;
    if (batch) {
      batch.push(request);
      continue;
    }
    const entry = [request];
    if (request.batch_id) batches.set(request.batch_id, entry);
    entries.push(entry);
  }
  return entries;
}
