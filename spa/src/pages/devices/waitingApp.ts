import type { ManagedAppItem } from '@/api/endpoints/awayFromHome';

/** Paused until a parent decides. */
export const isWaitingApp = (app: ManagedAppItem) => app.pausable && app.decision === null;
