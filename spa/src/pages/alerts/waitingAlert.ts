import type { SafetyFinding } from '@/api/endpoints/awayFromHome';

/** Still needs a parent: new, or with a picture on the box. */
export const isWaitingAlert = (alert: SafetyFinding) => alert.state === 'new' || alert.has_photo;
