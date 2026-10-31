import type { Band } from '@shared/api/types';
import { bandWord } from '@shared/model/format';

const DEFAULT = { 16: 'icons/icon-16.png', 32: 'icons/icon-32.png' };

export const iconFor = (band: Band | null) => (band ? { 16: `icons/toolbar-${band}-16.png`, 32: `icons/toolbar-${band}-32.png` } : DEFAULT);

/** The band also goes in the title, so it is not shown by colour alone. */
export const titleFor = (band: Band | null, score: number | null) =>
  band && score !== null ? `CrowdTrust: Trust Index ${score}, ${bandWord[band]}` : 'Check with CrowdTrust';

export async function showBand(tabId: number, band: Band | null, score: number | null) {
  await chrome.action.setIcon({ tabId, path: iconFor(band) });
  await chrome.action.setTitle({ tabId, title: titleFor(band, score) });
}
