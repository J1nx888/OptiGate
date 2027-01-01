/** The Alerts page's filters in its address. */
export const CHILD_PARAM = 'child';
export const SHOW_PARAM = 'show';
export const HANDLED = 'handled';

/** The Alerts page, at one child's; everyone's for a phone that is nobody's. */
export const alertsPath = (userId: number | null) =>
  userId === null ? '/alerts' : `/alerts?${CHILD_PARAM}=${String(userId)}`;
