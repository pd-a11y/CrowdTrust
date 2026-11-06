import { localFeedback, webStorage } from './feedback';

function memory() {
  const data = new Map<string, unknown>();
  return { data, store: { get: async (k: string) => data.get(k), set: async (k: string, v: unknown) => void data.set(k, v) } };
}

test('a helpful answer is kept per post, and a second choice replaces the first', async () => {
  const { store } = memory();
  const feedback = localFeedback(store);
  expect(await feedback.helpful('x:1')).toBeNull();
  await feedback.rate('x:1', true);
  await feedback.rate('x:1', false);
  expect(await feedback.helpful('x:1')).toBe(false);
  expect(await feedback.helpful('x:2')).toBeNull();
});

test('reports wait on the device, newest last, at most 50', async () => {
  const { data, store } = memory();
  const feedback = localFeedback(store);
  for (let i = 0; i < 52; i++) await feedback.report(`x:${i}`, { problem: 'link', details: '' });
  const kept = data.get('reports') as { post_id: string; problem: string; at: string }[];
  expect(kept).toHaveLength(50);
  expect(kept.at(-1)).toMatchObject({ post_id: 'x:51', problem: 'link' });
  expect(kept[0]?.post_id).toBe('x:2');
});

test('localStorage keeps JSON values', async () => {
  const store = webStorage(localStorage);
  await store.set('helpful:x:1', true);
  expect(await store.get('helpful:x:1')).toBe(true);
  expect(await store.get('nothing')).toBeUndefined();
});
