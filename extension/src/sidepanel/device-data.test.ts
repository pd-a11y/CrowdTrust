import { RECOGNITION_FAILURES_KEY } from '../shared/recognition-failures';
import { clearDeviceData } from './device-data';

test('Clear data on this device forgets scores, answers and reports, and keeps the consent and the recognition failures', async () => {
  const data: Record<string, unknown> = { 'seen:x:1': 51, 'seen:index': ['x:1'], 'helpful:x:1': true, reports: [], privacyAgreed: '1', [RECOGNITION_FAILURES_KEY]: 2 };
  const area = {
    get: async () => ({ ...data }),
    remove: async (keys: string[]) => keys.forEach((k) => delete data[k]),
  } as unknown as chrome.storage.StorageArea;
  await clearDeviceData(area);
  // The count of recognition failures is not the reader's data (table 4.10): it holds no address and no text.
  expect(data).toEqual({ privacyAgreed: '1', [RECOGNITION_FAILURES_KEY]: 2 });
});
