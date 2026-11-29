// Clear data on this device (19d): forgets what the panel keeps in chrome.storage.local for this computer, apart from the
// privacy consent, the sign-in and the count of recognition failures (not the reader's data): the last scores seen (13),
// the helpful answers and the reports waiting to be sent.
import { HELPFUL_PREFIX, REPORTS_KEY } from '@shared/feedback';

export const isDeviceData = (key: string) => key.startsWith('seen:') || key.startsWith(HELPFUL_PREFIX) || key === REPORTS_KEY;

export async function clearDeviceData(area: chrome.storage.StorageArea = chrome.storage.local): Promise<void> {
  const keys = Object.keys(await area.get(null)).filter(isDeviceData);
  if (keys.length) await area.remove(keys);
}
