import { apiFeedback, localFeedback, webStorage } from './feedback';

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

test('without the API, reports wait on the device, newest last, at most 50', async () => {
  const { data, store } = memory();
  const feedback = localFeedback(store);
  for (let i = 0; i < 52; i++) await feedback.report(`x:${i}`, { option: 'broken_link', note: '' });
  const kept = data.get('reports') as { post_id: string; option: string; at: string }[];
  expect(kept).toHaveLength(50);
  expect(kept.at(-1)).toMatchObject({ post_id: 'x:51', option: 'broken_link' });
  expect(kept[0]?.post_id).toBe('x:2');
});

test('apiFeedback sends the answers to the API and keeps the reader’s own helpful answer', async () => {
  const { data, store } = memory();
  const calls: unknown[] = [];
  const api = {
    helpful: async (id: string, helpful: boolean) => void calls.push(['helpful', id, helpful]),
    report: async (id: string, report: unknown) => void calls.push(['report', id, report]),
  };
  const feedback = apiFeedback(api, store);
  await feedback.rate('x:1', true);
  await feedback.report('x:1', { option: 'broken_link', note: 'The link gives a 404.' });
  expect(calls).toEqual([
    ['helpful', 'x:1', true],
    ['report', 'x:1', { option: 'broken_link', note: 'The link gives a 404.' }],
  ]);
  expect(await feedback.helpful('x:1')).toBe(true);
  expect(data.has('reports')).toBe(false);
});

test('a helpful send that fails still keeps the answer; a report that fails is the sheet’s error', async () => {
  const { store } = memory();
  const api = {
    helpful: async () => {
      throw new Error('down');
    },
    report: async () => {
      throw new Error('down');
    },
  };
  const feedback = apiFeedback(api, store);
  await feedback.rate('x:1', false);
  expect(await feedback.helpful('x:1')).toBe(false);
  await expect(feedback.report('x:1', { option: 'other', note: '' })).rejects.toThrow('down');
});

test('localStorage keeps JSON values', async () => {
  const store = webStorage(localStorage);
  await store.set('helpful:x:1', true);
  expect(await store.get('helpful:x:1')).toBe(true);
  expect(await store.get('nothing')).toBeUndefined();
});
