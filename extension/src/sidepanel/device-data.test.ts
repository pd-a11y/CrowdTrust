import { clearDeviceData } from './device-data';

test('Clear data on this device forgets scores, answers and reports, and keeps the consent', async () => {
  const data: Record<string, unknown> = { 'seen:x:1': 51, 'seen:index': ['x:1'], 'helpful:x:1': true, reports: [], privacyAgreed: true };
  const area = {
    get: async () => ({ ...data }),
    remove: async (keys: string[]) => keys.forEach((k) => delete data[k]),
  } as unknown as chrome.storage.StorageArea;
  await clearDeviceData(area);
  expect(data).toEqual({ privacyAgreed: true });
});
