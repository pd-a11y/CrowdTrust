import { chromeLastSeen } from './last-seen';

function fakeArea() {
  const data: Record<string, unknown> = {};
  return {
    data,
    area: {
      get: async (key: string) => (key in data ? { [key]: data[key] } : {}),
      set: async (items: Record<string, unknown>) => void Object.assign(data, items),
      remove: async (keys: string[]) => keys.forEach((k) => delete data[k]),
    } as unknown as chrome.storage.StorageArea,
  };
}

test('keeps the last score per post', async () => {
  const { area } = fakeArea();
  const seen = chromeLastSeen(area);
  expect(await seen.get('x:1')).toBeNull();
  await seen.set('x:1', 51);
  await seen.set('x:1', 10);
  expect(await seen.get('x:1')).toBe(10);
});

test('drops the oldest beyond 500 posts', async () => {
  const { area, data } = fakeArea();
  const seen = chromeLastSeen(area);
  for (let i = 0; i < 501; i++) await seen.set(`x:${i}`, 50);
  expect(await seen.get('x:0')).toBeNull();
  expect(await seen.get('x:500')).toBe(50);
  expect((data['seen:index'] as string[]).length).toBe(500);
});
